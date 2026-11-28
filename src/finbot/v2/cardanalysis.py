"""Card audit and comparison (PRD 6.3, 6.4): what each card CHARGED, what it earned, and what the
same spending would have earned on the other cards.

Everything here is on the PAID basis (what the bank charged), never on net spend or your share.
A split dinner of S$80 on one card is S$80 charged; friends repaying changes your spending, not the
card's earn. That is the figure to compare with a statement when you audit miles.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Optional

from ..core.ledger import active_expenses
from ..domain.enums import ACTIVE, AccountType
from ..domain.models import Account, Card, CardRule, Category
from ..domain.money import ZERO
from .bestcard import _expense_class, card_items, month_earn, unit_value


@dataclass
class CardResult:
    card: Card
    charged: Decimal
    by_category: dict[str, Decimal]
    earned: Decimal                     # units on what it actually charged
    value: Decimal                      # in S$
    sim_units: Decimal                  # if ALL card spend had gone on this card
    sim_value: Decimal
    months: dict[str, Decimal] = field(default_factory=dict)


@dataclass
class Comparison:
    start: date
    end: date
    cards: list[CardResult]
    pool: Decimal                       # total charged across all cards
    actual_value: Decimal               # what you actually earned across cards (S$)
    best: Optional[CardResult]
    uplift: Decimal                     # best single card minus actual
    non_card: Decimal                   # spend on cash, e-wallets and PayNow that no card could have earned on
    best_by_category: dict[str, tuple[str, Decimal]]   # category -> (card name, nominal S$ per S$100)
    caveats: list[str]


def _cat_name(repo) -> dict[str, str]:
    return {c.id: c.name for c in repo.all(Category)}


def charged(repo, card: Card, start: date, end: date) -> tuple[Decimal, dict[str, Decimal], dict[str, Decimal]]:
    """(total charged, by category name, by month) for one card, on the paid basis."""
    cats = _cat_name(repo)
    by_cat, by_month, total = defaultdict(lambda: ZERO), defaultdict(lambda: ZERO), ZERO
    for ex in active_expenses(repo):
        if start <= ex.spend_date <= end:
            amt = sum((p.amount for p in ex.payments if p.account_id == card.account_id), ZERO)
            if amt:
                by_cat[cats.get(ex.category_id, "?")] += amt
                by_month[f"{ex.spend_date:%Y-%m}"] += amt
                total += amt
    return total, dict(by_cat), dict(by_month)


def compare(repo, start: date, end: date) -> Comparison:
    cards = repo.find(Card, status=ACTIVE)
    pool_items = card_items(repo, start, end)                      # all credit-card spend, by month
    pool = sum((a for items in pool_items.values() for _, a in items), ZERO)
    results = []
    caveats = []
    for c in cards:
        total, by_cat, by_month = charged(repo, c, start, end)
        own = card_items(repo, start, end, only_card=c)
        earned = sum((month_earn(repo, c, items)[0] for items in own.values()), ZERO)
        sim = sum((month_earn(repo, c, items)[0] for items in pool_items.values()), ZERO)
        results.append(CardResult(c, total, by_cat, earned, unit_value(c, earned), sim, unit_value(c, sim), by_month))
        rules = repo.find(CardRule, card_id=c.id)
        if not rules:
            caveats.append(f"{c.bank} {c.name} has no earn rules saved, so it earns nothing in this comparison. Add them with /rewards rule.")
        elif any(r.last_verified is None or (end - r.last_verified).days > 183 for r in rules):
            caveats.append(f"{c.bank} {c.name}'s rules were last verified over 6 months ago. Banks change them often.")
        if c.reward_type.value != "cashback" and c.value_per_unit == 0:
            caveats.append(f"{c.bank} {c.name} has no value per mile or point set, so its S$ value shows as 0.")
    results.sort(key=lambda r: -r.sim_value)
    actual = sum((r.value for r in results), ZERO)
    best = results[0] if results else None
    # spend that no card earned on (cash, PayNow, e-wallets), shown so you can judge moving it to a card
    from ..domain.models import Account as A
    card_accts = {a.id for a in repo.all(A) if a.type == AccountType.CREDIT_CARD}
    voucher_accts = {a.id for a in repo.all(A) if a.type == AccountType.VOUCHER}
    non_card = sum((p.amount for ex in active_expenses(repo) if start <= ex.spend_date <= end for p in ex.payments
                    if p.account_id not in card_accts and p.account_id not in voucher_accts), ZERO)
    best_cat: dict[str, tuple[str, Decimal]] = {}
    classes = {cls for items in pool_items.values() for cls, _ in items}
    for cls in classes:
        scored = []
        for c in cards:
            rules = {r.category: r for r in repo.find(CardRule, card_id=c.id)}
            rule = rules.get(cls) or rules.get("general")
            if rule:
                scored.append((unit_value(c, rule.rate * 100), f"{c.bank} {c.name}"))
        if scored:
            v, n = max(scored)
            best_cat[cls] = (n, v)
    return Comparison(start, end, results, pool, actual, best, (best.sim_value - actual) if best else ZERO, non_card, best_cat, caveats)
