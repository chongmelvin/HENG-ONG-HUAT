"""Holdings, automatic prices, analysis (PRD 6.2). Stocks, ETFs and crypto are priced automatically.

Price sources are pluggable (open question in the PRD: which market-data source). Defaults here:
Yahoo Finance's public chart endpoint for stocks/ETFs and CoinGecko for crypto. If a feed fails the
last known price is kept and the holding is reported as stale with its date.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Optional, Protocol

import httpx

from ..core.audit import audit
from ..core.fxrates import Rates
from ..core.ids import new_id
from ..core.ledger import LedgerError
from ..domain.enums import ACTIVE, AccountType, HoldingType
from ..domain.models import Account, Holding, InvestmentPlan, PricePoint, Trade
from ..domain.money import ZERO
from .fx import FxProvider

log = logging.getLogger(__name__)
CONCENTRATION_LIMIT = Decimal("0.30")


class PriceError(RuntimeError):
    pass


class PriceProvider(Protocol):
    def price(self, h: Holding, on: date) -> tuple[Decimal, str]:
        """Return (price per unit, currency)."""


class YahooProvider:
    def __init__(self, client: Optional[httpx.Client] = None) -> None:
        self._c = client or httpx.Client(timeout=10, headers={"User-Agent": "finbot/0.2"})

    def price(self, h: Holding, on: date) -> tuple[Decimal, str]:
        try:
            r = self._c.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{h.symbol}", params={"range": "5d", "interval": "1d"})
            r.raise_for_status()
            meta = r.json()["chart"]["result"][0]["meta"]
            return Decimal(str(meta["regularMarketPrice"])), meta.get("currency", "USD")
        except Exception as e:
            raise PriceError(f"yahoo {h.symbol}") from e


class CoinGeckoProvider:
    def __init__(self, client: Optional[httpx.Client] = None) -> None:
        self._c = client or httpx.Client(timeout=10)

    def price(self, h: Holding, on: date) -> tuple[Decimal, str]:
        try:
            r = self._c.get("https://api.coingecko.com/api/v3/simple/price", params={"ids": h.symbol.lower(), "vs_currencies": h.currency.lower()})
            r.raise_for_status()
            return Decimal(str(r.json()[h.symbol.lower()][h.currency.lower()])), h.currency
        except Exception as e:
            raise PriceError(f"coingecko {h.symbol}") from e


class RoutingProvider:
    def __init__(self, stocks: PriceProvider, crypto: PriceProvider) -> None:
        self.stocks, self.crypto = stocks, crypto

    def price(self, h: Holding, on: date):
        return (self.crypto if h.type == HoldingType.CRYPTO else self.stocks).price(h, on)


class StaticPrices:
    def __init__(self, prices: dict[str, Decimal], fail: tuple[str, ...] = (), currencies: Optional[dict[str, str]] = None) -> None:
        self.prices, self.fail, self.currencies = prices, fail, currencies or {}

    def price(self, h: Holding, on: date):
        if h.symbol in self.fail:
            raise PriceError(h.symbol)
        return self.prices[h.symbol], self.currencies.get(h.symbol, h.currency)


def add_holding(repo, now: datetime, *, name: str, symbol: str, type: HoldingType, units: Decimal, cost_basis: Decimal,
                platform: str = "", currency: str = "SGD") -> Holding:
    if units <= 0 or cost_basis <= 0:
        raise LedgerError("Units and cost basis must be positive.")
    from ..core.lookup import norm
    for x in repo.find(Holding, status=ACTIVE):                 # the same symbol may sit on several platforms, but only once per platform
        if norm(x.symbol) == norm(symbol) and norm(x.platform) == norm(platform):
            where = f" on {platform}" if platform else ""
            raise LedgerError(f"{symbol}{where} already exists. To add units use /buy; to hold it on another platform, give that platform.")
    h = repo.add(Holding(id=new_id("ho"), name=name, symbol=symbol, type=type, units=units, cost_basis=cost_basis, platform=platform, currency=currency.upper()))
    audit(repo, now, "create", "holdings", h.id, name)
    return h


@dataclass
class RefreshResult:
    updated: list[Holding]
    stale: list[Holding]


def _into(price: Decimal, cur: str, target: str, fx, today) -> Decimal:
    if cur == target:
        return price
    if fx is None:
        raise PriceError(f"no fx for {cur}")
    return price * fx.rate(cur, target, today)


def refresh_prices(repo, provider: PriceProvider, today: date, fx: Optional[FxProvider] = None) -> RefreshResult:
    """Prices are kept in each holding's own currency (a provider quoting another currency is converted into it)."""
    ok, stale = [], []
    cache: dict = {}                                          # one fetch per symbol, however many platforms hold it
    for h in repo.find(Holding, status=ACTIVE):
        try:
            key = (h.symbol.lower(), h.type, h.currency)
            if key not in cache:
                cache[key] = provider.price(h, today)
            price, cur = cache[key]
            price = _into(price, cur, h.currency, fx, today)
            h.price, h.price_date = price.quantize(Decimal("0.0001")), today
            repo.update(h)
            repo.add(PricePoint(id=new_id("pp"), holding_id=h.id, date=today, price=h.price))
            ok.append(h)
        except Exception as e:
            log.warning("price refresh failed for %s: %s", h.symbol, e)
            stale.append(h)             # keep the last known price and its date
    rates = Rates(repo, fx, today)       # remember today's rate for every currency we hold, so net worth can convert it
    for cur in {h.currency for h in repo.find(Holding, status=ACTIVE)} - {"SGD"}:
        rates.to_sgd(cur)
    return RefreshResult(ok, stale)


@dataclass
class HoldingRow:
    """Everything in SGD (converted at the day's rate) except `native_value`, which is in the holding's own currency."""
    holding: Holding
    value: Decimal
    gain: Decimal
    return_pct: float             # in the holding's own currency, so exchange-rate moves are not mixed into it
    share_pct: float
    month_move: Decimal
    stale: bool
    currency: str = "SGD"
    native_value: Decimal = ZERO
    cost: Decimal = ZERO
    label: str = ""               # the name, with the platform when the symbol is held on several


def table(repo, today: date, month_start: Optional[date] = None, rates: Optional[Rates] = None) -> list[HoldingRow]:
    rates = rates or Rates(repo, None, today)
    hs = repo.find(Holding, status=ACTIVE)
    rate = {h.id: rates.to_sgd(h.currency) for h in hs}
    vals = {h.id: (h.value * rate[h.id]).quantize(Decimal("0.01")) for h in hs}
    total = sum(vals.values(), ZERO)
    rows = []
    for h in hs:
        move = ZERO
        if month_start:
            pts = sorted([p for p in repo.find(PricePoint, holding_id=h.id) if p.date <= month_start], key=lambda p: p.date)
            if pts:
                move = ((h.price - pts[-1].price) * h.units * rate[h.id]).quantize(Decimal("0.01"))
        cost = (h.cost_basis * rate[h.id]).quantize(Decimal("0.01"))
        rows.append(HoldingRow(h, vals[h.id], vals[h.id] - cost, float((h.value - h.cost_basis) / h.cost_basis * 100), float(vals[h.id] / total * 100) if total else 0.0,
                               move, bool(h.price_date and (today - h.price_date).days > 3), h.currency, h.value, cost, holding_label(repo, h)))
    return sorted(rows, key=lambda r: -r.value)


def concentration_flags(repo, limit: Decimal = CONCENTRATION_LIMIT) -> list[HoldingRow]:
    """Symbols above the limit, counting a symbol across every platform that holds it (one row per symbol, with the combined share)."""
    import dataclasses
    from ..core.lookup import norm
    groups: dict[str, list[HoldingRow]] = {}
    for r in table(repo, date.today()):
        groups.setdefault(norm(r.holding.symbol), []).append(r)
    out = []
    for rows in groups.values():
        share = sum(r.share_pct for r in rows)
        if share / 100 > float(limit):
            out.append(dataclasses.replace(max(rows, key=lambda r: r.value), share_pct=share, value=sum((r.value for r in rows), ZERO)))
    return out


def by_type(repo, rates: Optional[Rates] = None) -> dict[str, Decimal]:
    rates = rates or Rates(repo, None)
    out: dict[str, Decimal] = {}
    for h in repo.find(Holding, status=ACTIVE):
        k = "Crypto" if h.type == HoldingType.CRYPTO else "Stocks and ETFs"
        out[k] = out.get(k, ZERO) + rates.sgd(h.value, h.currency)
    return out


# --------------------------------------------------------------------------- purchases
UNIT = Decimal("0.000001")


def holdings_matching(repo, text: str) -> list[Holding]:
    """`BTC`, `Bitcoin` or `BTC@Binance`: every active holding that matches (the part after @ narrows it to one platform)."""
    from ..core.lookup import norm
    sym, _, plat = text.partition("@")
    t, p = norm(sym), norm(plat)
    return [h for h in repo.find(Holding, status=ACTIVE)
            if t and t in (norm(h.symbol), norm(h.name)) and (not p or norm(h.platform) == p or norm(h.platform).startswith(p))]


def find_holding(repo, text: str) -> Optional[Holding]:
    """The one holding that matches, or None (nothing matches, or several do: use pick_holding to tell them apart)."""
    m = holdings_matching(repo, text)
    return m[0] if len(m) == 1 else None


def pick_holding(repo, text: str, account=None) -> tuple[Optional[Holding], list[Holding]]:
    """(holding, candidates). With several matches the paying account's platform decides (Binance USD -> the Binance holding);
    (None, candidates) means ask."""
    from ..core.lookup import norm
    m = holdings_matching(repo, text)
    if len(m) <= 1:
        return (m[0] if m else None), m
    if account is not None:
        an = norm(account.name)
        hit = [h for h in m if h.platform and an.startswith(norm(h.platform))]
        if len(hit) == 1:
            return hit[0], m
    return None, m


def holding_label(repo, h: Holding) -> str:
    """The name, with the platform added when the same symbol is held on more than one platform."""
    from ..core.lookup import norm
    same = [x for x in repo.find(Holding, status=ACTIVE) if norm(x.symbol) == norm(h.symbol)]
    return f"{h.name} ({h.platform})" if len(same) > 1 and h.platform else (f"{h.name} (no platform)" if len(same) > 1 else h.name)


def record_buy(repo, now, holding: Holding, *, value: Decimal, mode: str, price: Optional[Decimal] = None,
               account_id: str = "", on=None, rates: Optional[Rates] = None) -> Trade:
    """A purchase, by amount (fractional shares are fine) or by units. It is a transfer into holdings, never an expense.

    `mode` is 'amount' or 'units'. An amount is in the currency of the account it is paid from (the holding's currency if no account).
    The price is per unit in the holding's currency; if you do not give it, the latest fetched price is used. Paying a USD holding
    from an SGD account converts at today's rate. Anything estimated is flagged so you can correct the units from your broker.
    """
    on = on or now.date()
    hcur = holding.currency
    acct = repo.get(Account, account_id) if account_id else None
    if account_id and (acct is None or acct.type == AccountType.VOUCHER):
        raise LedgerError("Pay from one of your accounts.")
    acur = acct.currency if acct else hcur
    p = price or (holding.price if holding.price and holding.price > 0 else None)
    if p is None:
        hint = "tell me the units you got instead" if mode == "amount" else f"tell me the price per unit in {hcur}"
        raise LedgerError(f"I don't have a price for {holding.symbol} yet, so {hint}. Example: {holding.symbol}, {'0.25, units' if mode == 'amount' else '100, amount'}")
    cross = Decimal(1)
    if acur != hcur:                                          # one holding-currency unit is worth `cross` account-currency units
        cross = (rates or Rates(repo, None, on)).cross(hcur, acur, strict=True)
    if mode == "amount":
        acct_amt = Decimal(value).quantize(Decimal("0.01"))
        native = (acct_amt / cross).quantize(Decimal("0.01"))
        units = (native / p).quantize(UNIT)
    elif mode == "units":
        units = Decimal(value).quantize(UNIT)
        native = (units * p).quantize(Decimal("0.01"))
        acct_amt = (native * cross).quantize(Decimal("0.01"))
    else:
        raise LedgerError("Say whether the value is an amount or units.")
    if units <= 0 or native <= 0:
        raise LedgerError("That works out to nothing. Check the value.")
    h = repo.get(Holding, holding.id)
    h.units += units
    h.cost_basis += native
    if not h.price:
        h.price, h.price_date = p, on
    repo.update(h)
    t = repo.add(Trade(id=new_id("tr"), holding_id=h.id, date=on, kind="buy", units=units, price=p, amount=native, account_id=account_id,
                       estimated=price is None or acur != hcur, currency=hcur, account_amount=acct_amt if acur != hcur else ZERO))
    audit(repo, now, "buy", "trades", t.id, f"{h.symbol} {units} for {native} {hcur}")
    return t


def set_trade_units(repo, now, trade_id: str, units: Decimal) -> Trade:
    """Correct an estimated purchase with the exact units from your broker. The money paid stays; the price follows."""
    t = repo.get(Trade, trade_id)
    if t is None:
        raise LedgerError("I can't find that purchase.")
    units = Decimal(units).quantize(UNIT)
    if units <= 0:
        raise LedgerError("Units must be more than 0.")
    h = repo.get(Holding, t.holding_id)
    h.units += units - t.units
    repo.update(h)
    t.price, t.units, t.estimated = (t.amount / units).quantize(Decimal("0.0001")), units, False
    repo.update(t)
    audit(repo, now, "correct", "trades", t.id, f"units -> {units}")
    return t


def last_buy(repo, holding_id: str = "") -> Optional[Trade]:
    ts = [t for t in repo.all(Trade) if t.kind == "buy" and (not holding_id or t.holding_id == holding_id)]
    return max(ts, key=lambda t: (t.date, t.id)) if ts else None


# --------------------------------------------------------------------------- monthly plans
def add_plan(repo, now, holding: Holding, amount: Decimal, day: int, paid_from: str = "") -> InvestmentPlan:
    existing = [p for p in repo.find(InvestmentPlan, holding_id=holding.id, status=ACTIVE)]
    if existing:                                         # one plan per holding: update it
        p = existing[0]
        p.amount, p.day, p.paid_from = amount, day, paid_from
        repo.update(p)
        return p
    p = repo.add(InvestmentPlan(id=new_id("ip"), holding_id=holding.id, amount=amount, day=day, paid_from=paid_from))
    audit(repo, now, "create", "invest_plans", p.id, f"{holding.symbol} {amount} on {day}")
    return p


def _due_day(plan: InvestmentPlan, today) -> int:
    import calendar
    return min(plan.day, calendar.monthrange(today.year, today.month)[1])


def plans_due(repo, today) -> list[tuple[InvestmentPlan, Holding]]:
    """Plans whose day has come this month and whose buy has not been logged: reminded every day until you log it,
    skip the month, or the month ends (a new month starts fresh)."""
    ym = f"{today:%Y-%m}"
    out = []
    for p in repo.find(InvestmentPlan, status=ACTIVE):
        h = repo.get(Holding, p.holding_id)
        if h is None or h.status != ACTIVE or today.day < _due_day(p, today) or p.skipped_month == ym:
            continue
        if p.snooze_until and p.snooze_until > today:
            continue
        if any(t.kind == "buy" and t.holding_id == h.id and f"{t.date:%Y-%m}" == ym for t in repo.all(Trade)):
            continue
        out.append((p, h))
    return out


def skip_plan(repo, plan_id: str, today) -> InvestmentPlan:
    p = repo.get(InvestmentPlan, plan_id)
    p.skipped_month = f"{today:%Y-%m}"
    repo.update(p)
    return p


def snooze_plan(repo, plan_id: str, today, days: int = 3) -> InvestmentPlan:
    from datetime import timedelta
    p = repo.get(InvestmentPlan, plan_id)
    p.snooze_until = today + timedelta(days=days)
    repo.update(p)
    return p


def log_plan_buy(repo, now, plan_id: str, rates: Optional[Rates] = None) -> Trade:
    p = repo.get(InvestmentPlan, plan_id)
    h = repo.get(Holding, p.holding_id)
    return record_buy(repo, now, h, value=p.amount, mode="amount", account_id=p.paid_from, on=now.date(), rates=rates)


def refresh_one(repo, provider, holding: Holding, today, fx=None) -> bool:
    """Try to fetch a fresh price for one holding (used right before an estimated purchase). False = kept the last price."""
    if provider is None:
        return False
    try:
        price, cur = provider.price(holding, today)
        price = _into(price, cur, holding.currency, fx, today)
        h = repo.get(Holding, holding.id)
        h.price, h.price_date = price.quantize(Decimal("0.0001")), today
        repo.update(h)
        repo.add(PricePoint(id=new_id("pp"), holding_id=h.id, date=today, price=h.price))
        return True
    except Exception as e:
        log.warning("price refresh failed for %s: %s", holding.symbol, e)
        return False
