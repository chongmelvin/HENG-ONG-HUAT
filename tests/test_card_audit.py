"""Miles audit and card comparison run on what the CARD CHARGED, never on net spend or your share."""
from datetime import date
from decimal import Decimal as Dc

import pytest

from finbot.bot.engine import Engine
from finbot.core import splits
from finbot.core.ids import new_id
from finbot.core.ledger import ExpenseInput, NetIndex, create_expense
from finbot.domain.enums import AccountType, Bucket, RewardType
from finbot.domain.models import Account, Card, CardRule, MerchantMap, Payment
from finbot.v2 import bestcard, cardanalysis, llm, rewards


def spend(w, amount, cat="Food", acct="DBS Card", on=None, desc="", **kw):
    amount = Dc(str(amount))
    pays = kw.pop("payments", None) or [Payment(w.accts[acct].id if acct in w.accts else acct, amount)]
    return create_expense(w.repo, w.settings, ExpenseInput(amount=amount, category_id=w.cats[cat].id, bucket=Bucket.MONTHLY, payments=pays,
                          spend_date=on or date(2026, 10, 18), description=desc, **kw), w.clock.now())


def two_cards(w):
    dbs = Card(id="cd_dbs", account_id=w.accts["DBS Card"].id, bank="DBS", name="Altitude", last4="4444", statement_day=15, due_day=22,
               annual_fee=Dc("192"), reward_type=RewardType.MILES, value_per_unit=Dc("0.015"))
    uob_acct = w.repo.add(Account(id="ac_uob", name="UOB One", type=AccountType.CREDIT_CARD, aliases=["uob"]))
    uob = Card(id="cd_uob", account_id=uob_acct.id, bank="UOB", name="One", last4="1111", statement_day=8, due_day=3, annual_fee=Dc("96"), reward_type=RewardType.CASHBACK)
    w.repo.add(dbs); w.repo.add(uob)
    v = date(2026, 9, 1)
    w.repo.add(CardRule(id="r1", card_id=dbs.id, category="online", rate=Dc("4"), cap=Dc("1000"), fallback_rate=Dc("1.2"), last_verified=v))
    w.repo.add(CardRule(id="r2", card_id=dbs.id, category="general", rate=Dc("1.2"), fallback_rate=Dc("1.2"), last_verified=v))
    w.repo.add(CardRule(id="r3", card_id=uob.id, category="general", rate=Dc("0.03"), fallback_rate=Dc("0.002"), min_spend=Dc("600"), last_verified=v))
    w.repo.add(MerchantMap(id="m1", keyword="grab", card_category="online"))
    return dbs, uob


def test_split_dinner_is_charged_in_full_before_and_after_repayment(world):
    w = world
    dbs, _ = two_cards(w)
    r = spend(w, 80, desc="dinner", people=[w.people["Alice"].id, w.people["Bob"].id], split_mode="equal")
    t = llm.Tools(w.repo, w.settings, date(2026, 10, 31))

    def numbers():
        q = t.sum_expenses(category="Food", account="DBS Card")
        return Dc(q["paid_on_account"]), Dc(q["total_net_spend"]), Dc(q["your_share"])
    assert numbers() == (Dc("80.00"), Dc("80.00"), Dc("26.68"))
    assert cardanalysis.charged(w.repo, dbs, date(2026, 10, 1), date(2026, 10, 31))[0] == Dc("80.00")
    assert rewards.estimate_month(w.repo, dbs, 2026, 10) == Dc("96.00")            # 1.2 miles x S$80 charged
    for who in ("Alice", "Bob"):
        splits.settle(w.repo, w.clock.now(), w.people[who].id, Dc("26.66"), w.accts["PayNow"].id, date(2026, 10, 18))
    assert numbers() == (Dc("80.00"), Dc("26.68"), Dc("26.68"))                    # net spend shrinks; what the card charged does not
    assert cardanalysis.charged(w.repo, dbs, date(2026, 10, 1), date(2026, 10, 31))[0] == Dc("80.00")
    assert rewards.estimate_month(w.repo, dbs, 2026, 10) == Dc("96.00")
    assert Dc(t.sum_expenses(category="Food", account="credit card")["paid_on_account"]) == Dc("80.00")


def test_split_payment_only_counts_the_card_part(world):
    w = world
    dbs, _ = two_cards(w)
    from finbot.core import vouchers
    vouchers.add_voucher(w.repo, w.clock.now(), "CDC", Dc("100"), date(2026, 12, 31))
    spend(w, 12, desc="lunch", payments=[Payment(w.accts["CDC"].id, Dc("8")), Payment(w.accts["DBS Card"].id, Dc("4"))])
    assert cardanalysis.charged(w.repo, dbs, date(2026, 10, 1), date(2026, 10, 31))[0] == Dc("4.00")


def test_cap_and_minimum_spend_are_applied_per_month_not_per_purchase(world):
    w = world
    dbs, uob = two_cards(w)
    assert bestcard.month_earn(w.repo, dbs, [("online", Dc("1500"))])[0] == Dc("4600.00")        # 1000 x 4 + 500 x 1.2
    assert bestcard.month_earn(w.repo, dbs, [("online", Dc("400")), ("dining", Dc("100"))])[0] == Dc("1720.00")   # 400x4 + 100 on the general 1.2
    assert bestcard.month_earn(w.repo, uob, [("general", Dc("500"))])[0] == Dc("1.00")           # minimum not met: fallback 0.2%
    assert bestcard.month_earn(w.repo, uob, [("general", Dc("700"))])[0] == Dc("21.00")          # minimum met: 3%
    # a small purchase early in the month still earns the bonus once the month's total unlocks it
    assert bestcard.month_earn(w.repo, uob, [("general", Dc("10")), ("general", Dc("600"))])[0] == Dc("18.30")


def test_compare_finds_a_better_card_for_general_spend(world):
    w = world
    dbs, uob = two_cards(w)
    for d in (1, 2, 3, 4):
        spend(w, 500, acct="DBS Card", desc="shopping mall", on=date(2026, 10, d))              # 2,000 of ordinary spend on the miles card
    spend(w, 30, acct="Cash", desc="kopi", on=date(2026, 10, 5))
    cmp = cardanalysis.compare(w.repo, date(2026, 10, 1), date(2026, 10, 31))
    assert cmp.pool == Dc("2000.00") and cmp.non_card == Dc("30.00")
    by = {r.card.name: r for r in cmp.cards}
    assert by["Altitude"].value == Dc("36.00") and by["Altitude"].charged == Dc("2000.00")       # 2,400 miles x 1.5c
    assert by["One"].charged == 0 and by["One"].value == 0
    assert by["One"].sim_value == Dc("60.00")                                                     # 3% cashback if everything went on it
    assert cmp.best.card.name == "One" and cmp.uplift == Dc("24.00")
    assert cmp.best_by_category["dining"][0] == "UOB One"            # Food maps to dining; neither card has a dining rule, so each falls back to its general rule


def test_compare_warns_about_missing_rules_and_unset_values(world):
    w = world
    dbs, uob = two_cards(w)
    for r in w.repo.find(CardRule, card_id=uob.id):
        w.repo.delete(CardRule, r.id)
    dbs.value_per_unit = Dc("0")
    w.repo.update(dbs)
    spend(w, 100, desc="mall")
    cmp = cardanalysis.compare(w.repo, date(2026, 10, 1), date(2026, 10, 31))
    text = " ".join(cmp.caveats)
    assert "UOB One has no earn rules" in text and "no value per mile" in text


def test_engine_commands_and_llm_tools(world):
    w = world
    two_cards(w)
    for d in (1, 2):
        spend(w, 500, desc="mall", on=date(2026, 10, d))
    e = Engine(w.repo, w.clock, seed=1)
    spend_out = e.handle_text("/cards spend dbs 2026-10")[0].text
    assert "charged S$1,000.00" in spend_out and "not your share" in spend_out and "Estimated earn 1,200 miles" in spend_out
    cmp_out = e.handle_text("/cards compare 2026")[0].text
    assert "Best single card for this spending: UOB One" in cmp_out and "S$1,000.00 in total" in cmp_out
    t = llm.Tools(w.repo, w.settings, date(2026, 10, 31))
    assert '"charged": "1000.00"' in t.call("card_spend", {"card": "dbs", "start": "2026-10-01", "end": "2026-10-31"})
    assert "uplift_if_best_single_card_sgd" in t.call("compare_cards", {})
    assert "paid_on_account" in llm.SYSTEM
