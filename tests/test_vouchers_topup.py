"""Payment-list entries (name the voucher and the amount) and linked top-up accounts."""
from datetime import date, datetime
from decimal import Decimal as Dc

import pytest

from finbot.bot.engine import Engine
from finbot.core import networth, vouchers
from finbot.domain.models import Account, Expense, Transfer, Voucher


@pytest.fixture
def eng(world):
    e = Engine(world.repo, world.clock, seed=1)
    e.w = world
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


def add_v(eng, name, amount, exp):
    return vouchers.add_voucher(eng.repo, eng.now(), name, Dc(str(amount)), exp)


def saved(eng):
    return [e for e in eng.repo.all(Expense) if e.status == "active"]


def bal(eng, name):
    a = next(x for x in eng.repo.all(Account) if x.name == name)
    return networth.computed_balances(eng.repo, eng.settings())[a.id]


# --------------------------------------------------------------------------- vouchers named as payments
def test_the_exact_example_from_the_user(eng):
    add_v(eng, "2026 CDC", 92, date(2026, 12, 31))
    out = texts(eng.handle_text("Chicken rice, food, $5 2026 CDC, $1.80 PAYLAH"))
    assert "S$6.80, Food, 2026 CDC S$5.00 + PayLah S$1.80" in out and "🎟 2026 CDC left: S$87.00" in out
    e = saved(eng)[0]
    assert e.amount == Dc("6.80") and [(eng.repo.get(Account, p.account_id).name, p.amount) for p in e.payments] == [("2026 CDC", Dc("5.00")), ("PayLah", Dc("1.80"))]
    assert eng.repo.all(Voucher)[0].remaining == Dc("87.00")
    assert bal(eng, "PayLah") == Dc("-1.80")                                            # only the PayLah part touches PayLah


def test_a_single_payment_and_undo_restores_the_voucher(eng):
    add_v(eng, "2026 CDC", 92, date(2026, 12, 31))
    assert "S$6.80, Food, PayLah" in texts(eng.handle_text("Chicken rice, food, $6.80 PAYLAH"))
    eng.w.clock.advance(seconds=30)                                                      # (the frozen test clock would tie the two timestamps)
    eng.handle_text("Kopi, food, $5 2026 cdc")
    assert eng.repo.all(Voucher)[0].remaining == Dc("87.00")
    assert "Removed your last entry" in texts(eng.handle_text("/undo"))
    assert eng.repo.all(Voucher)[0].remaining == Dc("92.00")                            # the voucher is given back


def test_a_scheme_name_uses_the_earliest_expiry_and_a_batch_name_uses_that_batch(eng):
    b1 = add_v(eng, "CDC Jan 26 batch 1", 92, date(2026, 12, 31))
    b2 = add_v(eng, "CDC Jan 26 batch 2", 50, date(2026, 11, 30))
    eng.handle_text("Kopi, food, $5 CDC Jan 26 batch 1, $2 PayNow")                    # names the later-expiring batch exactly
    left = {v.label: v.remaining for v in eng.repo.all(Voucher)}
    assert left == {"CDC Jan 26 batch 1": Dc("87.00"), "CDC Jan 26 batch 2": Dc("50.00")}
    eng.handle_text("Teh, food, $5 CDC, $2 PayNow")                                      # the scheme name: earliest expiry first
    left = {v.label: v.remaining for v in eng.repo.all(Voucher)}
    assert left["CDC Jan 26 batch 2"] == Dc("45.00") and left["CDC Jan 26 batch 1"] == Dc("87.00")


def test_not_enough_on_the_voucher_offers_the_rest_on_another_account(eng):
    add_v(eng, "2026 CDC", 4, date(2026, 12, 31))
    r = eng.handle_text("Chicken rice, food, $5 2026 CDC, $1.80 PAYLAH")
    assert "2026 CDC has only S$4.00 left" in texts(r) and saved(eng) == []
    out = texts(press(eng, r, "Cash"))
    e = saved(eng)[0]
    assert "2026 CDC S$4.00" in out and sorted((eng.repo.get(Account, p.account_id).name, p.amount) for p in e.payments) == [("2026 CDC", Dc("4.00")), ("Cash", Dc("1.00")), ("PayLah", Dc("1.80"))]
    assert e.amount == Dc("6.80") and eng.repo.all(Voucher)[0].remaining == 0


def test_an_expired_voucher_is_refused_with_its_date(eng):
    add_v(eng, "Old CDC", 20, date(2026, 10, 10))
    out = texts(eng.handle_text("Kopi, food, $5 Old CDC"))
    assert "Old CDC expired on 10 Oct 26" in out and saved(eng) == []


def test_unknown_payment_name_asks_and_a_typed_name_creates_the_account(eng):
    r = eng.handle_text("Kopi, food, $2 GrabPay")
    assert '"GrabPay" (S$2.00) isn\'t one of your accounts or vouchers' in texts(r) and saved(eng) == []
    out = texts(eng.handle_text("GrabPay"))
    assert "S$2.00, Food, Grabpay" in out and any(a.name == "Grabpay" for a in eng.repo.all(Account))
    r = eng.handle_text("Teh, food, $2 Nowhere")
    assert "S$2.00, Food, PayNow" in texts(press(eng, r, "PayNow"))


def test_extras_with_split_place_and_date_in_any_order(eng):
    out = texts(eng.handle_text("Dinner, food, $60 DBS Card, with Bob Alice, split, at Orchard, 17 Oct 26"))
    e = saved(eng)[0]
    assert e.spend_date == date(2026, 10, 17) and e.location == "Orchard" and e.my_share == Dc("20.00") and len(e.people) == 2
    assert "Bob owes S$20.00" in out and "Alice owes S$20.00" in out
    out = texts(eng.handle_text("Kopi, a new category, $3 cash, y"))
    assert "Added category A New Category" in out and saved(eng)[-1].spend_date == date(2026, 10, 17)


def test_errors_explain_the_form(eng):
    e = texts(eng.handle_text("Laptop, shopping, $1,200 DBS Card"))
    assert "thousands comma" in e and "Write 1200" in e
    assert "Expected: Description, Category, Payment" in texts(eng.handle_text("Kopi, food"))
    assert "couldn't find a payment" in texts(eng.handle_text("Kopi, food, lots"))
    assert "Extras after the payments" in texts(eng.handle_text("Kopi, food, $2 cash, whenever"))
    assert saved(eng) == []


def test_old_vouchers_without_an_account_get_one_automatically(eng):
    v = add_v(eng, "2026 CDC", 92, date(2026, 12, 31))
    for a in eng.repo.find(Account, name="2026 CDC"):
        eng.repo.delete(Account, a.id)                                                   # as if added by an older release
    assert "2026 CDC S$5.00" in texts(eng.handle_text("Kopi, food, $5 2026 CDC, $2 PayLah"))


def test_vouchers_list_shows_the_exact_name_to_type(eng):
    add_v(eng, "2026 CDC", 92, date(2026, 12, 31))
    assert "$5 2026 CDC, $1.80 PayLah" in texts(eng.handle_text("/vouchers"))


# --------------------------------------------------------------------------- linked top-up
def test_topup_link_command(eng):
    assert "No top-up links yet" in texts(eng.handle_text("/topup"))
    assert "PayLah now tops up from DBS Bank in steps of S$50.00" in texts(eng.handle_text("/topup PayLah, DBS Bank, 50"))
    assert "PayLah tops up from DBS Bank in steps of S$50.00" in texts(eng.handle_text("/topup"))
    assert "I don't know the account Nowhere" in texts(eng.handle_text("/topup PayLah, Nowhere"))
    assert "different account" in texts(eng.handle_text("/topup PayLah, PayLah"))
    assert "no longer tops up" in texts(eng.handle_text("/topup off PayLah"))
    assert "no top-up link" in texts(eng.handle_text("/topup off PayLah"))
    assert "by the exact shortfall" in texts(eng.handle_text("/topup PayLah, DBS Bank"))


def test_spending_from_an_empty_paylah_tops_it_up_from_the_linked_account(eng):
    eng.handle_text("/topup PayLah, DBS Bank, 50")
    out = texts(eng.handle_text("Kopi, food, $1.80 PAYLAH"))
    assert "🔄 Topped up PayLah S$50.00 from DBS Bank (it had S$0.00)" in out
    assert bal(eng, "PayLah") == Dc("48.20") and bal(eng, "DBS Bank") == Dc("-50.00")
    assert "would now be -S$50.00" in out                                                # the funding account is also empty: warned
    out2 = texts(eng.handle_text("Teh, food, $3 PAYLAH"))
    assert "Topped up" not in out2 and bal(eng, "PayLah") == Dc("45.20")                  # enough in PayLah: no top-up
    assert len(eng.repo.all(Transfer)) == 1
    assert all(e.status == "active" and e.amount in (Dc("1.80"), Dc("3.00")) for e in eng.repo.all(Expense))   # a top-up is never spending


def test_topup_rounds_up_to_the_step_or_uses_the_exact_shortfall(eng):
    eng.handle_text("/topup PayLah, DBS Bank, 50")
    eng.handle_text("Dinner, food, $120 PayLah")
    assert eng.repo.all(Transfer)[0].amount == Dc("150.00") and bal(eng, "PayLah") == Dc("30.00")   # 120 needed, rounded up to 3 x 50
    eng.handle_text("/topup PayLah, DBS Bank")                                            # exact-shortfall mode
    eng.handle_text("Lunch, food, $40 PayLah")
    assert sorted(t.amount for t in eng.repo.all(Transfer)) == [Dc("10.00"), Dc("150.00")] and bal(eng, "PayLah") == Dc("0.00")


def test_topup_counts_only_the_part_paid_from_the_account_and_deleting_removes_it(eng):
    add_v(eng, "2026 CDC", 92, date(2026, 12, 31))
    eng.handle_text("/topup PayLah, DBS Bank, 50")
    out = texts(eng.handle_text("Chicken rice, food, $5 2026 CDC, $1.80 PAYLAH"))
    assert "Topped up PayLah S$50.00" in out and "🎟 2026 CDC left: S$87.00" in out
    assert len(eng.repo.all(Transfer)) == 1 and bal(eng, "PayLah") == Dc("48.20")
    eng.handle_text("/undo")
    assert bal(eng, "PayLah") == Dc("0.00") and bal(eng, "DBS Bank") == Dc("0.00")        # the entry and its top-up are both gone
    assert eng.repo.all(Voucher)[0].remaining == Dc("92.00")


def test_accounts_without_a_link_and_entries_before_the_first_snapshot_never_top_up(eng):
    eng.handle_text("Kopi, food, $2 Cash")
    assert eng.repo.all(Transfer) == []
    eng.handle_text("/topup PayLah, DBS Bank, 50")
    eng.w.settings.first_snapshot_date = date(2026, 10, 18)
    eng.repo.update(eng.w.settings)
    eng.handle_text("Kopi, food, $2 PayLah, 10 Oct 26")                                   # dated before the first snapshot: balances ignore it
    assert eng.repo.all(Transfer) == []


@pytest.fixture
def fresh():
    from finbot.clock import FixedClock
    from finbot.storage.base import MemoryRepo
    return Engine(MemoryRepo(), FixedClock(datetime(2026, 10, 18, 9, 0)), seed=1)


def test_setup_accounts_can_link_a_topup_even_if_the_funding_account_comes_later(fresh):
    eng = fresh
    eng.handle_text("/setup accounts")
    out = texts(eng.handle_text("PayLah, ewallet, 85, DBS Bank, 50\nDBS Bank, bank, 900"))
    assert "PayLah (ewallet) with S$85.00, top-up link waits until DBS Bank is added" in out and "DBS Bank (bank) with S$900.00" in out
    paylah = next(a for a in eng.repo.all(Account) if a.name == "PayLah")
    dbs = next(a for a in eng.repo.all(Account) if a.name == "DBS Bank")
    assert paylah.topup_from == dbs.id and paylah.topup_amount == Dc("50.00")
    out = texts(eng.handle_text("Wallet, ewallet, 5, DBS Bank"))
    assert "tops up from DBS Bank" in out


def test_setup_warns_once_about_a_link_it_cannot_resolve(fresh):
    from finbot.domain.models import Pending
    eng = fresh
    eng.handle_text("/setup accounts")
    eng.handle_text("PayLah, ewallet, 85, Nowhere Bank, 50")
    pend = next(p for p in eng.repo.all(Pending) if p.kind == "setup")
    out = texts(eng.dispatch_pending(pend, "go", "done"))
    assert "I can't link PayLah (from Nowhere Bank)" in out
    pend = next(p for p in eng.repo.all(Pending) if p.kind == "setup")
    assert "Accounts saved" in texts(eng.dispatch_pending(pend, "go", "done"))
    assert next(a for a in eng.repo.all(Account) if a.name == "PayLah").topup_from == ""


# --------------------------------------------------------------------------- a typed entry beats a stale question
def test_typing_a_whole_new_entry_drops_the_open_question(eng):
    r = eng.handle_text("bubble tea 6.2 paylah")
    assert "Which category" in texts(r)
    out = texts(eng.handle_text("Kopi, food, $2 Cash"))
    assert "Dropped the open question" in out and "S$2.00, Food, Cash" in out
    assert not any("Kopi" in c.name or "kopi" in c.name for c in eng.repo.all(__import__("finbot.domain.models", fromlist=["Category"]).Category))
    r = eng.handle_text("bubble tea 6.2 paylah")
    out = texts(eng.handle_text("lunch 8 cash"))
    assert "Dropped the open question" in out and "S$8.00" in out
    r = eng.handle_text("bubble tea 6.2 paylah")
    assert "Drinks" in texts(eng.handle_text("Drinks"))                                    # a plain name is still an answer


def test_templates_show_the_payment_form(eng):
    out = texts(eng.handle_text("/templates expense"))
    assert "Description, Category, Payment, Payment..., with Names, at Place, split, date" in out and "$5 2026 CDC, $1.80 PAYLAH" in out
    assert "Top up from, Top-up amount" in texts(eng.handle_text("/templates account"))
    assert "Top up from" in texts(eng.handle_text("/templates topup"))
