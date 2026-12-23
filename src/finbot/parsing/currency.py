from __future__ import annotations

import re

from .expense import CURRENCIES
from .fields import ParseError


def norm_currency(text: str | None) -> str:
    """`usd`, `US dollars`-style words we know, or any 3-letter code. Empty means SGD."""
    t = (text or "").strip()
    if not t:
        return "SGD"
    c = CURRENCIES.get(t.lower(), t.upper())
    if not re.fullmatch(r"[A-Z]{3}", c):
        raise ParseError(f'"{t}" is not a currency code. Use a 3-letter code like USD, SGD, JPY or HKD.')
    return c
