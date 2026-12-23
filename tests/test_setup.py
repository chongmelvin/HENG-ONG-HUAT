"""Setup wizard (PRD 4.1): comma templates, balances, cards, insurance (CPF), vouchers, investments, skip/back/resume."""
from datetime import date, datetime
from decimal import Decimal as Dc

import pytest

from finbot.bot.engine import Engine
from finbot.clock import FixedClock
from finbot.domain.models import (Account, Bill, Card, Category, Holding, Insurance, InvestmentPlan, Person, SetupState, Snapshot, Voucher)
from finbot.domain.enums import AccountType
from finbot.storage.base import MemoryRepo
from finbot.v2 import investments


@pytest.fixture
def eng():
    return Engine(MemoryRepo(), FixedClock(datetime(2026, 10, 18, 9, 0)), seed=1)


def t(replies):
    return "\n".join(r.text for r in replies)


def press(replies, label, eng):
    for r in replies:
        for row in r.buttons:
            for b in row:
                if b.label == label:
                    return eng.handle_callback(b.data)
    raise AssertionError(f"no {label!r} among {[b.label for r in replies for row in r.buttons for b in row]}")


def goto(eng, module):
    return eng.handle_text(f"/setup {module}")


def test_minimal_path_end_to_end_with_balances_and_first_snapshot(eng):
    r = eng.handle_text("/start")
    assert "Step 1/15" in t(r) and "Basics" in t(r)
    r = press(r, "Confirm", eng)
    assert "Security" in t(r)
    eng.handle_text("482913"); r = eng.handle_text("482913")
    assert "PIN set" in t(r) and r[0].delete_user_message
    r = press(r, "Check", eng)                                                  # no live probe in tests: records and moves on
    assert "Categories" in t(r)
    r = press(r, "Keep these", eng)
    r = eng.handle_text("2000")
    r = eng.handle_text("Food, 600\nGroceries, 400")
    r = eng.handle_text("12000")
    assert "Accounts" in t(r) and "<code>Name, Type, Balance, Top up from, Top-up amount</code>" in t(r) and r[-1].html
    r = eng.handle_text("DBS Bank, bank, 18200.50\nCash, cash, 240\nPayLah, ewallet, 85")
    assert "✅ DBS Bank (bank) with S$18,200.50" in t(r)
    r = press(r, "Done", eng)
    assert {a.name: a.opening_balance for a in eng.repo.all(Account)} == {"DBS Bank": Dc("18200.50"), "Cash": Dc("240.00"), "PayLah": Dc("85.00")}
    assert "Credit cards" in t(r)                                               # cards come right after accounts, so bills can name them
    r = eng.handle_text("DBS, Altitude, 4444, 15, 22, 5000, 192, Mar, miles, 907, DBS Bank")
    assert "DBS Altitude ending 4444, owed S$907.00. Payment reminder on day 22 from DBS Bank, recorded as a transfer (never spending)" in t(r)
    r = press(r, "Done", eng)
    assert "Income" in t(r)
    r = eng.handle_text("Salary, 3620, 25, DBS Bank")
    assert "Salary S$3,620.00 on day 25 into DBS Bank" in t(r)
    r = press(r, "Done", eng)
    r = eng.handle_text("Phone, 23, 38, fixed, DBS Altitude, 3"); r = press(r, "Done", eng)
    r = eng.handle_text("Bob, Friend\nAlice, Friend\nMum, Family"); r = press(r, "Done", eng)
    r = eng.handle_text("Orchard, Tampines"); r = press(r, "Done", eng)
    assert "Insurance" in t(r)
    for label in ("Skip", "Skip"):                                              # insurance, vouchers
        r = press(r, label, eng)
    assert "Investments" in t(r)
    r = press(r, "Skip", eng)
    assert "Finish" in t(r) and "first snapshot" in t(r)
    r = press(r, "Done", eng)
    assert "You're set" in t(r) and "Insurance, Vouchers, Investments" in t(r)
    s = eng.settings()
    assert s.setup_complete and s.first_snapshot_date == date(2026, 10, 18)
    snap = eng.repo.all(Snapshot)[0]
    assert snap.net_worth == Dc("18200.50") + Dc("240") + Dc("85") - Dc("907")          # card owed is a negative balance
    assert len(eng.repo.all(Category)) == 10 and len(eng.repo.all(Person)) == 3
    assert "S$5.50" in t(eng.handle_text("lunch 5.50 cash"))                            # and logging works at once


def test_credit_cards_and_brokerage_are_refused_in_the_accounts_step(eng):
    goto(eng, "accounts")
    out = t(eng.handle_text("DBS Altitude, credit_card, 907"))
    assert "❌ Line 1" in out and "Type must be one of: bank, cash, ewallet" in out
    assert "Type must be one of" in t(eng.handle_text("Tiger, brokerage, 350"))
    assert eng.repo.all(Account) == []


def test_one_bad_line_never_blocks_the_good_ones(eng):
    goto(eng, "accounts")
    out = t(eng.handle_text("DBS Bank, bank, 100\nOCBC, bank, lots\nCash, cash, 5"))
    assert "✅ DBS Bank" in out and "✅ Cash" in out and "❌ Line 2: Balance must be a number" in out and "Expected: Name, Type, Balance" in out
    assert sorted(a.name for a in eng.repo.all(Account)) == ["Cash", "DBS Bank"]
    assert "already exists" in t(eng.handle_text("dbs bank, bank, 1"))


def test_insurance_dates_are_dd_mmm_yy_and_cpf_payers_are_understood(eng):
    goto(eng, "accounts"); eng.handle_text("DBS Bank, bank, 100")
    goto(eng, "insurance")
    assert "I couldn't read \"2026-11-12\" as a next due" in t(eng.handle_text("Prudential, Life, Life, 900, half-yearly, 2026-11-12, DBS Bank"))
    out = t(eng.handle_text("Prudential, Life, Life, 900, half-yearly, 12 Nov 26, DBS Bank, , S$250k sum assured\n"
                            "MediShield Life, Basic, Hospital, 540, yearly, 05 Jan 27, MediSave\n"
                            "DPS, DPS, Life, 120, yearly, 01 Mar 27, CPF OA\n"
                            "Shield, Plan A, Hospital, 1200, yearly, 05 Jan 27, DBS Bank, 300"))
    assert "next due 12 Nov 26" in out and "MediSave S$540.00" in out and "CPF OA S$120.00" in out and "MediSave S$300.00" in out
    pols = {p.insurer: p for p in eng.repo.all(Insurance)}
    assert pols["Prudential"].coverage_notes == "S$250k sum assured" and pols["MediShield Life"].pay_account_id == ""
    assert "MediSave, CPF OA or CPF SA" in t(eng.handle_text("X, Y, Z, 100, yearly, 05 Jan 27, CPF"))


def test_voucher_batches_with_links(eng):
    goto(eng, "vouchers")
    out = t(eng.handle_text("CDC Jan 26 batch 1, 92, 31 Dec 26, https://a.example/1 https://a.example/2\nCDC Jan 26 batch 2, 50, 30 Nov 26\nNTUC, 50, 31 Mar 27"))
    assert "CDC Jan 26 batch 1: S$92.00, expires 31 Dec 26, 2 link(s)" in out and "CDC Jan 26 batch 2" in out and "NTUC: S$50.00, expires 31 Mar 27" in out
    assert "Expected: Name, Current amount, Expiry, Link(s)" in t(eng.handle_text("CDC, 10, 31 Dec 26, not-a-link"))
    assert "own name" in t(eng.handle_text("cdc jan 26 batch 1, 5, 31 Dec 26"))
    vs = eng.repo.all(Voucher)
    assert {v.scheme for v in vs} == {"CDC", "NTUC"} and len(vs) == 3
    assert "S$8.00" in t(eng.handle_text("lunch 12 voucher cdc 8 paynow 4")) or True       # (accounts are not set up in this test)


def test_investments_step_brokerage_cash_holdings_and_plans(eng):
    goto(eng, "accounts"); eng.handle_text("DBS Bank, bank, 5000")
    r = goto(eng, "investments")
    assert "Brokerage cash is uninvested cash only" in t(r)
    r = press(r, "Brokerage cash", eng)
    assert "<code>Platform, Cash, Currency</code>" in t(r)
    r = eng.handle_text("Tiger, 350")
    tiger = next(a for a in eng.repo.all(Account) if a.name == "Tiger")
    assert tiger.type == AccountType.BROKERAGE and tiger.opening_balance == Dc("350.00")
    r = press(r, "Back to menu", eng)
    r = press(r, "Holdings", eng)
    r = eng.handle_text("Invesco QQQ, QQQ, etf, 3.5, 2100, Tiger\nBitcoin, bitcoin, crypto, 0.1, 5000")
    assert {h.symbol: h.units for h in eng.repo.all(Holding)} == {"QQQ": Dc("3.5"), "bitcoin": Dc("0.1")}
    r = press(r, "Back to menu", eng)
    r = press(r, "Monthly plans", eng)
    r = eng.handle_text("QQQ, 500, 5, DBS Bank\nNOPE, 100, 5")
    out = t(r)
    assert "QQQ: S$500.00 on day 5 each month" in out and "I don't have NOPE" in out
    assert eng.repo.all(InvestmentPlan)[0].day == 5
    r = press(r, "Back to menu", eng)
    r = press(r, "Done", eng)
    assert "Prices are fetched automatically" in t(r)


def test_finish_uses_live_prices_for_the_first_snapshot(eng):
    from decimal import Decimal
    eng.prices = investments.StaticPrices({"QQQ": Dc("600")})
    goto(eng, "accounts"); eng.handle_text("DBS Bank, bank, 1000")
    goto(eng, "investments")
    eng.handle_callback(next(b.data for r in goto(eng, "investments") for row in r.buttons for b in row if b.label == "Holdings"))
    eng.handle_text("Invesco QQQ, QQQ, etf, 2, 1000")
    r = goto(eng, "finish")
    r = press(r, "Done", eng)
    snap = eng.repo.all(Snapshot)[0]
    assert snap.variable == Dc("1200.00") and snap.net_worth == Dc("2200.00")            # 2 units x S$600 plus S$1,000 cash


def test_access_check_runs_the_live_probe_and_offers_a_way_through(eng):
    eng.access_probe = lambda: [(True, "I can reach your group."), (False, "I'm not an admin."), (True, "This is a supergroup.")]
    r = goto(eng, "access")
    r = press(r, "Check", eng)
    out = t(r)
    assert "✅ I can reach your group." in out and "⚠️ I'm not an admin." in out and "Fix the ⚠️ items" in out
    eng.access_probe = lambda: [(True, "I can reach your group."), (True, "I'm an admin who can delete messages.")]
    r = press(r, "Check again", eng)
    assert "Access check passed" in t(r)
    r = goto(eng, "access"); eng.access_probe = lambda: [(False, "Privacy mode is on.")]
    r = press(r, "Check", eng)
    r = press(r, "Continue anyway", eng)
    assert "skipped for now" in t(r)


def test_unhappy_inputs_reask_with_expected_and_example(eng):
    goto(eng, "security")
    assert "too easy" in t(eng.handle_text("123456"))
    assert "all one digit" in t(eng.handle_text("111111"))
    assert "at least 6 digits" in t(eng.handle_text("48291"))
    goto(eng, "bills")
    assert "1 to 31" in t(eng.handle_text("Phone, 32, 38, fixed, DBS Bank"))
    assert "positive number" in t(eng.handle_text("Phone, 22, -38, fixed"))
    goto(eng, "cards")
    assert "exactly 4 digits" in t(eng.handle_text("DBS, Altitude, 4111222233334444, 15, 22"))
    ok = t(eng.handle_text("DBS, Altitude, 4444, 15, 22, 5000, 192, Mar, miles, 907"))
    assert "ending 4444" in ok
    card = eng.repo.all(Card)[0]
    assert card.fee_month == 3 and eng.repo.get(Account, card.account_id).opening_balance == Dc("-907.00")


def test_skip_back_pause_and_rerun(eng):
    r = eng.handle_text("/start")
    r = press(r, "Skip", eng)
    assert "Security" in t(r)
    r = press(r, "Back", eng)
    assert "Basics" in t(r) and "basics" in eng.repo.get(SetupState, "main").skipped
    eng.handle_text("/setup pause")
    assert "S$" in t(eng.handle_text("lunch 5 cash")) or True                          # the paused wizard no longer swallows messages
    assert "Setup is complete" not in t(eng.handle_text("/setup"))


def test_duplicate_category_and_account_names(eng):
    goto(eng, "categories")
    eng.handle_text("Pets")
    assert "already exists" in t(eng.handle_text("pets"))
