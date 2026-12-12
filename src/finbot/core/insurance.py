"""Insurance policies, premiums and summaries (PRD 5.2). Full policy numbers are never stored."""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal

from ..domain.enums import ACTIVE
from ..domain.models import Bill, Insurance
from ..domain.money import ZERO
from .audit import audit
from .bills import STEP
from .ids import new_id
from .ledger import LedgerError

PER_YEAR = {"monthly": 12, "quarterly": 4, "half_yearly": 2, "yearly": 1}


CPF_SOURCES = {"medisave": "medisave", "ma": "medisave", "cpfma": "medisave", "cpfmedisave": "medisave",
               "cpfoa": "cpf_oa", "oa": "cpf_oa", "cpfordinary": "cpf_oa", "cpfsa": "cpf_sa", "sa": "cpf_sa", "cpfspecial": "cpf_sa"}
CPF_LABEL = {"medisave": "MediSave", "cpf_oa": "CPF OA", "cpf_sa": "CPF SA"}


def resolve_payer(repo, text: str | None) -> tuple[str, str]:
    """(tracked account id, cpf source). MediSave and CPF are recorded as a source only: CPF balances are not tracked."""
    if not text:
        return "", ""
    key = "".join(ch for ch in text.lower() if ch.isalnum())
    if key in CPF_SOURCES:
        return "", CPF_SOURCES[key]
    if key == "cpf":
        raise LedgerError("Say which CPF account: MediSave, CPF OA or CPF SA.")
    from .lookup import find_account
    a = find_account(repo, text)
    if not a:
        raise LedgerError(f"I don't know the account {text}. Use one of your accounts, or MediSave, CPF OA or CPF SA.")
    return a.id, ""


def add_policy(repo, now: datetime, *, policy_number: str = "", paid_by: str | None = None, cpf_part: Decimal | None = None, **kw) -> tuple[Insurance, bool]:
    """Returns (policy, number_was_truncated). Only the last 4 characters are kept.

    Premiums paid from CPF never touch a tracked account, so they are a reminder and part of the premium totals but never
    spending. A part-CPF premium (an Integrated Shield plan) records only the cash part as an expense.
    """
    if kw.get("frequency") not in PER_YEAR:
        raise LedgerError("Frequency must be monthly, quarterly, half_yearly or yearly.")
    premium: Decimal = kw["premium"]
    account_id, source = resolve_payer(repo, paid_by)
    part = cpf_part or ZERO
    if source:                                            # paid entirely from CPF
        part = premium
    elif part > 0:
        source = "medisave"
    if part > premium:
        raise LedgerError(f"The CPF part ({part}) can't be more than the premium ({premium}).")
    if not source and not account_id:
        account_id = kw.get("pay_account_id", "")
    kw["pay_account_id"] = account_id
    trunc = len(policy_number) > 4
    ins = Insurance(id=new_id("is"), policy_last4=policy_number[-4:], cpf_source=source, cpf_part=part, **kw)
    repo.add(ins)
    repo.add(Bill(id=new_id("bi"), name=f"{ins.insurer} {ins.product}", due_day=ins.next_due.day, amount=premium - part,
                  recurrence=_bill_rec(ins.frequency), anchor_month=ins.next_due.month, kind="insurance", ref_id=ins.id,
                  account_id=ins.pay_account_id, created=now.date(), memo_cpf=part, cpf_source=source))
    audit(repo, now, "create", "insurance", ins.id, f"{ins.insurer} {ins.product}")
    return ins, trunc


def _bill_rec(freq: str) -> str:
    return freq


def active(repo) -> list[Insurance]:
    return [i for i in repo.all(Insurance) if i.status == ACTIVE and (i.end is None or i.end >= date.min)]


def annual_premium(i: Insurance) -> Decimal:
    return i.premium * PER_YEAR[i.frequency]


def summary(repo, today: date) -> dict:
    pols = active(repo)
    by_type: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for p in pols:
        by_type[p.type] += annual_premium(p)
    total = sum(by_type.values(), ZERO)
    due = sorted([(p, p.next_due) for p in pols if 0 <= (p.next_due - today).days <= 90], key=lambda x: x[1])
    ending = [p for p in pols if p.end and 0 <= (p.end - today).days <= 180]
    cpf = sum((p.cpf_part * PER_YEAR[p.frequency] for p in pols), ZERO)
    return {"policies": pols, "annual": total, "cpf_annual": cpf, "cash_annual": total - cpf, "monthly": (total / 12).quantize(Decimal("0.01")),
            "by_type": dict(by_type), "due_90": due, "ending": ending}


def coverage_of(repo, text: str) -> list[Insurance]:
    t = text.lower()
    return [i for i in active(repo) if t in i.insurer.lower() or t in i.product.lower()]
