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
            r = self._c.get("https://api.coingecko.com/api/v3/simple/price", params={"ids": h.symbol.lower(), "vs_currencies": "sgd"})
            r.raise_for_status()
            return Decimal(str(r.json()[h.symbol.lower()]["sgd"])), "SGD"
        except Exception as e:
            raise PriceError(f"coingecko {h.symbol}") from e


class RoutingProvider:
    def __init__(self, stocks: PriceProvider, crypto: PriceProvider) -> None:
        self.stocks, self.crypto = stocks, crypto

    def price(self, h: Holding, on: date):
        return (self.crypto if h.type == HoldingType.CRYPTO else self.stocks).price(h, on)


class StaticPrices:
    def __init__(self, prices: dict[str, Decimal], fail: tuple[str, ...] = ()) -> None:
        self.prices, self.fail = prices, fail

    def price(self, h: Holding, on: date):
        if h.symbol in self.fail:
            raise PriceError(h.symbol)
        return self.prices[h.symbol], "SGD"


def add_holding(repo, now: datetime, *, name: str, symbol: str, type: HoldingType, units: Decimal, cost_basis: Decimal,
                platform: str = "") -> Holding:
    if units <= 0 or cost_basis <= 0:
        raise LedgerError("Units and cost basis must be positive.")
    h = repo.add(Holding(id=new_id("ho"), name=name, symbol=symbol, type=type, units=units, cost_basis=cost_basis, platform=platform))
    audit(repo, now, "create", "holdings", h.id, name)
    return h


@dataclass
class RefreshResult:
    updated: list[Holding]
    stale: list[Holding]


def refresh_prices(repo, provider: PriceProvider, today: date, fx: Optional[FxProvider] = None) -> RefreshResult:
    ok, stale = [], []
    for h in repo.find(Holding, status=ACTIVE):
        try:
            price, cur = provider.price(h, today)
            if cur != "SGD":
                if fx is None:
                    raise PriceError("no fx for " + cur)
                price = price * fx.rate(cur, "SGD", today)
            h.price, h.price_date = price.quantize(Decimal("0.0001")), today
            repo.update(h)
            repo.add(PricePoint(id=new_id("pp"), holding_id=h.id, date=today, price=h.price))
            ok.append(h)
        except Exception as e:
            log.warning("price refresh failed for %s: %s", h.symbol, e)
            stale.append(h)             # keep the last known price and its date
    return RefreshResult(ok, stale)


@dataclass
class HoldingRow:
    holding: Holding
    value: Decimal
    gain: Decimal
    return_pct: float
    share_pct: float
    month_move: Decimal
    stale: bool


def table(repo, today: date, month_start: Optional[date] = None) -> list[HoldingRow]:
    hs = repo.find(Holding, status=ACTIVE)
    total = sum((h.value for h in hs), ZERO)
    rows = []
    for h in hs:
        move = ZERO
        if month_start:
            pts = sorted([p for p in repo.find(PricePoint, holding_id=h.id) if p.date <= month_start], key=lambda p: p.date)
            if pts:
                move = ((h.price - pts[-1].price) * h.units).quantize(Decimal("0.01"))
        gain = h.value - h.cost_basis
        rows.append(HoldingRow(h, h.value, gain, float(gain / h.cost_basis * 100), float(h.value / total * 100) if total else 0.0,
                               move, bool(h.price_date and (today - h.price_date).days > 3)))
    return sorted(rows, key=lambda r: -r.value)


def concentration_flags(repo, limit: Decimal = CONCENTRATION_LIMIT) -> list[HoldingRow]:
    return [r for r in table(repo, date.today()) if r.share_pct / 100 > float(limit)]


def by_type(repo) -> dict[str, Decimal]:
    out: dict[str, Decimal] = {}
    for h in repo.find(Holding, status=ACTIVE):
        k = "Crypto" if h.type == HoldingType.CRYPTO else "Stocks and ETFs"
        out[k] = out.get(k, ZERO) + h.value
    return out


# --------------------------------------------------------------------------- purchases
UNIT = Decimal("0.000001")


def find_holding(repo, text: str) -> Optional[Holding]:
    from ..core.lookup import norm
    t = norm(text)
    for h in repo.find(Holding, status=ACTIVE):
        if t and t in (norm(h.symbol), norm(h.name)):
            return h
    return None


def record_buy(repo, now, holding: Holding, *, value: Decimal, mode: str, price: Optional[Decimal] = None,
               account_id: str = "", on=None) -> Trade:
    """A purchase, by S$ amount (fractional shares are fine) or by units. It is a transfer into holdings, never an expense.

    `mode` is 'amount' or 'units'. The price is per unit in SGD; if you do not give it, the latest fetched price is used and
    the trade is marked `estimated` so you can correct the units from your broker's figure (`set_trade_units`).
    """
    on = on or now.date()
    p = price or (holding.price if holding.price and holding.price > 0 else None)
    if p is None:
        hint = "tell me the units you got" if mode == "amount" else "tell me the price per unit in SGD"
        raise LedgerError(f"I don't have a price for {holding.symbol} yet, so {hint}. Example: {holding.symbol}, {'0.25, units' if mode == 'amount' else '100, amount'}")
    if mode == "amount":
        amount = Decimal(value).quantize(Decimal("0.01"))
        units = (amount / p).quantize(UNIT)
    elif mode == "units":
        units = Decimal(value).quantize(UNIT)
        amount = (units * p).quantize(Decimal("0.01"))
    else:
        raise LedgerError("Say whether the value is an amount or units.")
    if units <= 0 or amount <= 0:
        raise LedgerError("That works out to nothing. Check the value.")
    if account_id:
        a = repo.get(Account, account_id)
        if a is None or a.type == AccountType.VOUCHER:
            raise LedgerError("Pay from one of your accounts.")
    h = repo.get(Holding, holding.id)
    h.units += units
    h.cost_basis += amount
    if not h.price:
        h.price, h.price_date = p, on
    repo.update(h)
    t = repo.add(Trade(id=new_id("tr"), holding_id=h.id, date=on, kind="buy", units=units, price=p, amount=amount, account_id=account_id, estimated=price is None))
    audit(repo, now, "buy", "trades", t.id, f"{h.symbol} {units} for {amount}")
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


def log_plan_buy(repo, now, plan_id: str) -> Trade:
    p = repo.get(InvestmentPlan, plan_id)
    h = repo.get(Holding, p.holding_id)
    return record_buy(repo, now, h, value=p.amount, mode="amount", account_id=p.paid_from, on=now.date())


def refresh_one(repo, provider, holding: Holding, today, fx=None) -> bool:
    """Try to fetch a fresh price for one holding (used right before an estimated purchase). False = kept the last price."""
    if provider is None:
        return False
    try:
        price, cur = provider.price(holding, today)
        if cur != "SGD":
            if fx is None:
                return False
            price = price * fx.rate(cur, "SGD", today)
        h = repo.get(Holding, holding.id)
        h.price, h.price_date = price.quantize(Decimal("0.0001")), today
        repo.update(h)
        repo.add(PricePoint(id=new_id("pp"), holding_id=h.id, date=today, price=h.price))
        return True
    except Exception as e:
        log.warning("price refresh failed for %s: %s", holding.symbol, e)
        return False
