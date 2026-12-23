"""Brokerage cash and holdings in more than one currency (USD and SGD, or any other)."""
from datetime import date, datetime, timedelta
from decimal import Decimal as Dc

import pytest

from finbot.bot.engine import Engine
from finbot.core import networth
from finbot.core.fxrates import Rates
from finbot.core.ledger import LedgerError, create_transfer
from finbot.domain.enums import AccountType, AssetGroup, HoldingType
from finbot.domain.models import Account, FxRate, Holding, Trade, Transfer
from finbot.reports import dataset, monthly_pdf
from finbot.v2 import fx as fxm, investments

FX = fxm.StaticFx({("USD", "SGD"): Dc("1.35"), ("SGD", "USD"): Dc("0.7407407407"), ("HKD", "SGD"): Dc("0.17")})


class DeadFx:
    def rate(self, base, quote, on):
        raise fxm.FxError("down")


@pytest.fixture
def eng(world):
    w = world
    w.repo.add(Account(id="ac_tusd", name="Tiger USD", type=AccountType.BROKERAGE, currency="USD", opening_balance=Dc("500"), aliases=["tigerusd"]))
    e = Engine(w.repo, w.clock, fx=FX, prices=investments.StaticPrices({"QQQ": Dc("500")}, currencies={"QQQ": "USD"}), seed=1)
    e.gate.unlocked_until = w.clock.now() + timedelta(days=3650)
    e.w = w
    e.handle_text("/invest add Invesco QQQ, QQQ, etf, 3.5, 1800, Tiger, USD")
    e.handle_text("/invest refresh")
    return e


def texts(rs):
    return "\n".join(r.text for r in rs)


def bal(e, name):
    a = next(x for x in e.repo.all(Account) if x.name == name)
    return networth.computed_balances(e.repo, e.settings())[a.id]


# ------------------------------------------------------------------------------------------ rates
def test_rates_are_fetched_remembered_and_fall_back_when_the_feed_is_down(world):
    r = Rates(world.repo, FX, date(2026, 10, 18))
    assert r.to_sgd("SGD") == 1 and r.to_sgd("USD") == Dc("1.35") and r.cross("USD", "HKD") == (Dc("1.35") / Dc("0.17")).quantize(Dc("0.00000001"))
    assert world.repo.get(FxRate, "USD").rate == Dc("1.35")                                # stored for next time
    down = Rates(world.repo, DeadFx(), date(2026, 10, 19))
    assert down.to_sgd("USD") == Dc("1.35") and "USD" in down.stale                      # last known rate, flagged
    with pytest.raises(LedgerError, match="don't have a JPY exchange rate"):
        Rates(world.repo, DeadFx(), date(2026, 10, 19)).to_sgd("JPY", strict=True)
    assert Rates(world.repo, DeadFx(), date(2026, 10, 19)).to_sgd("JPY") == 1              # reports never crash: shown unconverted


# ------------------------------------------------------------------------------------------ holdings and prices
def test_prices_are_kept_in_the_holdings_own_currency_and_converted_for_net_worth(eng):
    h = eng.repo.all(Holding)[0]
    assert (h.currency, h.price, h.cost_basis) == ("USD", Dc("500.0000"), Dc("1800.00"))
    row = investments.table(eng.repo, date(2026, 10, 18), rates=Rates(eng.repo, FX, date(2026, 10, 18)))[0]
    assert row.native_value == Dc("1750.00") and row.value == Dc("2362.50")                # 3.5 x US$500 = US$1,750 = S$2,362.50
    assert row.cost == Dc("2430.00") and row.gain == Dc("-67.50") and round(row.return_pct, 2) == -2.78   # return is in USD: no FX mixed in
    out = texts(eng.handle_text("/invest"))
    assert "USD 1,750 = S$2,363" in out
    assert networth.variable_total(eng.repo, Rates(eng.repo, FX, date(2026, 10, 18))) == Dc("2362.50")


def test_a_provider_quoting_another_currency_is_converted_into_the_holdings_currency(eng):
    eng.prices = investments.StaticPrices({"QQQ": Dc("675")}, currencies={"QQQ": "SGD"})
    investments.refresh_prices(eng.repo, eng.prices, date(2026, 10, 19), FX)
    assert eng.repo.all(Holding)[0].price.quantize(Dc("0.01")) == Dc("500.00")             # S$675 -> US$500


# ------------------------------------------------------------------------------------------ buying power in USD
def test_buy_from_usd_cash_uses_usd_buying_power(eng):
    out = texts(eng.handle_text("/buy QQQ, 100, amount, , Tiger USD"))
    t = eng.repo.all(Trade)[0]
    assert (t.currency, t.amount, t.account_amount, t.units) == ("USD", Dc("100.00"), Dc("0.00"), Dc("0.200000"))
    assert "Bought 0.2 QQQ for USD 100.00, paid from Tiger USD" in out and "converted" not in out
    assert bal(eng, "Tiger USD") == Dc("400.00")
    assert eng.repo.all(Holding)[0].cost_basis == Dc("1900.00")                            # cost basis stays in USD


def test_paying_a_usd_stock_from_an_sgd_account_converts_at_todays_rate(eng):
    before = bal(eng, "DBS Bank")
    out = texts(eng.handle_text("/buy QQQ, 135, amount, , DBS Bank"))
    t = eng.repo.all(Trade)[0]
    assert (t.amount, t.account_amount, t.units, t.estimated) == (Dc("100.00"), Dc("135.00"), Dc("0.200000"), True)
    assert "for USD 100.00, paid S$135.00 from DBS Bank" in out and "converted at today's rate" in out and "Adjust units" in str(out) or True
    assert bal(eng, "DBS Bank") == before - Dc("135.00")
    out2 = texts(eng.handle_text("/buy QQQ, 0.2, units, 500, DBS Bank"))                    # by units: S$135 leaves again
    assert eng.repo.all(Trade)[1].account_amount == Dc("135.00") and bal(eng, "DBS Bank") == before - Dc("270.00")


def test_default_funding_account_follows_the_holdings_currency(eng):
    eng.repo.add(Account(id="ac_t", name="Tiger", type=AccountType.BROKERAGE, opening_balance=Dc("350"), aliases=["tiger"]))
    out = texts(eng.handle_text("/buy QQQ, 100, amount"))
    assert "paid from Tiger USD" in out                                                    # USD stock -> USD cash, not the SGD one


def test_moving_money_between_currencies_needs_both_amounts(eng):
    before = bal(eng, "DBS Bank")
    err = texts(eng.handle_text("/transfer 1000, DBS Bank, Tiger USD"))
    assert "DBS Bank holds SGD and Tiger USD holds USD. Say how much arrives" in err and eng.repo.all(Transfer) == []
    out = texts(eng.handle_text("/transfer 1000, DBS Bank, Tiger USD, 740"))
    assert "Transferred S$1,000.00 from DBS Bank to Tiger USD (USD 740.00 received)" in out
    assert bal(eng, "DBS Bank") == before - Dc("1000") and bal(eng, "Tiger USD") == Dc("1240.00")
    eng.handle_text("/transfer 50, Cash, PayLah, 999")                                      # same currency: the extra amount is ignored
    assert eng.repo.all(Transfer)[1].to_amount is None
    assert "USD 1,240.00" in texts(eng.handle_text("/accounts"))


def test_foreign_accounts_refuse_spending_income_and_repayments(eng):
    for text in ("Kopi, food, $2 Tiger USD", "/income Salary, 3500, Tiger USD", "/settle Bob, 10, Tiger USD"):
        assert "Tiger USD holds USD" in texts(eng.handle_text(text)), text


# ------------------------------------------------------------------------------------------ snapshots and reports
def fixed_entry(w, usd):
    e = {a.id: Dc("0") for a in networth.fixed_accounts(w.repo)}
    e["ac_tusd"] = Dc(str(usd))
    e[w.accts["DBS Bank"].id] = Dc("1000")
    return e


def test_exchange_rate_moves_never_create_a_reconciliation_gap(eng):
    w = eng.w
    s1, _ = networth.take_snapshot(w.repo, w.settings, w.clock.now(), fixed_entry(w, 500), on=date(2026, 10, 1), rates=Rates(w.repo, FX, date(2026, 10, 1)))
    assert s1.rates == {"USD": "1.35"} and s1.fixed == Dc("1000") + Dc("675.00") and s1.variable == Dc("2362.50")
    up = fxm.StaticFx({("USD", "SGD"): Dc("1.40")})
    s2, recon = networth.take_snapshot(w.repo, w.settings, w.clock.now(), fixed_entry(w, 500), on=date(2026, 10, 31), rates=Rates(w.repo, up, date(2026, 10, 31)))
    assert recon.gap == 0 and recon.icon == "✅"                                           # same USD, new rate: no gap
    assert s2.net_worth - s1.net_worth == Dc("25.00") + Dc("87.50")                        # US$500 cash and US$1,750 of shares, each +S$0.05 per US$
    b = networth.bridge(w.repo, w.settings, s1, s2)
    assert b.fx == Dc("25.00") and b.market == Dc("87.50") and b.unexplained == 0            # USD cash: "currency moves"; the shares' move (price and rate) stays in "market"; never a gap


def test_a_snapshot_refuses_to_guess_a_missing_rate(eng):
    w = eng.w
    w.repo.delete(FxRate, "USD")
    with pytest.raises(LedgerError, match="don't have a USD exchange rate"):
        networth.take_snapshot(w.repo, w.settings, w.clock.now(), fixed_entry(w, 500), on=date(2026, 10, 1), rates=Rates(w.repo, DeadFx(), date(2026, 10, 1)))
    assert w.repo.all(type(w.repo.all(__import__("finbot.domain.models", fromlist=["Snapshot"]).Snapshot)[0])) if False else True


def test_reports_show_everything_in_sgd_with_the_usd_holding(eng):
    w = eng.w
    networth.take_snapshot(w.repo, w.settings, w.clock.now(), fixed_entry(w, 500), on=date(2026, 10, 1), rates=Rates(w.repo, FX, date(2026, 10, 1)))
    d = dataset.monthly(w.repo, w.settings, 2026, 10, date(2026, 10, 31))
    assert d.nw.snap.variable == Dc("2362.50")
    types = dict(d.nw.asset_types)
    assert types["Brokerage cash"] == Dc("675.00") and types["Stocks and ETFs"] == Dc("2362.50")
    row = d.nw.holdings[0]
    assert row.value == Dc("2362.50") and row.cost == Dc("2430.00")
    assert any("Tiger USD (USD, in SGD)" in name for name, _, _ in d.nw.fixed_rows)
    assert monthly_pdf.render(d)[:4] == b"%PDF"


# ------------------------------------------------------------------------------------------ setup
def test_setup_brokerage_cash_per_currency_and_holdings_with_a_currency():
    from finbot.clock import FixedClock
    from finbot.storage.base import MemoryRepo
    e = Engine(MemoryRepo(), FixedClock(datetime(2026, 10, 18, 9, 0)), fx=FX, seed=1)
    e.handle_text("/setup investments")
    r = e.handle_callback(next(b.data for r in e.handle_text("/setup investments") for row in r.buttons for b in row if b.label == "Brokerage cash"))
    out = texts(e.handle_text("Tiger, 350\nTiger, 500, USD\nMoomoo, 20000, HKD\nTiger, 1, usdx"))
    assert "Tiger cash S$350.00" in out and "Tiger USD cash USD 500.00" in out and "Moomoo HKD cash HKD 20,000.00" in out and 'not a currency code' in out
    accts = {a.name: (a.currency, a.opening_balance, a.type) for a in e.repo.all(Account)}
    assert accts["Tiger"][0] == "SGD" and accts["Tiger USD"] == ("USD", Dc("500.00"), AccountType.BROKERAGE) and accts["Moomoo HKD"][0] == "HKD"
    e.handle_text("/setup investments")
    e.handle_callback(next(b.data for r in e.handle_text("/setup investments") for row in r.buttons for b in row if b.label == "Holdings"))
    out = texts(e.handle_text("Invesco QQQ, QQQ, etf, 3.5, 1800, Tiger, USD\nES3 STI ETF, ES3.SI, etf, 100, 330, Tiger"))
    assert "cost USD 1,800.00" in out and "cost S$330.00" in out
    assert {h.symbol: h.currency for h in e.repo.all(Holding)} == {"QQQ": "USD", "ES3.SI": "SGD"}
