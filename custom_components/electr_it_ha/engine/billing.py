# SPDX-License-Identifier: GPL-3.0-or-later
"""The bill of a month that ended, and of a billing period.

At the month change the coordinator bills the month that just ended and keeps
the result: the energy by band, the taxable amount, VAT and the subtotal of
each section of the bill (engine.calculator.Category). A month that could not
be billed keeps the reason instead. The last few months are kept.

A supply is billed every month or every two months. A billing period of two
months is the sum of the bills of its months, as computed month by month: VAT
is rounded per line of each month, not once on the whole period, so the sum
can differ from the supplier's bill by a cent. Periods that do not start on
the first of a month are not modelled.

Pure Python: no Home Assistant imports are allowed in this package.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum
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


# How many months that ended are kept: enough for the running period and the
# one before it, also while the month that just ended waits for its values.
KEEP_MONTHS = 3

_ZERO = Decimal(0)


class Billing(StrEnum):
    """How often the supplier bills, and which months go together."""

    MONTHLY = "monthly"
    BIMONTHLY_JAN_FEB = "bimonthly_jan_feb"
    BIMONTHLY_FEB_MAR = "bimonthly_feb_mar"


def _shift(month: date, months: int) -> date:
    """Return the first day of the month `months` after `month`."""
    year, index = divmod(month.year * 12 + month.month - 1 + months, 12)
    return date(year, index + 1, 1)


def period_of(billing: Billing, month: date) -> tuple[date, ...]:
    """Return the first days of the months billed together with `month`."""
    month = month.replace(day=1)
    if billing is Billing.MONTHLY:
        return (month,)
    # The parity of the month that starts a pair: odd for Jan-Feb pairs.
    first_parity = 1 if billing is Billing.BIMONTHLY_JAN_FEB else 0
    start = month if month.month % 2 == first_parity else _shift(month, -1)
    return (start, _shift(start, 1))


def previous_period(billing: Billing, month: date) -> tuple[date, ...]:
    """Return the months of the period before the one of `month`."""
    start = period_of(billing, month)[0]
    return period_of(billing, _shift(start, -1))


@dataclass(frozen=True, slots=True)
class PeriodBill:
    """The bill of a billing period: the sum of the bills of its months.

    Amounts are None while a month of the period is not billed yet
    (`missing`) or could not be billed (`problem`).
    """

    months: tuple[date, ...]
    taxable: Decimal | None
    vat: Decimal | None
    sections: Mapping[Category, Decimal] | None
    missing: tuple[date, ...] = ()
    problem: str | None = None

    @property
    def start(self) -> date:
        """The first day of the period."""
        return self.months[0]

    @property
    def total(self) -> Decimal | None:
        """Amount due with VAT, or None when it is not known yet."""
        if self.taxable is None or self.vat is None:
            return None
        return self.taxable + self.vat

    def section(self, category: Category) -> Decimal | None:
        """Subtotal of a section before VAT, or None when it is not known."""
        if self.sections is None:
            return None
        return self.sections.get(category)


def period_bill(
    months: Sequence[date], bills: Iterable[ClosedMonth], until: date | None = None
) -> PeriodBill:
    """Add up the bills of `months`; bills of other months are ignored.

    For the running period, `until` is the running month: the months after
    it are still to come, and the total is the bill so far.
    """
    expected = [month for month in months if until is None or month <= until]
    by_month = {bill.energy.month: bill for bill in bills}
    found = [by_month[month] for month in expected if month in by_month]
    missing = tuple(month for month in expected if month not in by_month)
    problem = next((bill.problem for bill in found if bill.problem), None)
    if missing or problem is not None:
        return PeriodBill(tuple(months), None, None, None, missing, problem)
    taxable = sum((bill.taxable or _ZERO for bill in found), _ZERO)
    vat = sum((bill.vat or _ZERO for bill in found), _ZERO)
    sections = None
    if all(bill.sections is not None for bill in found):
        sections = {
            category: sum((bill.section(category) or _ZERO for bill in found), _ZERO)
            for category in Category
        }
    return PeriodBill(tuple(months), taxable, vat, sections)


def remember(
    history: Sequence[ClosedMonth], closed: ClosedMonth, keep: int = KEEP_MONTHS
) -> tuple[ClosedMonth, ...]:
    """Add a month that ended to the history, keeping the last `keep` months."""
    by_month = {bill.energy.month: bill for bill in history}
    by_month[closed.energy.month] = closed
    ordered = sorted(by_month.values(), key=lambda bill: bill.energy.month)
    return tuple(ordered[-keep:])
