# SPDX-License-Identifier: GPL-3.0-or-later
"""The bill of a month that ended, as kept between restarts.

At the month change the coordinator bills the month that just ended and keeps
the result: the energy by band, the taxable amount, VAT and the subtotal of
each section of the bill (engine.calculator.Category). A month that could not
be billed keeps the reason instead.

Pure Python: no Home Assistant imports are allowed in this package.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Self

from .calculator import Bill, Category
from .counters import MonthEnergy


@dataclass(frozen=True, slots=True)
class ClosedMonth:
    """The bill of a month that ended, as computed when it was closed.

    `sections` is None for a month that could not be billed, and for a month
    saved by v0.1.0, which kept the totals only.
    """

    energy: MonthEnergy
    taxable: Decimal | None
    vat: Decimal | None
    sections: Mapping[Category, Decimal] | None = None
    problem: str | None = None

    @classmethod
    def billed(cls, energy: MonthEnergy, bill: Bill) -> Self:
        """Keep the totals and the section subtotals of a bill."""
        sections = {category: bill.subtotal(category) for category in Category}
        return cls(energy, bill.taxable, bill.vat, sections)

    @classmethod
    def failed(cls, energy: MonthEnergy, problem: str) -> Self:
        """A month that could not be billed, and why."""
        return cls(energy, None, None, None, problem)

    @property
    def total(self) -> Decimal | None:
        """Amount due with VAT, or None when the month could not be billed."""
        if self.taxable is None or self.vat is None:
            return None
        return self.taxable + self.vat

    def section(self, category: Category) -> Decimal | None:
        """Subtotal of a section before VAT, or None when it is not known."""
        if self.sections is None:
            return None
        return self.sections.get(category)

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dict."""
        return {
            "energy": self.energy.to_dict(),
            "taxable": None if self.taxable is None else str(self.taxable),
            "vat": None if self.vat is None else str(self.vat),
            "sections": (
                None
                if self.sections is None
                else {
                    category.value: str(amount)
                    for category, amount in self.sections.items()
                }
            ),
            "problem": self.problem,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        """Rebuild a closed month from `to_dict` output, or from v0.1.0's."""
        taxable, vat = data.get("taxable"), data.get("vat")
        saved = data.get("sections")
        sections = None
        if isinstance(saved, Mapping):
            known = {category.value: category for category in Category}
            sections = {
                known[name]: Decimal(amount)
                for name, amount in saved.items()
                if name in known
            }
        return cls(
            MonthEnergy.from_dict(data["energy"]),
            None if taxable is None else Decimal(taxable),
            None if vat is None else Decimal(vat),
            sections,
            data.get("problem"),
        )
