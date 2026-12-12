"""The comma entry form:  Description, Category, Payment, Payment, ... [, with Names] [, at Place] [, split] [, date]

    Chicken rice, food, $5 2026 CDC, $1.80 PAYLAH

A payment is `amount name`: the name is an account or a voucher. The total is the sum of the payments.
Pure parsing; names are resolved against your data by the expense flow.
"""
from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from typing import Optional

from .dates import relative
from .fields import ParseError, parse_date

PAY = re.compile(r"^(?:S?\$)?\s*(\d+(?:\.\d+)?)\s+(\S.*)$", re.I)
NUM = re.compile(r"^(?:S?\$)?\d[\d,]*(?:\.\d+)?$", re.I)
EXPECTED = "Description, Category, Payment, Payment..., with Names, at Place, split, date"
EXAMPLE = "Chicken rice, food, $5 2026 CDC, $1.80 PAYLAH"


def _split(text: str) -> list[str]:
    return [p.strip() for p in text.split(",")]


def is_entry_line(text: str) -> bool:
    """True for the payment-list form: field 2 is a category (not a number) and field 3 is `amount name`."""
    parts = _split(text)
    if len(parts) >= 4 and bool(parts[0]) and not NUM.match(parts[1]) and re.fullmatch(r"(?:S?\$)?\d{1,3}", parts[2]) and re.match(r"^\d{3}\b", parts[3]):
        return True                                           # "$1,200 DBS Card": parse_entry_line explains the thousands comma
    return len(parts) >= 3 and bool(parts[0]) and not NUM.match(parts[1]) and bool(PAY.match(parts[2]))


def parse_entry_line(text: str, today: Optional[date] = None) -> dict:
    parts = _split(text)

    def err(reason):
        return ParseError(reason, EXPECTED, EXAMPLE)
    if len(parts) < 3:
        raise err("I need a description, a category and at least one payment.")
    desc, cat = parts[0], parts[1]
    if not desc:
        raise err("The description is missing.")
    if not cat:
        raise err("The category is missing.")
    if len(parts) >= 4 and re.fullmatch(r"(?:S?\$)?\d{1,3}", parts[2]) and re.match(r"^\d{3}\b", parts[3]):
        raise err(f'"{parts[2]},{parts[3]}" looks like an amount with a thousands comma. Write 1200, not 1,200.')
    payments: list[tuple[Decimal, str]] = []
    i = 2
    while i < len(parts) and PAY.match(parts[i]):
        m = PAY.match(parts[i])
        amt = Decimal(m.group(1)).quantize(Decimal("0.01"))
        if amt <= 0:
            raise err("A payment must be more than 0.")
        payments.append((amt, m.group(2).strip()))
        i += 1
    if not payments:
        raise err(f'"{parts[2]}" is not a payment. Write the amount then the account or voucher, like $5 PayLah.')
    out = {"description": desc, "category": cat, "payments": payments, "with_": "", "place": "", "mode": "", "date": None, "tags": [], "claimant": ""}
    for p in parts[i:]:
        low = p.lower()
        if not p:
            continue
        if low.startswith("with "):
            out["with_"] = p[5:].strip()
        elif low.startswith("at "):
            out["place"] = p[3:].strip()
        elif low in ("split", "treat"):
            out["mode"] = low
        elif low.startswith("#"):
            bits = p[1:].split(None, 1)
            out["tags"].append(bits[0].title())
            if bits[0].lower() == "claim" and len(bits) > 1:
                out["claimant"] = bits[1].title()
        elif re.fullmatch(r"\d{3}", p):
            raise err(f'"{p}" looks like the end of an amount with a thousands comma. Write 1200, not 1,200.')
        else:
            try:
                out["date"] = relative(low, today or date.today()) or parse_date(p, today=today, label="date")
            except ParseError as e:
                raise err(e.reason + " Extras after the payments: with Names, at Place, split, treat, #claim Name, or a date (dd mmm yy).")
    out["total"] = sum((a for a, _ in payments), Decimal("0.00"))
    return out
