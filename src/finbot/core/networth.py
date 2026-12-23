"""Accounts, snapshots, reconciliation and net worth (PRD 5.1).

Balances are derived from flows (opening balance + every transaction after the first snapshot).
Reconciliation compares those with the balances you type in each month, per account, with zero
tolerance. Only what is left after you have tried to explain it is written off as an Adjustment.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Optional

from ..domain.enums import ACTIVE, AccountType, AssetGroup
from ..domain.models import (Account, Adjustment, Balance, Claim, Expense, Holding, Income, Receivable, Refund,
                             Settings, Settlement, Snapshot, Trade, Transfer)
from ..domain.money import ZERO
from .audit import audit
from .ids import new_id
from .indicators import networth_light, reconcile_icon
from .fxrates import Rates
from .ledger import LedgerError, NetIndex, active_expenses


def fixed_accounts(repo) -> list[Account]:
    return [a for a in repo.all(Account) if a.status == ACTIVE and a.asset_group == AssetGroup.FIXED
            and a.type != AccountType.VOUCHER]


def _after(settings: Settings, d: date) -> bool:
    """Entries dated on or before the first snapshot count in reports but not in balances."""
    return settings.first_snapshot_date is None or d > settings.first_snapshot_date


def computed_balances(repo, settings: Settings, as_of: Optional[date] = None) -> dict[str, Decimal]:
    """Expected balance of every account from opening balance plus flows. Liabilities are negative."""
    as_of = as_of or date.max
    bal = {a.id: a.opening_balance for a in repo.all(Account)}

    def add(acct: str, amt: Decimal, d: date):
        if acct in bal and _after(settings, d) and d <= as_of:
            bal[acct] += amt

    for e in active_expenses(repo):
        for p in e.payments:
            add(p.account_id, -p.amount, e.spend_date)
    for i in repo.all(Income):
        if i.status == ACTIVE:
            add(i.account_id, i.amount, i.date)
    for t in repo.all(Transfer):
        if t.status == ACTIVE:
            add(t.from_account, -t.amount, t.date)
            add(t.to_account, t.to_amount if t.to_amount else t.amount, t.date)
    for s in repo.all(Settlement):
        add(s.account_id, s.amount, s.date)
    for r in repo.all(Refund):
        if r.status == ACTIVE:
            add(r.account_id, r.amount, r.date)
    for c in repo.all(Claim):
        if c.paid_amount > 0 and c.account_id and c.paid_date:
            add(c.account_id, c.paid_amount, c.paid_date)
    for a in repo.all(Adjustment):
        add(a.account_id, a.amount, a.date)
    for tr in repo.all(Trade):                           # a buy moves cash into holdings (not an expense); a sell returns it
        if tr.account_id:
            amt = tr.account_amount or tr.amount                 # in the paying account's own currency
            add(tr.account_id, -amt if tr.kind == "buy" else amt, tr.date)
    return bal


def owed_total(repo) -> Decimal:
    """Money owed to you: open receivables plus unpaid claims. Counts as a fixed asset."""
    r = sum((x.outstanding for x in repo.all(Receivable)), ZERO)
    c = sum((x.outstanding for x in repo.all(Claim)), ZERO)
    return r + c


def variable_total(repo, rates: Optional[Rates] = None, strict: bool = False) -> Decimal:
    """Value of all holdings in SGD (each priced in its own currency, converted at the day's rate)."""
    rates = rates or Rates(repo, None)
    return sum((rates.sgd(h.value, h.currency, strict) for h in repo.all(Holding) if h.status == ACTIVE), ZERO)


@dataclass
class AccountGap:
    account: Account
    expected: Decimal             # in the account's own currency
    entered: Decimal
    rate: Decimal = Decimal(1)    # to SGD

    @property
    def gap(self) -> Decimal:
        return self.entered - self.expected

    @property
    def gap_sgd(self) -> Decimal:
        return (self.gap * self.rate).quantize(Decimal("0.01"))


@dataclass
class Reconciliation:
    rows: list[AccountGap]
    first: bool = False

    @property
    def gap(self) -> Decimal:
        """The total gap in SGD. Each account is compared in its own currency, so exchange-rate moves never create a gap."""
        return sum((r.gap_sgd for r in self.rows), ZERO)

    @property
    def movers(self) -> list[AccountGap]:
        return sorted([r for r in self.rows if r.gap != 0], key=lambda r: -abs(r.gap_sgd))

    @property
    def icon(self) -> str:
        return reconcile_icon(self.gap)


def reconcile(repo, settings: Settings, entered: dict[str, Decimal], on: date, rates: Optional[Rates] = None) -> Reconciliation:
    if settings.first_snapshot_date is None:
        return Reconciliation([], first=True)
    rates = rates or Rates(repo, None, on)
    exp = computed_balances(repo, settings, on)
    rows = [AccountGap(a, exp.get(a.id, ZERO), entered[a.id], rates.to_sgd(a.currency)) for a in fixed_accounts(repo) if a.id in entered]
    return Reconciliation(rows)


def take_snapshot(repo, settings: Settings, now: datetime, entered: dict[str, Decimal], *, write_off: bool = False,
                  on: Optional[date] = None, rates: Optional[Rates] = None) -> tuple[Snapshot, Reconciliation]:
    """Store a snapshot. The first one sets opening balances (clean slate, no history imported).

    Balances are entered in each account's own currency; the snapshot stores the exchange rates it used so the totals can be audited.
    """
    on = on or now.date()
    rates = rates or Rates(repo, None, on)
    accts = fixed_accounts(repo)
    for a in accts:
        if a.id not in entered:
            raise LedgerError(f"Missing a balance for {a.name}. Enter it or mark it unchanged.")
        rates.to_sgd(a.currency, strict=True)                     # refuse to guess a rate for a total that will be stored
    for h in repo.all(Holding):
        if h.status == ACTIVE:
            rates.to_sgd(h.currency, strict=True)
    recon = reconcile(repo, settings, entered, on, rates)
    written = ZERO
    if recon.first:
        for a in accts:
            a.opening_balance = entered[a.id]
            repo.update(a)
        settings.first_snapshot_date = on
        repo.update(settings)
    elif write_off and recon.gap != 0:
        for r in recon.rows:
            if r.gap != 0:
                repo.add(Adjustment(id=new_id("ad"), account_id=r.account.id, amount=r.gap, reason="unexplained", date=on))
                written += r.gap_sgd
        audit(repo, now, "write_off", "adjustments", "", f"gap {written}")
    owed, var = owed_total(repo), variable_total(repo, rates, strict=True)
    fixed = sum((rates.sgd(entered[a.id], a.currency) for a in accts), ZERO) + owed
    snap = Snapshot(id=new_id("sn"), date=on, balances=[Balance(k, v) for k, v in entered.items()],
                    owed=owed, variable=var, fixed=fixed, net_worth=fixed + var, gap=recon.gap, written_off=written, rates=rates.used())
    repo.add(snap)
    return snap, recon


def snapshots(repo) -> list[Snapshot]:
    return sorted(repo.all(Snapshot), key=lambda s: s.date)


def previous_snapshot(repo, before: date) -> Optional[Snapshot]:
    s = [x for x in snapshots(repo) if x.date < before]
    return s[-1] if s else None


def liquid_assets(snap: Snapshot, repo) -> Decimal:
    """Bank, cash and e-wallet balances in SGD (foreign-currency accounts converted at the snapshot's rates)."""
    liquid_types = {AccountType.BANK, AccountType.CASH, AccountType.EWALLET}
    accts = {a.id: a for a in repo.all(Account)}
    return sum((b.amount * Decimal(snap.rates.get(accts[b.account_id].currency, "1")) for b in snap.balances
                if b.account_id in accts and accts[b.account_id].type in liquid_types), ZERO).quantize(Decimal("0.01"))


def runway_months(repo, snap: Snapshot, avg_monthly_net_spend: Decimal) -> Optional[Decimal]:
    if avg_monthly_net_spend <= 0:
        return None
    return (liquid_assets(snap, repo) / avg_monthly_net_spend).quantize(Decimal("0.1"))


@dataclass
class Bridge:
    opening: Decimal
    income: Decimal
    net_spend: Decimal
    owed_created: Decimal
    market: Decimal
    adjustments: Decimal
    closing: Decimal
    fx: Decimal = ZERO            # exchange-rate moves on foreign-currency cash and holdings (only when you hold foreign currency)

    @property
    def unexplained(self) -> Decimal:
        return self.closing - (self.opening + self.income - self.net_spend + self.owed_created + self.market + self.adjustments + self.fx)


def bridge(repo, settings: Settings, prev: Snapshot, cur: Snapshot) -> Bridge:
    """Waterfall from one snapshot to the next on a cash basis, so it always adds up exactly."""
    lo, hi = prev.date, cur.date
    inc = sum((i.amount for i in repo.all(Income) if i.status == ACTIVE and lo < i.date <= hi), ZERO)
    paid = sum((p.amount for e in active_expenses(repo) if lo < e.spend_date <= hi for p in e.payments
                if _is_real(repo, p.account_id)), ZERO)
    repaid = sum((s.amount for s in repo.all(Settlement) if lo < s.date <= hi), ZERO)
    refunds = sum((r.amount for r in repo.all(Refund) if r.status == ACTIVE and lo < r.date <= hi), ZERO)
    claims_in = sum((c.paid_amount for c in repo.all(Claim) if c.paid_date and lo < c.paid_date <= hi), ZERO)
    net_spend = paid - repaid - refunds - claims_in
    new_owed = cur.owed - prev.owed + repaid + claims_in
    contrib = _contributions(repo, lo, hi, cur.rates)
    market = (cur.variable - prev.variable) - contrib
    adj = sum((a.amount * Decimal((cur.rates or {}).get(repo.get(Account, a.account_id).currency, "1")) for a in repo.all(Adjustment) if lo < a.date <= hi and repo.get(Account, a.account_id)), ZERO)
    resid = cur.net_worth - (prev.net_worth + inc - net_spend + new_owed + market + adj)
    fx = resid if (prev.rates or cur.rates) else ZERO
    return Bridge(prev.net_worth, inc, net_spend, new_owed, market, adj, cur.net_worth, fx)


def _is_real(repo, account_id: str) -> bool:
    a = repo.get(Account, account_id)
    return bool(a and a.type != AccountType.VOUCHER)


def _contributions(repo, lo: date, hi: date, rates: Optional[dict] = None) -> Decimal:
    """Money moved into investments in (lo, hi], in SGD: buys minus sells. Holdings are variable assets; the cash that paid for
    them is fixed, so a buy changes neither net worth nor the reconciliation gap."""
    rates = rates or {}
    total = ZERO
    for t in repo.all(Trade):
        if lo < t.date <= hi:
            acct = repo.get(Account, t.account_id) if t.account_id else None
            cur = acct.currency if acct else t.currency
            amt = (t.account_amount or t.amount) if acct else t.amount
            total += (amt if t.kind == "buy" else -amt) * Decimal(rates.get(cur, "1"))
    return total.quantize(Decimal("0.01"))
