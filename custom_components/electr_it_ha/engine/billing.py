# SPDX-License-Identifier: GPL-3.0-or-later
"""The bill of a month that ended, and of a billing period.

At the month change the coordinator bills the month that just ended and keeps
the result: the energy by band, the taxable amount, VAT, the subtotal of each
section of the bill (engine.calculator.Category), every line of the bill, the
contract it was billed with and the market values used. They are saved as
computed, never computed again: the market values of a past month may no
longer be at hand, and the regulated tables may change. A month that could
not be billed keeps the reason instead. The supply chooses how many months
are kept: two years unless set otherwise, never less than one year, which is
what a comparison with other offers needs.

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

from .bands import Band
from .calculator import Bill, Category, Line, Unit
from .contract import Contract
from .counters import MonthEnergy


@dataclass(frozen=True, slots=True)
class ContractRef:
    """Which contract a month was billed with: enough to find it again."""

    supplier: str
    offer_code: str | None
    offer_name: str | None

    @classmethod
    def of(cls, contract: Contract) -> Self:
        """Refer to `contract`."""
        return cls(contract.supplier, contract.offer_code, contract.offer_name)

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dict."""
        return {
            "supplier": self.supplier,
            "offer_code": self.offer_code,
            "offer_name": self.offer_name,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        """Rebuild a reference from `to_dict` output."""
        return cls(data["supplier"], data.get("offer_code"), data.get("offer_name"))


def _line_to_dict(line: Line) -> dict[str, Any]:
    """Return a line of the bill as a JSON-serializable dict."""
    return {
        "code": line.code,
        "category": line.category.value,
        "start": line.start.isoformat(),
        "end": line.end.isoformat(),
        "quantity": str(line.quantity),
        "unit": line.unit.value,
        "unit_price": str(line.unit_price),
        "amount": str(line.amount),
        "vat": str(line.vat),
    }


def _line_from_dict(data: Mapping[str, Any]) -> Line:
    """Rebuild a line; raise ValueError when a later version wrote it."""
    return Line(
        data["code"],
        Category(data["category"]),
        date.fromisoformat(data["start"]),
        date.fromisoformat(data["end"]),
        Decimal(data["quantity"]),
        Unit(data["unit"]),
        Decimal(data["unit_price"]),
        Decimal(data["amount"]),
        Decimal(data["vat"]),
    )


def _lines_from_list(saved: Any) -> tuple[Line, ...] | None:
    """Rebuild the lines, or None when any of them cannot be read."""
    if not isinstance(saved, list):
        return None
    try:
        return tuple(_line_from_dict(item) for item in saved)
    except KeyError, TypeError, ValueError, ArithmeticError:
        return None


@dataclass(frozen=True, slots=True)
class ClosedMonth:
    """The bill of a month that ended, as computed when it was closed.

    `sections` is None for a month that could not be billed, and for a month
    saved by v0.1.0, which kept the totals only. `lines`, `contract` and
    `market` are None when not known: months saved up to v0.4.0 have none of
    them, and a month that could not be billed has no lines. `market` holds
    the market values used, by name (engine.market), in EUR/kWh.
    """

    energy: MonthEnergy
    taxable: Decimal | None
    vat: Decimal | None
    sections: Mapping[Category, Decimal] | None = None
    problem: str | None = None
    contract: ContractRef | None = None
    lines: tuple[Line, ...] | None = None
    market: Mapping[str, Decimal] | None = None
    warnings: tuple[str, ...] = ()

    @classmethod
    def billed(
        cls,
        energy: MonthEnergy,
        bill: Bill,
        contract: ContractRef | None = None,
        market: Mapping[str, Decimal] | None = None,
    ) -> Self:
        """Keep a bill whole: totals, section subtotals, lines and warnings."""
        sections = {category: bill.subtotal(category) for category in Category}
        return cls(
            energy,
            bill.taxable,
            bill.vat,
            sections,
            None,
            contract,
            bill.lines,
            None if market is None else dict(market),
            bill.warnings,
        )

    @classmethod
    def failed(
        cls, energy: MonthEnergy, problem: str, contract: ContractRef | None = None
    ) -> Self:
        """A month that could not be billed, and why."""
        return cls(energy, None, None, None, problem, contract)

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
            "contract": None if self.contract is None else self.contract.to_dict(),
            "lines": (
                None
                if self.lines is None
                else [_line_to_dict(line) for line in self.lines]
            ),
            "market": (
                None
                if self.market is None
                else {name: str(value) for name, value in self.market.items()}
            ),
            "warnings": list(self.warnings),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        """Rebuild a closed month from `to_dict` output, or an older version's."""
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
        contract = data.get("contract")
        market = data.get("market")
        return cls(
            MonthEnergy.from_dict(data["energy"]),
            None if taxable is None else Decimal(taxable),
            None if vat is None else Decimal(vat),
            sections,
            data.get("problem"),
            ContractRef.from_dict(contract) if isinstance(contract, Mapping) else None,
            _lines_from_list(data.get("lines")),
            (
                {name: Decimal(value) for name, value in market.items()}
                if isinstance(market, Mapping)
                else None
            ),
            tuple(data.get("warnings") or ()),
        )


# How many calendar months that ended are kept. The minimum covers a year,
# which also leaves room for the running period and the one before it while
# the month that just ended waits for its values.
MIN_KEEP_MONTHS = 12
DEFAULT_KEEP_MONTHS = 24
MAX_KEEP_MONTHS = 120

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


def keep_months(value: Any) -> int:
    """Read how many months to keep; missing or not a number means the default."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return DEFAULT_KEEP_MONTHS
    return max(MIN_KEEP_MONTHS, min(MAX_KEEP_MONTHS, int(value)))


def trimmed(
    history: Sequence[ClosedMonth], keep: int = DEFAULT_KEEP_MONTHS
) -> tuple[ClosedMonth, ...]:
    """Keep the months within `keep` calendar months of the newest, in order.

    A month the supply was not billed counts: after a gap fewer bills stay.
    """
    ordered = sorted(history, key=lambda bill: bill.energy.month)
    if not ordered:
        return ()
    oldest = _shift(ordered[-1].energy.month, 1 - keep)
    return tuple(bill for bill in ordered if bill.energy.month >= oldest)


def remember(
    history: Sequence[ClosedMonth],
    closed: ClosedMonth,
    keep: int = DEFAULT_KEEP_MONTHS,
) -> tuple[ClosedMonth, ...]:
    """Add a month that ended to the history, keeping `keep` calendar months."""
    by_month = {bill.energy.month: bill for bill in history}
    by_month[closed.energy.month] = closed
    return trimmed(list(by_month.values()), keep)


def plain_number(value: Decimal | None, digits: int) -> float | None:
    """Round a Decimal to a plain number for display, keeping None.

    A zero comes out as 0.0, never -0.0: 0 kWh at a negative price, or an
    amount that rounds to zero, keeps the sign of the Decimal otherwise.
    """
    if value is None:
        return None
    return round(float(value), digits) + 0.0


def _line_report(line: Line) -> dict[str, Any]:
    """Return a line of the bill as plain values."""
    return {
        "code": line.code,
        "category": line.category.value,
        "start": line.start.isoformat(),
        "end": line.end.isoformat(),
        "quantity": plain_number(line.quantity, 3),
        "unit": line.unit.value,
        "unit_price": plain_number(line.unit_price, 6),
        "amount": plain_number(line.amount, 2),
        "vat": plain_number(line.vat, 2),
    }


def report(month: ClosedMonth, running: bool = False) -> dict[str, Any]:
    """Return a month as plain, JSON-ready values: what get_bills answers.

    Amounts in EUR to the cent, energy in kWh, market values and unit prices
    in their own unit to six decimals. What is not known is None: how a month
    closed up to v0.4.0 was billed, the detail of a month that failed.
    """
    contract = month.contract
    energy = month.energy
    status = "running" if running else "failed" if month.problem else "billed"
    return {
        "month": f"{energy.month:%Y-%m}",
        "status": status,
        "problem": month.problem,
        "supplier": None if contract is None else contract.supplier,
        "offer_name": None if contract is None else contract.offer_name,
        "offer_code": None if contract is None else contract.offer_code,
        "energy": {
            "total": plain_number(energy.total, 3),
            **{band.value: plain_number(energy.kwh[band], 3) for band in Band},
        },
        "taxable": plain_number(month.taxable, 2),
        "vat": plain_number(month.vat, 2),
        "total": plain_number(month.total, 2),
        "sections": (
            None
            if month.sections is None
            else {
                category.value: plain_number(month.section(category), 2)
                for category in Category
            }
        ),
        "market": (
            None
            if month.market is None
            else {name: plain_number(value, 6) for name, value in month.market.items()}
        ),
        "lines": (
            None
            if month.lines is None
            else [_line_report(line) for line in month.lines]
        ),
        "warnings": list(month.warnings),
    }


def select_months(
    bills: Iterable[ClosedMonth], first: date | None = None, last: date | None = None
) -> tuple[ClosedMonth, ...]:
    """Return the months from the month of `first` to the month of `last`."""
    start = None if first is None else first.replace(day=1)
    end = None if last is None else last.replace(day=1)
    return tuple(
        bill
        for bill in bills
        if (start is None or bill.energy.month >= start)
        and (end is None or bill.energy.month <= end)
    )
