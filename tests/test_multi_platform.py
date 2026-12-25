"""The same stock or coin held on several platforms (BTC on Coinbase and on Binance)."""
from datetime import date, datetime, timedelta
from decimal import Decimal as Dc

import pytest

from finbot.bot.engine import Engine
from finbot.core import networth
from finbot.domain.enums import AccountType
from finbot.domain.models import Account, Holding, InvestmentPlan, Trade
from finbot.reports import dataset, monthly_pdf
from finbot.v2 import investments


class CountingPrices(investments.StaticPrices):
    calls = 0

    def price(self, h, on):
        CountingPrices.calls += 1
        return super().price(h, on)


@pytest.fixture
def eng(world):
    w = world
    for n in ("Coinbase", "Binance"):
        w.repo.add(Account(id=f"ac_{n.lower()}", name=n, type=AccountType.BROKERAGE, opening_balance=Dc("1000"), aliases=[n.lower()]))
    CountingPrices.calls = 0
    e = Engine(w.repo, w.clock, prices=CountingPrices({"bitcoin": Dc("100000"), "QQQ": Dc("500")}), seed=1)
    e.gate.unlocked_until = w.clock.now() + timedelta(days=3650)
    e.w = w
    e.handle_text("/invest add Bitcoin, bitcoin, crypto, 0.1, 5000, Coinbase")
    e.handle_text("/invest add Bitcoin, bitcoin, crypto, 0.05, 2800, Binance")
    return e


def texts(rs):
    return "\n".join(r.text for r in rs)


def press(eng, rs, label):
    for r in rs:
        for row in r.buttons:
            for b in row:
                if b.label == label:
                    return eng.handle_callback(b.data)
    raise AssertionError(f"no button {label!r} in {[b.label for r in rs for row in r.buttons for b in row]}")


def units(eng, platform):
    return next(h.units for h in eng.repo.all(Holding) if h.platform == platform)


def test_same_symbol_on_two_platforms_is_allowed_but_not_twice_on_one(eng):
    assert {h.platform for h in eng.repo.all(Holding)} == {"Coinbase", "Binance"}
    assert "bitcoin on Coinbase already exists" in texts(eng.handle_text("/invest add Bitcoin, bitcoin, crypto, 1, 100, Coinbase"))
    assert "Added Invesco QQQ" in texts(eng.handle_text("/invest add Invesco QQQ, QQQ, etf, 3, 1000"))                # no platform
    assert "Added Invesco QQQ" in texts(eng.handle_text("/invest add Invesco QQQ, QQQ, etf, 3, 1000, Tiger"))          # same symbol, now on a platform
    assert "QQQ already exists" in texts(eng.handle_text("/invest add Invesco QQQ, QQQ, etf, 1, 100"))


def test_setup_accepts_the_second_platform_and_refuses_the_repeat():
    from finbot.clock import FixedClock
    from finbot.storage.base import MemoryRepo
    e = Engine(MemoryRepo(), FixedClock(datetime(2026, 10, 18, 9, 0)), seed=1)
    e.handle_callback(next(b.data for r in e.handle_text("/setup investments") for row in r.buttons for b in row if b.label == "Holdings"))
    out = texts(e.handle_text("Bitcoin, bitcoin, crypto, 0.1, 5000, Coinbase\nBitcoin, bitcoin, crypto, 0.05, 2800, Binance\nBitcoin, bitcoin, crypto, 1, 10, Binance"))
    assert out.count("✅") == 2 and "❌ Line 3: bitcoin on Binance already exists" in out


def test_buy_picks_the_holding_from_the_paying_account_or_an_at_name(eng):
    out = texts(eng.handle_text("/buy bitcoin, 1000, amount, , Binance"))
    assert "Bought 0.01 bitcoin (Binance)" in out and units(eng, "Binance") == Dc("0.06") and units(eng, "Coinbase") == Dc("0.1")
    eng.handle_text("/buy bitcoin@Coinbase, 1000, amount, , DBS Bank")
    assert units(eng, "Coinbase") == Dc("0.11") and units(eng, "Binance") == Dc("0.06")


def test_buy_asks_when_nothing_says_which_platform(eng):
    r = eng.handle_text("/buy bitcoin, 1000, amount, , DBS Bank")
    assert "held on more than one platform" in texts(r) and eng.repo.all(Trade) == []
    labels = [b.label for row in r[0].buttons for b in row]
    assert labels[:2] == ["Bitcoin (Coinbase)", "Bitcoin (Binance)"]
    out = texts(press(eng, r, "Bitcoin (Coinbase)"))
    assert "Bought 0.01 bitcoin (Coinbase)" in out and units(eng, "Coinbase") == Dc("0.11") and units(eng, "Binance") == Dc("0.05")
    r = eng.handle_text("/buy bitcoin, 1000, amount")
    assert "Cancelled" in texts(press(eng, r, "Cancel")) and len(eng.repo.all(Trade)) == 1


def test_plans_need_the_platform_when_the_symbol_is_on_several(eng):
    out = texts(eng.handle_text("/invest plan bitcoin, 100, 5"))
    assert "bitcoin is held on Coinbase and Binance. Name one, for example bitcoin@Coinbase" in out
    assert "bitcoin: S$100.00 on day 5" in texts(eng.handle_text("/invest plan bitcoin@Binance, 100, 5, DBS Bank"))
    plan = eng.repo.all(InvestmentPlan)[0]
    assert eng.repo.get(Holding, plan.holding_id).platform == "Binance"


def test_invest_list_labels_each_platform_and_combines_the_symbol(eng):
    out = texts(eng.handle_text("/invest refresh"))
    assert "Bitcoin (Coinbase)" in out and "Bitcoin (Binance)" in out
    assert "bitcoin total: S$15,000 across Coinbase, Binance" in out                      # 0.15 x S$100,000
    assert "bitcoin is 100% of your investments across all platforms" in out
    assert investments.holding_label(eng.repo, eng.repo.all(Holding)[0]) == "Bitcoin (Coinbase)"
    eng.handle_text("/invest add Invesco QQQ, QQQ, etf, 3, 1000, Tiger")
    assert investments.holding_label(eng.repo, next(h for h in eng.repo.all(Holding) if h.symbol == "QQQ")) == "Invesco QQQ"      # one platform: plain name


def test_a_symbol_is_priced_once_however_many_platforms_hold_it(eng):
    CountingPrices.calls = 0
    investments.refresh_prices(eng.repo, eng.prices, date(2026, 10, 18))
    assert CountingPrices.calls == 1
    assert {h.price for h in eng.repo.all(Holding)} == {Dc("100000.0000")}


def test_giving_a_platform_to_an_old_holding(eng):
    eng.handle_text("/invest add Invesco QQQ, QQQ, etf, 3, 1000")
    assert "Invesco QQQ is now on Tiger" in texts(eng.handle_text("/invest platform QQQ, Tiger"))
    assert "exactly one QQQ holding without a platform" in texts(eng.handle_text("/invest platform QQQ, Moomoo"))
    assert "Expected: Symbol, Platform" in texts(eng.handle_text("/invest platform QQQ"))


def test_report_shows_one_slice_per_symbol_and_both_platform_rows(eng):
    w = eng.w
    eng.handle_text("/invest refresh")
    entered = {a.id: Dc("0") for a in networth.fixed_accounts(w.repo)}
    networth.take_snapshot(w.repo, w.settings, w.clock.now(), entered, on=date(2026, 10, 1))
    d = dataset.monthly(w.repo, w.settings, 2026, 10, date(2026, 10, 31))
    assert sorted(r.label for r in d.nw.holdings) == ["Bitcoin (Binance)", "Bitcoin (Coinbase)"]
    assert dict(d.nw.asset_types)["Crypto"] == Dc("15000.00")
    assert monthly_pdf.render(d)[:4] == b"%PDF"
