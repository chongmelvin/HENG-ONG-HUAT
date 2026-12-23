"""Exchange rates to SGD, remembered so a failed fetch falls back to the last known rate (and says so)."""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Optional

from ..domain.models import FxRate
from .ledger import LedgerError

ONE = Decimal(1)


class Rates:
    """`to_sgd("USD")` = how many SGD one USD is. Fetches once per currency, stores it, falls back to the last stored rate."""

    def __init__(self, repo, provider=None, on: Optional[date] = None) -> None:
        self.repo, self.provider, self.on = repo, provider, on or date.today()
        self._c: dict[str, Decimal] = {}
        self.stale: set[str] = set()
        self.missing: set[str] = set()

    @classmethod
    def from_snapshot(cls, repo, snap) -> "Rates":
        r = cls(repo, None, snap.date)
        r._c = {k: Decimal(v) for k, v in snap.rates.items()}
        return r

    def to_sgd(self, cur: str, strict: bool = False) -> Decimal:
        cur = (cur or "SGD").upper()
        if cur == "SGD":
            return ONE
        if cur in self._c:
            return self._c[cur]
        rate = None
        if self.provider is not None:
            try:
                rate = Decimal(str(self.provider.rate(cur, "SGD", self.on)))
                row = self.repo.get(FxRate, cur)
                if row is None:
                    self.repo.add(FxRate(id=cur, rate=rate, date=self.on))
                else:
                    row.rate, row.date = rate, self.on
                    self.repo.update(row)
            except Exception:
                rate = None
        if rate is None:
            last = self.repo.get(FxRate, cur)
            if last is not None:
                rate = last.rate
                self.stale.add(cur)
        if rate is None:
            if strict:
                raise LedgerError(f"I don't have a {cur} exchange rate yet and couldn't fetch one. Try again in a moment.")
            self.missing.add(cur)
            return ONE
        self._c[cur] = rate
        return rate

    def cross(self, base: str, quote: str, strict: bool = False) -> Decimal:
        """How many `quote` one `base` is worth."""
        return (self.to_sgd(base, strict) / self.to_sgd(quote, strict)).quantize(Decimal("0.00000001"))

    def sgd(self, amount: Decimal, cur: str, strict: bool = False) -> Decimal:
        return (amount * self.to_sgd(cur, strict)).quantize(Decimal("0.01"))

    def used(self) -> dict[str, str]:
        return {k: str(v) for k, v in self._c.items() if k != "SGD"}
