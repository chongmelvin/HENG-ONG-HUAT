"""Vouchers with names and links, CPF-paid insurance, fractional investment purchases and monthly plans."""
from datetime import date, datetime
from decimal import Decimal as Dc

import pytest

from finbot.core import bills, insurance, networth, vouchers
from finbot.core.ledger import LedgerError
from finbot.domain.enums import AccountType, HoldingType
from finbot.domain.models import Account, Bill, Holding, Voucher
from finbot.v2 import investments


def test_voucher_batches_have_names_links_and_a_scheme_account(world):
    w = world
    a = vouchers.add_voucher(w.repo, w.clock.now(), "CDC Jan 26 batch 1", Dc("92"), date(2026, 12, 31), links=["https://a.example/1"])
    b = vouchers.add_voucher(w.repo, w.clock.now(), "CDC Jan 26 batch 2", Dc("50"), date(2026, 11, 30))
    c = vouchers.add_voucher(w.repo, w.clock.now(), "Grab Food credit", Dc("10"), date(2026, 12, 1))
    assert (a.scheme, a.label, a.links) == ("CDC", "CDC Jan 26 batch 1", ["https://a.example/1"]) and b.scheme == "CDC" and c.scheme == "Grab Food credit"
    assert sum(1 for x in w.repo.all(Account) if x.name == "CDC") == 1                      # the demo world already had it
    assert any(x.name == "Grab Food credit" and x.type == AccountType.VOUCHER for x in w.repo.all(Account))
    with pytest.raises(LedgerError, match="own name"):
        vouchers.add_voucher(w.repo, w.clock.now(), "cdc jan 26 batch 1", Dc("5"), date(2026, 12, 31))
    plan = vouchers.plan_consumption(w.repo, "CDC", Dc("60"), date(2026, 10, 18))           # earliest expiry first, across batches
    assert [(v.label, amt) for v, amt in plan] == [("CDC Jan 26 batch 2", Dc("50")), ("CDC Jan 26 batch 1", Dc("10"))]


def test_insurance_paid_from_medisave_is_a_reminder_not_spending(world):
    w = world
    ins, _ = insurance.add_policy(w.repo, w.clock.now(), insurer="MediShield Life", product="Basic", type="Hospital", premium=Dc("540"),
                                  frequency="yearly", next_due=date(2027, 1, 5), paid_by="MediSave")
    assert (ins.cpf_source, ins.cpf_part, ins.pay_account_id) == ("medisave", Dc("540"), "")
    bill = w.repo.find(Bill, ref_id=ins.id)[0]
    assert bills.is_cpf_only(bill) and bill.amount == 0 and bill.memo_cpf == Dc("540")
    assert bills.mark_paid(w.repo, w.settings, w.clock.now(), bill.id, Dc("540")) is None  # noted, no expense created
    from finbot.domain.models import Expense
    assert w.repo.all(Expense) == []
    s = insurance.summary(w.repo, date(2026, 10, 19))
    assert s["annual"] == Dc("540") and s["cpf_annual"] == Dc("540") and s["cash_annual"] == 0


def test_integrated_shield_style_split_records_only_the_cash_part(world):
    w = world
    ins, _ = insurance.add_policy(w.repo, w.clock.now(), insurer="Shield", product="Plan A", type="Hospital", premium=Dc("1200"), frequency="yearly",
                                  next_due=date(2027, 1, 5), paid_by="DBS Bank", cpf_part=Dc("300"))
    bill = w.repo.find(Bill, ref_id=ins.id)[0]
    assert bill.amount == Dc("900") and bill.memo_cpf == Dc("300") and bill.account_id == w.accts["DBS Bank"].id and ins.cpf_source == "medisave"
    res = bills.mark_paid(w.repo, w.settings, w.clock.now(), bill.id, Dc("900"))
    assert res.expense.amount == Dc("900")
    with pytest.raises(LedgerError, match="can't be more"):
        insurance.add_policy(w.repo, w.clock.now(), insurer="X", product="Y", type="Z", premium=Dc("100"), frequency="yearly", next_due=date(2027, 1, 5), paid_by="DBS Bank", cpf_part=Dc("200"))
    with pytest.raises(LedgerError, match="MediSave, CPF OA or CPF SA"):
        insurance.resolve_payer(w.repo, "CPF")
    assert insurance.resolve_payer(w.repo, "CPF OA") == ("", "cpf_oa")
    with pytest.raises(LedgerError, match="I don't know the account"):
        insurance.resolve_payer(w.repo, "Nowhere Bank")


def holding(w, symbol="QQQ", price="500", units="1", cost="450"):
    return investments.add_holding(w.repo, w.clock.now(), name="Invesco QQQ", symbol=symbol, type=HoldingType.ETF, units=Dc(units), cost_basis=Dc(cost)), Dc(price)


def test_buy_by_amount_gives_fractional_units_and_moves_cash_not_spending(world):
    w = world
    h, price = holding(w)
    h.price = price
    w.repo.update(h)
    first = networth.computed_balances(w.repo, w.settings)[w.accts["DBS Bank"].id]
    t = investments.record_buy(w.repo, w.clock.now(), h, value=Dc("100"), mode="amount", account_id=w.accts["DBS Bank"].id)
    assert t.units == Dc("0.200000") and t.estimated and t.amount == Dc("100.00")           # S$100 of a S$500 share
    h2 = w.repo.get(Holding, h.id)
    assert h2.units == Dc("1.200000") and h2.cost_basis == Dc("550.00")
    assert networth.computed_balances(w.repo, w.settings)[w.accts["DBS Bank"].id] == first - Dc("100")
    from finbot.domain.models import Expense
    assert w.repo.all(Expense) == []                                                           # never an expense
    fixed = investments.set_trade_units(w.repo, w.clock.now(), t.id, Dc("0.198732"))          # the broker's exact figure
    assert not fixed.estimated and w.repo.get(Holding, h.id).units == Dc("1.198732") and fixed.amount == Dc("100.00")


def test_buy_by_units_and_missing_price_and_bad_account(world):
    w = world
    h, _ = holding(w)                                                                          # no price fetched yet
    with pytest.raises(LedgerError, match="don't have a price for QQQ"):
        investments.record_buy(w.repo, w.clock.now(), h, value=Dc("100"), mode="amount")
    t = investments.record_buy(w.repo, w.clock.now(), h, value=Dc("0.25"), mode="units", price=Dc("480"))
    assert t.amount == Dc("120.00") and not t.estimated
    with pytest.raises(LedgerError, match="Pay from one of your accounts"):
        investments.record_buy(w.repo, w.clock.now(), h, value=Dc("0.25"), mode="units", price=Dc("480"), account_id=w.accts["CDC"].id)


def test_monthly_plan_reminds_daily_until_logged_skipped_or_month_ends(world):
    w = world
    h, price = holding(w)
    h.price = price
    w.repo.update(h)
    plan = investments.add_plan(w.repo, w.clock.now(), h, Dc("500"), 5, w.accts["DBS Bank"].id)
    assert investments.plans_due(w.repo, date(2026, 10, 4)) == []                              # not yet
    for d in (5, 6, 20, 31):
        assert [p.id for p, _ in investments.plans_due(w.repo, date(2026, 10, d))] == [plan.id]    # every day until logged
    investments.snooze_plan(w.repo, plan.id, date(2026, 10, 6), 3)
    assert investments.plans_due(w.repo, date(2026, 10, 8)) == [] and investments.plans_due(w.repo, date(2026, 10, 9)) != []
    investments.skip_plan(w.repo, plan.id, date(2026, 10, 9))
    assert investments.plans_due(w.repo, date(2026, 10, 20)) == []                             # skipped for October only
    assert investments.plans_due(w.repo, date(2026, 11, 5)) != []                              # a new month starts fresh
    t = investments.log_plan_buy(w.repo, datetime(2026, 11, 5, 9, 0), plan.id)
    assert t.amount == Dc("500.00") and investments.plans_due(w.repo, date(2026, 11, 6)) == []  # logged: no more reminders this month
    again = investments.add_plan(w.repo, w.clock.now(), h, Dc("600"), 10)                      # one plan per holding: this updates it
    assert again.id == plan.id and again.amount == Dc("600")


def test_net_worth_bridge_treats_buys_as_contributions(world):
    from finbot.core.ledger import create_income
    w = world
    h, price = holding(w, units="1", cost="450")
    h.price = price
    w.repo.update(h)
    first = {a.id: Dc("1000") for a in networth.fixed_accounts(w.repo)}
    s1, _ = networth.take_snapshot(w.repo, w.settings, w.clock.now(), first, on=date(2026, 10, 1))
    investments.record_buy(w.repo, w.clock.now(), h, value=Dc("100"), mode="amount", account_id=w.accts["DBS Bank"].id, on=date(2026, 10, 10))
    h = w.repo.get(Holding, h.id)
    h.price = Dc("520")                                                                        # a market move
    w.repo.update(h)
    entered = dict(first)
    entered[w.accts["DBS Bank"].id] = Dc("900")
    s2, recon = networth.take_snapshot(w.repo, w.settings, w.clock.now(), entered, on=date(2026, 10, 31))
    assert recon.gap == 0                                                                      # the buy is explained, no gap
    b = networth.bridge(w.repo, w.settings, s1, s2)
    assert b.market == Dc("24.00") and b.unexplained == 0                                      # 1.2 units x (520-500)
