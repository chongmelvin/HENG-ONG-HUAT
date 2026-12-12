"""Vouchers and credits (CDC, Culture Pass, ...). Rules are yours; the bot assumes none (PRD 5.4)."""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from ..domain.enums import AccountType
from ..domain.models import Account, Voucher, VoucherUsage
from ..domain.money import ZERO
from .audit import audit
from .ids import new_id
from .indicators import expiry_light
from .ledger import LedgerError


def active(repo, scheme: str | None = None, on: date | None = None) -> list[Voucher]:
    out = [v for v in repo.all(Voucher) if v.status == "active" and v.remaining > 0]
    if scheme:
        out = [v for v in out if v.scheme.lower() == scheme.lower()]
    if on:
        out = [v for v in out if v.expires >= on]
    return sorted(out, key=lambda v: v.expires)


KNOWN_SCHEMES = ["Culture Pass", "CDC", "NTUC", "Climate", "SG60", "SkillsFuture"]


def infer_scheme(repo, name: str) -> str:
    """The scheme is the longest known scheme the name starts with ("CDC Jan 26 batch 1" -> CDC); otherwise the name itself."""
    known = {a.name for a in repo.all(Account) if a.type == AccountType.VOUCHER} | {v.scheme for v in repo.all(Voucher)} | set(KNOWN_SCHEMES)
    low = name.strip().lower()
    hits = [k for k in known if low == k.lower() or low.startswith(k.lower() + " ")]
    return max(hits, key=len) if hits else name.strip()


def ensure_voucher_account(repo, scheme: str) -> Account:
    """Paying with `voucher cdc 8` needs an account of that name, so create it the first time a scheme appears."""
    for a in repo.all(Account):
        if a.type == AccountType.VOUCHER and a.name.lower() == scheme.lower():
            return a
    return repo.add(Account(id=new_id("ac"), name=scheme, type=AccountType.VOUCHER, aliases=[scheme.lower()]))


def ensure_accounts(repo) -> None:
    """Vouchers added by an older release have no account; create them so a voucher name always resolves."""
    for scheme in {v.scheme for v in repo.all(Voucher)}:
        ensure_voucher_account(repo, scheme)


def add_voucher(repo, now: datetime, name: str, amount: Decimal, expires: date, *, links=None, **kw) -> Voucher:
    """`name` is what you call this batch ("CDC Jan 26 batch 1"). Plain scheme names ("CDC") still work."""
    if amount <= 0:
        raise LedgerError("The amount must be more than 0.")
    name = name.strip()
    scheme = infer_scheme(repo, name)
    label = "" if name.lower() == scheme.lower() else name
    if label and any((v.label or "").lower() == label.lower() and v.status == "active" for v in repo.all(Voucher)):
        raise LedgerError(f"A voucher called {label} already exists. Give each batch its own name.")
    ensure_voucher_account(repo, scheme)
    v = Voucher(id=new_id("vo"), scheme=scheme, label=label, original=amount, remaining=amount, expires=expires,
                last_verified=now.date(), links=list(links or []), **kw)
    repo.add(v)
    audit(repo, now, "create", "vouchers", v.id, f"{name} {amount}")
    return v


def display_name(v: Voucher) -> str:
    return v.label or v.scheme


def plan_consumption(repo, scheme: str, amount: Decimal, on: date) -> list[tuple[Voucher, Decimal]]:
    """Earliest-expiring eligible batch first. Raises InsufficientVoucher with what is left."""
    batches = active(repo, scheme, on)
    if not batches:
        gone = sorted((v for v in repo.all(Voucher) if v.scheme.lower() == scheme.lower() and v.remaining > 0 and v.expires < on), key=lambda v: v.expires)
        if gone:
            raise LedgerError(f"{scheme} expired on {gone[-1].expires:%d %b %y}, so it can't be used for {amount}. Pay with another account.")
    left, plan = amount, []
    for b in batches:
        take = min(b.remaining, left)
        if take > 0:
            plan.append((b, take))
            left -= take
        if left <= 0:
            break
    if left > 0:
        raise InsufficientVoucher(scheme, remaining=amount - left)
    return plan


class InsufficientVoucher(LedgerError):
    def __init__(self, scheme: str, remaining: Decimal) -> None:
        super().__init__(f"{scheme} has only {remaining} left.")
        self.scheme, self.left = scheme, remaining


def apply_consumption(repo, batch: Voucher, amount: Decimal, expense_id: str, on: date) -> None:
    b = repo.get(Voucher, batch.id)
    b.remaining -= amount
    if b.remaining <= 0:
        b.status = "used"
    repo.update(b)
    repo.add(VoucherUsage(id=new_id("vu"), voucher_id=b.id, expense_id=expense_id, amount=amount, date=on))


def restore(repo, usage: VoucherUsage) -> None:
    b = repo.get(Voucher, usage.voucher_id)
    if b:
        b.remaining += usage.amount
        if b.status == "used":
            b.status = "active"
        repo.update(b)
    repo.delete(VoucherUsage, usage.id)


def expire_overdue(repo, now: datetime) -> list[Voucher]:
    """Vouchers past expiry with a balance. The bot asks before marking them expired (PRD 5.4)."""
    return [v for v in repo.all(Voucher) if v.status == "active" and v.remaining > 0 and v.expires < now.date()]


def mark_expired(repo, now: datetime, voucher_id: str) -> Decimal:
    v = repo.get(Voucher, voucher_id)
    lost = v.remaining
    v.status = "expired"
    repo.update(v)
    audit(repo, now, "expire", "vouchers", v.id, f"lost {lost}")
    return lost


def extend(repo, now: datetime, voucher_id: str, new_expiry: date) -> Voucher:
    v = repo.get(Voucher, voucher_id)
    v.expires = new_expiry
    if v.status == "expired":
        v.status = "active"
    repo.update(v)
    audit(repo, now, "extend", "vouchers", v.id, str(new_expiry))
    return v


def adjust_balance(repo, now: datetime, voucher_id: str, new_remaining: Decimal, reason: str) -> Voucher:
    v = repo.get(Voucher, voucher_id)
    old = v.remaining
    v.remaining = new_remaining
    repo.update(v)
    audit(repo, now, "adjust", "vouchers", v.id, f"{old} -> {new_remaining}: {reason}")
    return v


def summary(repo, today: date) -> list[dict]:
    rows = []
    for v in active(repo):
        days = (v.expires - today).days
        rows.append({"voucher": v, "days_left": days, "light": expiry_light(days)})
    return rows


def expiry_alerts(repo, today: date, thresholds=(60, 30, 7)) -> list[tuple[Voucher, int]]:
    """Vouchers that hit an alert threshold exactly today."""
    return [(v, (v.expires - today).days) for v in active(repo) if (v.expires - today).days in thresholds]
