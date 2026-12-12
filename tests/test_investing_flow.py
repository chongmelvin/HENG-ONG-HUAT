"""/buy, /invest plan, the daily plan reminders, CPF-paid insurance reminders, and the cash-only snapshot for brokerage."""
from datetime import date, datetime
from decimal import Decimal as Dc

import pytest

from finbot.bot.engine import Engine
from finbot.core import networth
from finbot.domain.enums import HoldingType
from finbot.domain.models import Account, Expense, Holding, Trade
from finbot.v2 import investments


@pytest.fixture
def eng(world):
    from datetime import timedelta
    e = Engine(world.repo, world.clock, seed=1)
    e.w = world
    e.gate.unlocked_until = world.clock.now() + timedelta(days=3650)      # /invest, /insurance and /snapshot need the PIN; unlocked here
    e.prices = investments.StaticPrices({"QQQ": Dc("500")})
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


def add_qqq(eng):
    return texts(eng.handle_text("/invest add Invesco QQQ, QQQ, etf, 3.5, 2100, Tiger"))


def test_buy_s100_of_qqq_is_a_fractional_purchase_and_not_an_expense(eng):
    assert "Added Invesco QQQ: 3.5 units, cost S$2,100.00" in add_qqq(eng)
    before = networth.computed_balances(eng.repo, eng.w.settings)[eng.w.accts["DBS Bank"].id]
    r = eng.handle_text("/buy QQQ, 100, amount, , DBS Bank")
    out = texts(r)
    assert "Bought 0.2 QQQ for S$100.00, paid from DBS Bank" in out and "You now hold 3.7 units (cost S$2,200.00)" in out
    assert "Units are estimated at S$500.00 each" in out and "not spending" in out
    assert [e for e in eng.repo.all(Expense)] == []
    assert networth.computed_balances(eng.repo, eng.w.settings)[eng.w.accts["DBS Bank"].id] == before - Dc("100")
    adj = press(eng, r, "Adjust units")
    assert "How many units" in texts(adj)
    assert "I need a number of units" in texts(eng.handle_text("about 0.2"))
    out = texts(eng.handle_text("0.198732"))
    assert "Corrected: 0.198732 QQQ" in out and "You now hold 3.698732 units" in out


def test_buy_by_units_with_a_date_and_all_the_errors(eng):
    add_qqq(eng)
    out = texts(eng.handle_text("/buy QQQ, 0.25, units, 480, DBS Bank, 05 Oct 26"))
    assert "Bought 0.25 QQQ for S$120.00" in out and "estimated" not in out
    t = eng.repo.all(Trade)[0]
    assert t.date == date(2026, 10, 5) and not t.estimated
    assert "I don't have NOPE" in texts(eng.handle_text("/buy NOPE, 100, amount"))
    assert "I don't know the account Nowhere" in texts(eng.handle_text("/buy QQQ, 100, amount, , Nowhere"))
    assert "I couldn't read \"2026-10-05\" as a date" in texts(eng.handle_text("/buy QQQ, 100, amount, , DBS Bank, 2026-10-05"))
    assert "Expected: Symbol, Value, Amount or units" in texts(eng.handle_text("/buy QQQ, lots, amount"))
    assert "future" in texts(eng.handle_text("/buy QQQ, 100, amount, , DBS Bank, 25 Dec 30"))
    assert "Example: /buy QQQ, 100, amount" in texts(eng.handle_text("/buy"))


def test_buy_uses_the_platform_cash_account_by_default(eng):
    eng.handle_text("/invest add Invesco QQQ, QQQ, etf, 3.5, 2100, Tiger")
    tiger = eng.repo.add(Account(id="ac_t", name="Tiger", type=__import__("finbot.domain.enums", fromlist=["AccountType"]).AccountType.BROKERAGE, opening_balance=Dc("350")))
    out = texts(eng.handle_text("/buy QQQ, 100, amount"))
    assert "paid from Tiger" in out
    assert networth.computed_balances(eng.repo, eng.w.settings)["ac_t"] == Dc("250.00")


def test_monthly_plan_reminds_daily_and_stops_when_logged(eng):
    add_qqq(eng)
    assert "QQQ: S$500.00 on day 5 each month" in texts(eng.handle_text("/invest plan QQQ, 500, 5, DBS Bank"))
    assert "QQQ: S$500.00 on day 5 from DBS Bank" in texts(eng.handle_text("/invest plan"))
    w = eng.w
    w.clock.set(datetime(2026, 10, 4, 9, 0))
    assert "isn't logged" not in texts(eng.run_jobs())
    w.clock.set(datetime(2026, 10, 5, 9, 0))
    r = eng.run_jobs()
    assert "QQQ: your S$500.00 monthly buy (planned for the 5th) isn't logged yet" in texts(r)
    assert [b.label for b in r[0].buttons[0]] == ["Log S$500 now", "Skip this month", "Snooze 3 days"]
    w.clock.set(datetime(2026, 10, 6, 9, 0))
    r = eng.run_jobs()
    assert "isn't logged yet" in texts(r)                                            # daily until logged
    out = texts(press(eng, r, "Log S$500 now"))
    assert "Bought 1 QQQ for S$500.00, paid from DBS Bank" in out
    w.clock.set(datetime(2026, 10, 7, 9, 0))
    assert "isn't logged yet" not in texts(eng.run_jobs())                           # logged: quiet for the rest of the month
    w.clock.set(datetime(2026, 11, 5, 9, 0))
    r = eng.run_jobs()
    assert "isn't logged yet" in texts(r)                                            # a new month starts fresh
    assert "Skipped QQQ for this month" in texts(press(eng, r, "Skip this month"))
    w.clock.set(datetime(2026, 11, 6, 9, 0))
    assert "isn't logged yet" not in texts(eng.run_jobs())
    w.clock.set(datetime(2026, 12, 5, 9, 0))
    r = eng.run_jobs()
    assert "I'll remind you about QQQ again in 3 days" in texts(press(eng, r, "Snooze 3 days"))


def test_cpf_paid_premium_reminder_is_a_heads_up_and_never_spending(eng):
    eng.handle_text("/insurance add MediShield Life, Basic, Hospital, 540, yearly, 21 Oct 26, MediSave")
    r = eng.run_jobs()
    out = texts(r)
    assert "MediShield Life Basic (S$540.00) comes out of MediSave on Wed 21 Oct 26 (in 3 days)" in out
    assert "isn't counted as spending" in out and [b.label for b in r[0].buttons[0]] == ["Noted", "Snooze"]
    bill_id = r[0].buttons[0][0].data.split(":")[2]
    out = texts(eng.handle_callback(f"x:billpaid:{bill_id}"))
    assert "Noted" in out and "MediSave" in out and "not counted in your spending" in out
    assert eng.repo.all(Expense) == []
    assert "comes from CPF" in texts(eng.handle_text("/insurance"))


def test_snapshot_asks_for_brokerage_cash_only(eng):
    from finbot.domain.enums import AccountType
    eng.repo.add(Account(id="ac_t", name="Tiger", type=AccountType.BROKERAGE, opening_balance=Dc("350")))
    add_qqq(eng)
    r = eng.handle_text("/snapshot")
    seen = []
    for _ in range(10):
        if "Step" not in texts(r):
            break
        seen.append(texts(r))
        r = eng.handle_text("100")
    tiger_prompt = next(s for s in seen if "Tiger" in s)
    assert "cash only" in tiger_prompt and "not your portfolio total" in tiger_prompt
