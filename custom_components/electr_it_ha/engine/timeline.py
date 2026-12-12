# SPDX-License-Identifier: GPL-3.0-or-later
"""The contracts of a supply over time.

A supply starts with one contract, stored at the top of its configuration
(`contract`, `billing`, `market`), whose start is not known. A change of
supplier or offer is stored in `contract_changes`: the first day of the month
it takes effect from, the new contract, how it is billed and where its market
values come from. Each month is billed with the contract in force on its first
day, so a month that ended keeps its contract after a change, however long
it waits for its values.

Changes start on the first of a month: counters are kept by month, and a
change of supplier takes effect on the first of a month anyway. A change also
closes the billing period of the old contract: the old supplier sends a
closing bill, the new one starts its own periods.

The past changes are kept: they are the history of the contracts of the
supply. Older versions of the integration ignore `contract_changes` and keep
using the contract it started with.

Pure Python: no Home Assistant imports are allowed in this package.
"""

from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import date
from typing import Any, Self

from .billing import Billing, period_of
from .contract import Contract, ContractError

# Keys of the configuration of a supply. The first three match CONF_CONTRACT,
# CONF_BILLING and CONF_MARKET of the integration.
CHANGES = "contract_changes"
_CONTRACT = "contract"
_BILLING = "billing"
_MARKET = "market"
_START = "start"


class TimelineError(ValueError):
    """The contract changes stored for a supply are not valid."""


@dataclass(frozen=True, slots=True)
class Term:
    """A contract and what goes with it, in force from `start`.

    `start` is None for the contract the supply started with. `market` maps
    each market value name to an entity id or a number in EUR/kWh.
    """

    start: date | None
    contract: Contract
    billing: Billing
    market: Mapping[str, str | float]

    def to_dict(self) -> dict[str, Any]:
        """Return the change as the configuration stores it."""
        return {
            _START: None if self.start is None else self.start.isoformat(),
            _CONTRACT: self.contract.to_dict(),
            _BILLING: self.billing.value,
            _MARKET: dict(self.market),
        }


def _billing(value: Any) -> Billing:
    """Read how a contract is billed; missing or unknown means monthly."""
    try:
        return Billing(value)
    except ValueError:
        return Billing.MONTHLY


def _shift(month: date, months: int) -> date:
    """Return the first day of the month `months` after `month`."""
    year, index = divmod(month.year * 12 + month.month - 1 + months, 12)
    return date(year, index + 1, 1)


def earliest_start(running: date, pending: date | None) -> date:
    """Return the first month a change may start from.

    A month already billed is never billed again: a change reaches back at
    most to the month that ended and still waits for its values, if any, or
    else to the running month.
    """
    return pending if pending is not None else running


_MONTH_NAMES = {
    "it": (
        "gennaio",
        "febbraio",
        "marzo",
        "aprile",
        "maggio",
        "giugno",
        "luglio",
        "agosto",
        "settembre",
        "ottobre",
        "novembre",
        "dicembre",
    ),
    "en": (
        "January",
        "February",
        "March",
        "April",
        "May",
        "June",
        "July",
        "August",
        "September",
        "October",
        "November",
        "December",
    ),
}


def month_choices(
    earliest: date, scheduled: date | None = None, count: int = 13
) -> list[date]:
    """Return the months a change may start from, for a menu.

    `count` months from `earliest`, plus the month of the change already
    scheduled when it falls further on, so that editing it shows it picked.
    """
    months = [_shift(earliest, step) for step in range(count)]
    if scheduled is not None and scheduled > months[-1]:
        months.append(scheduled)
    return months


def month_label(month: date, language: str) -> str:
    """Name a month in Italian or, for any other language, in English."""
    names = _MONTH_NAMES.get(language.split("-")[0].lower(), _MONTH_NAMES["en"])
    return f"{names[month.month - 1]} {month.year}"


def _term(item: Any, start: date | None, what: str) -> Term:
    """Read a contract with its billing and market sources."""
    try:
        contract = Contract.from_dict(item.get(_CONTRACT))
    except ContractError as err:
        raise TimelineError(f"{what}: {'; '.join(err.errors)}") from err
    market = item.get(_MARKET) or {}
    if not isinstance(market, Mapping):
        raise TimelineError(f"{what}: market is not an object")
    return Term(start, contract, _billing(item.get(_BILLING)), dict(market))


def _start(item: Any, what: str) -> date:
    """Read the first day of a change."""
    try:
        start = date.fromisoformat(item[_START])
    except (KeyError, TypeError, ValueError) as err:
        raise TimelineError(f"{what}: no valid start") from err
    if start.day != 1:
        raise TimelineError(f"{what}: starts on {start}, not the first of a month")
    return start


@dataclass(frozen=True, slots=True)
class Timeline:
    """The contracts of a supply, in order: the first has no start."""

    terms: tuple[Term, ...]

    @classmethod
    def from_data(cls, data: Mapping[str, Any]) -> Self:
        """Read the configuration of a supply, or raise TimelineError."""
        terms = [_term(data, None, "contract")]
        changes = data.get(CHANGES) or []
        if not isinstance(changes, list):
            raise TimelineError(f"{CHANGES}: not a list")
        for position, item in enumerate(changes):
            what = f"{CHANGES}[{position}]"
            if not isinstance(item, Mapping):
                raise TimelineError(f"{what}: not an object")
            start = _start(item, what)
            previous = terms[-1].start
            if previous is not None and start <= previous:
                raise TimelineError(f"{what}: starts on {start}, not after {previous}")
            terms.append(_term(item, start, what))
        return cls(tuple(terms))

    def changes_data(self) -> list[dict[str, Any]]:
        """Return the changes as the configuration stores them."""
        return [term.to_dict() for term in self.terms[1:]]

    def _index(self, day: date) -> int:
        """Return the position of the contract in force on the month of `day`."""
        first = day.replace(day=1)
        index = 0
        for position, term in enumerate(self.terms):
            if term.start is not None and term.start <= first:
                index = position
        return index

    def term_for(self, day: date) -> Term:
        """Return the contract in force in the month of `day`."""
        return self.terms[self._index(day)]

    def next_change(self, day: date) -> Term | None:
        """Return the first change that starts after `day`, if any."""
        return next(
            (
                term
                for term in self.terms
                if term.start is not None and term.start > day
            ),
            None,
        )

    def period(self, month: date) -> tuple[date, ...]:
        """Return the months billed together with `month`.

        The period follows the billing of the contract of `month`, and holds
        only the months of that contract.
        """
        index = self._index(month)
        term = self.terms[index]
        end = self.terms[index + 1].start if index + 1 < len(self.terms) else None
        return tuple(
            first
            for first in period_of(term.billing, month)
            if (term.start is None or first >= term.start)
            and (end is None or first < end)
        )

    def previous_period(self, month: date) -> tuple[date, ...]:
        """Return the months of the period before the one of `month`."""
        return self.period(_shift(self.period(month)[0], -1))

    def with_change(self, change: Term, today: date) -> Self:
        """Schedule `change`, replacing the change still to come, if any.

        It must start on the first of a month, after the contract in force
        today; how far back it may reach is the caller's (earliest_start).
        """
        if change.start is None or change.start.day != 1:
            raise TimelineError(
                f"a change starts on the first of a month, not {change.start}"
            )
        kept = [
            term for term in self.terms if term.start is None or term.start <= today
        ]
        last = kept[-1].start
        if last is not None and change.start <= last:
            raise TimelineError(
                f"a change on {change.start} is not after the contract in force since {last}"
            )
        return type(self)((*kept, change))

    def without_change(self, today: date) -> Self:
        """Cancel the change still to come, if any."""
        return type(self)(
            tuple(
                term for term in self.terms if term.start is None or term.start <= today
            )
        )

    def corrected(self, today: date, term: Term) -> Self:
        """Replace the contract in force today, keeping the day it started."""
        index = self._index(today)
        terms = list(self.terms)
        terms[index] = replace(term, start=terms[index].start)
        return type(self)(tuple(terms))

    def to_data(self, data: Mapping[str, Any]) -> dict[str, Any]:
        """Write the timeline into a copy of the configuration of the supply."""
        first = self.terms[0]
        written = {
            **data,
            _CONTRACT: first.contract.to_dict(),
            _BILLING: first.billing.value,
            _MARKET: dict(first.market),
        }
        changes = self.changes_data()
        if changes:
            written[CHANGES] = changes
        else:
            written.pop(CHANGES, None)
        return written
