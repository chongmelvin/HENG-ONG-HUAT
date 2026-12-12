"""Comma-separated input (the one input format for setup, templates and commands) and `dd mmm yy` dates.

    DBS Bank, bank, 18200.50          <- fields separated by commas; spaces and case do not matter
    Prudential, Life, Life, 900, half-yearly, 12 Nov 26, DBS Bank, , 250k sum assured
                                      ^ an empty slot skips an optional middle field

Trailing optional fields can be dropped. A field marked `rest` takes everything after its comma, so
notes and links may contain commas. Every error says what was expected and shows an example.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any, Optional

MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}


class ParseError(ValueError):
    """A correctable input problem. str(e) is safe to show: reason, expected shape and an example."""

    def __init__(self, reason: str, expected: str = "", example: str = "") -> None:
        self.reason, self.expected, self.example = reason, expected, example
        parts = [reason]
        if expected:
            parts.append(f"Expected: {expected}")
        if example:
            parts.append(f"Example: {example}")
        super().__init__("\n".join(parts))


# ----------------------------------------------------------------------------- dates
def fdate(d: date) -> str:
    """The display format everywhere a date is shown in full: 31 Dec 26."""
    return d.strftime("%d %b %y")


def fdate_dow(d: date) -> str:
    return d.strftime("%a %d %b %y")


def month_label(year: int, month: int) -> str:
    return date(year, month, 1).strftime("%b %y")


_DATE = re.compile(r"^\s*(\d{1,2})[\s\-/.]*([A-Za-z]{3,9})\.?[\s\-/.,]*(\d{2}|\d{4})\s*$")
EXAMPLE_DATE = "31 Dec 26"


def parse_date(text: str, *, today: Optional[date] = None, label: str = "date") -> date:
    """`dd mmm yy` (or `dd mmm yyyy`). ISO dates and dates without a year are refused with the example."""
    m = _DATE.match(text or "")
    if m:
        mon = MONTHS.get(m.group(2)[:3].lower())
        yr = int(m.group(3))
        yr = 2000 + yr if yr < 100 else yr
        if mon:
            try:
                return date(yr, mon, int(m.group(1)))
            except ValueError:
                raise ParseError(f"{text.strip()} is not a real date.", "dd mmm yy", EXAMPLE_DATE)
    raise ParseError(f"I couldn't read \"{(text or '').strip()}\" as a {label}.", "dd mmm yy", EXAMPLE_DATE)


def parse_month_year(text: str) -> tuple[int, int]:
    """`Oct 26` or `Oct 2026` (also the older `2026-10`)."""
    t = (text or "").strip()
    m = re.match(r"^([A-Za-z]{3,9})\.?[\s\-/]*(\d{2}|\d{4})$", t)
    if m and m.group(1)[:3].lower() in MONTHS:
        y = int(m.group(2))
        return (2000 + y if y < 100 else y), MONTHS[m.group(1)[:3].lower()]
    m = re.match(r"^(\d{4})-(\d{2})$", t)
    if m and 1 <= int(m.group(2)) <= 12:
        return int(m.group(1)), int(m.group(2))
    raise ParseError(f"I couldn't read \"{t}\" as a month.", "mmm yy", "Oct 26")


# ----------------------------------------------------------------------------- fields
@dataclass
class Field:
    key: str
    name: str
    kind: str = "text"            # text amount amount0 qty day int date month choice links digits4
    required: bool = True
    choices: dict[str, str] = field(default_factory=dict)      # accepted word -> canonical value
    rest: bool = False            # takes the remainder of the line (commas included)


def split_fields(text: str, spec: list[Field]) -> list[str]:
    """Split on commas; if the last field is `rest`, it keeps any further commas."""
    parts = [p.strip() for p in text.split(",")]
    if spec and spec[-1].rest and len(parts) > len(spec):
        parts = parts[: len(spec) - 1] + [", ".join(p for p in parts[len(spec) - 1:] if p != "").strip()]
    while parts and parts[-1] == "":
        parts.pop()
    return parts


def _num(s: str) -> Decimal:
    s = s.replace(",", "").replace("S$", "").replace("$", "").replace("%", "").strip()
    try:
        return Decimal(s)
    except InvalidOperation:
        raise ValueError


def parse_fields(text: str, spec: list[Field], *, expected: str, example: str, today: Optional[date] = None) -> dict[str, Any]:
    parts = split_fields(text, spec)
    if len(parts) > len(spec):
        raise ParseError(f"That has {len(parts)} fields; I expected at most {len(spec)}.", expected, example)
    out: dict[str, Any] = {}
    for i, f in enumerate(spec):
        raw = parts[i] if i < len(parts) else ""
        if raw == "":
            if f.required:
                raise ParseError(f"{f.name} is missing.", expected, example)
            out[f.key] = None
            continue
        try:
            out[f.key] = _convert(raw, f, today)
        except ParseError as e:
            raise ParseError(e.reason, expected, example)
    return out


def _convert(raw: str, f: Field, today: Optional[date]) -> Any:
    k = f.kind
    if k == "text":
        return raw
    if k in ("amount", "amount0", "qty"):
        try:
            v = _num(raw)
        except ValueError:
            raise ParseError(f"{f.name} must be a number, for example 18200.50.")
        if v < 0 or (k in ("amount", "qty") and v == 0):
            raise ParseError(f"{f.name} must be a positive number." if k != "amount0" else f"{f.name} can't be negative.")
        return v if k == "qty" else v.quantize(Decimal("0.01"))
    if k == "day":
        t = re.sub(r"(st|nd|rd|th)$", "", raw.strip().lower())
        if not t.isdigit() or not 1 <= int(t) <= 31:
            raise ParseError(f"{f.name} must be a day from 1 to 31 (31 means the last day of shorter months).")
        return int(t)
    if k == "int":
        if not raw.strip().isdigit():
            raise ParseError(f"{f.name} must be a whole number.")
        return int(raw)
    if k == "date":
        return parse_date(raw, today=today, label=f.name.lower())
    if k == "month":
        t = raw.strip().lower()
        if t.isdigit() and 1 <= int(t) <= 12:
            return int(t)
        if t[:3] in MONTHS:
            return MONTHS[t[:3]]
        raise ParseError(f"{f.name} must be a month such as Mar.")
    if k == "digits4":
        if not re.fullmatch(r"\d{4}", raw.strip()):
            raise ParseError(f"{f.name} must be exactly 4 digits, for example 4444. Never send the full number.")
        return raw.strip()
    if k == "choice":
        v = f.choices.get(re.sub(r"[\s_\-]+", "", raw.strip().lower()))
        if v is None:
            opts = sorted({c for c in f.choices.values()})
            raise ParseError(f"{f.name} must be one of: {', '.join(opts)}.")
        return v
    if k == "links":
        links = [x for x in re.split(r"[\s;|]+", raw) if x]
        bad = [x for x in links if not re.match(r"^https?://\S+$", x, re.I)]
        if bad:
            raise ParseError(f"{f.name} must be links starting with http:// or https://, separated by spaces.")
        return links
    raise AssertionError(k)
