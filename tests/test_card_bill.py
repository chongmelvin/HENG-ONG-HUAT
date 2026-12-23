"""Paying a credit card bill is a transfer, never spending (so card purchases are not counted twice)."""
from datetime import datetime
from decimal import Decimal as Dc

import pytest

from finbot.bot.engine import Engine
from finbot.clock import FixedClock
from finbot.core import networth
from finbot.domain.models import Account, Bill, Expense, Transfer
from finbot.seed import apply_default_categories
from finbot.storage.base import MemoryRepo


@pytest.fixture
def eng():
    e = Engine(MemoryRepo(), FixedClock(datetime(2026, 10, 18, 9, 0)), seed=1)
    apply_default_categories(e.repo, e.now(), with_limits=False)
    e.handle_text("/setup accounts"); e.handle_text("DBS Bank, bank, 2000")
    e.handle_text("/setup cards"); e.handle_text("DBS, Altitude, 4444, 15, 22, 5000, 192, Mar, miles, 0, DBS Bank")
    e.handle_text("/setup pause")
    return e


def t(rs):
    return "\n".join(r.text for r in rs)


def card_bill(e):
    return next(b for b in e.repo.all(Bill) if b.is_transfer)


def bal(e, name):
    a = next(x for x in e.repo.all(Account) if x.name == name)
    return networth.computed_balances(e.repo, e.settings())[a.id]


def test_card_step_creates_the_payment_reminder_as_a_transfer(eng):
    b = card_bill(eng)
    card = next(a for a in eng.repo.all(Account) if a.name == "DBS Altitude")
    assert (b.name, b.due_day, b.is_transfer, b.ref_id, b.account_id) == ("DBS Altitude bill", 22, True, card.id, next(a.id for a in eng.repo.all(Account) if a.name == "DBS Bank"))


def test_paying_the_card_is_a_transfer_and_spending_is_counted_once(eng):
    eng.handle_text("Phone, bills, $38 DBS Altitude")
    eng.handle_text("Groceries, groceries, $62 DBS Altitude")
    assert len(eng.repo.all(Expense)) == 2 and bal(eng, "DBS Altitude") == Dc("-100.00")
    b = card_bill(eng)
    r = eng.handle_callback(f"x:billpaid:{b.id}")
    assert "transfer, not spending" in t(r)
    pay = next(btn for row in r[0].buttons for btn in row if btn.label.startswith("Pay what you owe (S$100.00)"))
    out = t(eng.handle_callback(pay.data))
    assert "a transfer, not an expense" in out
    assert len(eng.repo.all(Expense)) == 2 and len([x for x in eng.repo.all(Transfer) if x.status == "active"]) == 1     # no third expense
    assert bal(eng, "DBS Altitude") == Dc("0.00") and bal(eng, "DBS Bank") == Dc("1900.00")                               # owed cleared, bank down once
    assert sum(e.amount for e in eng.repo.all(Expense)) == Dc("100.00")                                                  # spending is still just the S$100 on the card


def test_reminder_says_it_is_a_transfer(eng):
    eng.clock.set(datetime(2026, 10, 19, 9, 0))                                              # three days before the 22nd
    assert "recorded as a transfer, never spending" in t(eng.run_jobs())


def test_without_a_paying_account_the_bot_asks_which_one(eng):
    b = card_bill(eng)
    b.account_id = ""
    eng.repo.update(b)
    r = eng.handle_callback(f"x:billpaid:{b.id}")
    assert "Which account did you pay DBS Altitude bill from?" in t(r)
    assert "I don't know the account Nowhere" in t(eng.handle_text("Nowhere"))
    out = t(eng.handle_text("DBS Bank"))
    assert "How much did you pay to the card?" in out and eng.repo.get(Bill, b.id).account_id


def test_bills_step_never_turns_a_card_payment_into_an_expense(eng):
    eng.handle_text("/setup bills")
    assert "already has a payment reminder" in t(eng.handle_text("DBS Altitude bill, 22, 800, variable, DBS Bank"))
    assert "already has a payment reminder" in t(eng.handle_text("DBS Card bill, 22, 800, variable, DBS Bank"))      # 'card' + the bank name finds the card
    assert "That looks like a credit card payment" in t(eng.handle_text("Visa card bill, 5, 100, variable"))
    ok = t(eng.handle_text("Phone, 23, 38, fixed, DBS Altitude, 3"))                                                  # a phone bill paid BY the card is a normal bill
    assert "✅ Phone due on day 23" in ok
    phone = next(b for b in eng.repo.all(Bill) if b.name == "Phone")
    assert not phone.is_transfer
    eng.handle_callback(f"x:billpaid:{phone.id}"); eng.handle_text("38")
    assert len(eng.repo.all(Expense)) == 1 and eng.repo.all(Expense)[0].payments[0].account_id == next(a.id for a in eng.repo.all(Account) if a.name == "DBS Altitude")


def test_a_card_bill_entered_in_the_bills_step_is_a_transfer_if_none_exists_yet(eng):
    eng.repo.delete(Bill, card_bill(eng).id)
    eng.handle_text("/setup bills")
    out = t(eng.handle_text("DBS Altitude bill, 22, 800, variable, DBS Bank"))
    assert "a payment to DBS Altitude on day 22, recorded as a transfer (never spending)" in out and card_bill(eng).is_transfer


def test_unknown_pay_from_is_refused_in_the_card_step(eng):
    eng.handle_text("/setup cards")
    assert "I don't know the account Nowhere to pay the bill from" in t(eng.handle_text("OCBC, 365, 1111, 8, 3, 3000, , , cashback, 0, Nowhere"))
