# SPDX-License-Identifier: GPL-3.0-or-later
"""Regulated values published by ARERA and by the Portale Offerte, as kept in
regulated_values.json.

Two sources write this archive, each from a workflow of the repository:

- ARERA's tables of the Servizio di maggior tutela, one sheet per quarter
  (see tools/update_arera_regulated.py): the regulated service prices, the
  network tariffs and the system charges, but no taxes. A sheet names its
  quarter, and ARERA publishes it in the last days of the quarter before;
- the parameters file the Portale Offerte publishes once a day for the yearly
  cost of every offer (see tools/update_portale_parameters.py): the network
  tariffs, system charges and taxes, but only the PCV of the regulated
  service. The file of a day gives its values to the whole calendar quarter
  of that day, and the last value read in a quarter wins. On the first days
  of a quarter the Portale may still show the quarter before: those values
  stand in until the new ones appear, and then they are replaced for the
  whole quarter.

ARERA's values win: the Portale never replaces a value ARERA gave a quarter,
while ARERA replaces the Portale's. An entry from ARERA is told by its
source, which starts with "ARERA, ". Each entry keeps the day its value was
first read, which tells when an update came.

The file format:

    {
      "schema_version": 1,
      "updated": "2026-11-27",
      "attribution": "...",
      "values": {
        "asos_eur_kwh": [
          {"from": "2026-10-01", "to": "2026-12-31", "value": "0.031515",
           "first_seen": "2026-11-27",
           "source": "PO_Parametri_Mercato_Libero_E_20261127.csv"}
        ],
        ...
      }
    }

The integration builds one table out of the built-in one and this archive
(`combined`): where the built-in table has a value it wins, since it is
checked by hand against ARERA; the archive fills the quarters it does not
cover. Past the last value known, the last value stands in (`extended`), and
the figures are estimates until the real one arrives.

Values are keyed by the names of engine.regulated.Component, whose unit is
part of the name. A reader ignores names it does not know, so components can
be added without breaking older versions of the integration; a different
`schema_version` means a format it cannot read.

Pure Python: no Home Assistant imports are allowed in this package.
"""

import calendar
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, Self

from .regulated import Component, Rate, table_problems

SCHEMA_VERSION = 1
ATTRIBUTION = (
    "Values published by ARERA (Autorità di Regolazione per Energia Reti e "
    "Ambiente) in the economic conditions of the Servizio di maggior tutela, "
    "reused under CC BY-SA 4.0, and parameters published by the Portale Offerte "
    "of ARERA in its open data. Collected by electrITHA; this file is "
    "distributed under the same licence."
)
ARERA_SOURCE_PREFIX = "ARERA, "
_SOURCE_PREFIX = "Portale Offerte, "
_ESTIMATED = "Estimated: the last value known, from "
_TUTELA = frozenset(
    {
        Component.TUTELA_PE_MONO_EUR_KWH,
        Component.TUTELA_PE_F1_EUR_KWH,
        Component.TUTELA_PE_F23_EUR_KWH,
        Component.TUTELA_PD_EUR_KWH,
        Component.TUTELA_PPE_EUR_KWH,
        Component.TUTELA_PCV_EUR_POD_YEAR,
    }
)


class PublishedRatesError(ValueError):
    """The file cannot be read, or its values contradict each other."""


def quarter_bounds(day: date) -> tuple[date, date]:
    """Return the first and the last day of the calendar quarter of `day`."""
    first = (day.month - 1) // 3 * 3 + 1
    last = first + 2
    return (
        date(day.year, first, 1),
        date(day.year, last, calendar.monthrange(day.year, last)[1]),
    )


@dataclass(frozen=True, slots=True)
class Entry:
    """The value of a component for one quarter, from `valid_from` to `valid_to`."""

    component: Component
    valid_from: date
    valid_to: date
    value: Decimal
    first_seen: date
    source: str

    @property
    def from_arera(self) -> bool:
        """Whether the value comes from ARERA's tables, not from the Portale."""
        return self.source.startswith(ARERA_SOURCE_PREFIX)

    def rate(self) -> Rate:
        """Return the entry as a rate of the calculator's table."""
        source = self.source if self.from_arera else f"{_SOURCE_PREFIX}{self.source}"
        return Rate(self.component, self.valid_from, self.valid_to, self.value, source)


def _date(text: Any, what: str) -> date:
    if not isinstance(text, str):
        raise PublishedRatesError(f"{what}: expected a date as YYYY-MM-DD")
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise PublishedRatesError(f"{what}: '{text}' is not a date") from None


def _decimal(value: Any, what: str) -> Decimal:
    # A float would carry its binary error into the bill: numbers are strings.
    if not isinstance(value, str):
        raise PublishedRatesError(f"{what}: expected a number written as a string")
    try:
        number = Decimal(value)
    except InvalidOperation:
        raise PublishedRatesError(f"{what}: '{value}' is not a number") from None
    if not number.is_finite():
        raise PublishedRatesError(f"{what}: '{value}' is not a finite number")
    return number


def _entry(component: Component, position: int, item: Any) -> Entry:
    what = f"{component}[{position}]"
    if not isinstance(item, Mapping):
        raise PublishedRatesError(f"{what}: expected an object")
    source = item.get("source")
    if not isinstance(source, str) or not source.strip():
        raise PublishedRatesError(f"{what}: the source is missing")
    entry = Entry(
        component,
        _date(item.get("from"), f"{what}.from"),
        _date(item.get("to"), f"{what}.to"),
        _decimal(item.get("value"), f"{what}.value"),
        _date(item.get("first_seen"), f"{what}.first_seen"),
        source.strip(),
    )
    if entry.valid_to < entry.valid_from:
        raise PublishedRatesError(f"{what}: it ends before it starts")
    return entry


def _sorted(entries: list[Entry] | tuple[Entry, ...]) -> tuple[Entry, ...]:
    return tuple(sorted(entries, key=lambda item: (item.component, item.valid_from)))


@dataclass(frozen=True, slots=True)
class PublishedRates:
    """The content of regulated_values.json."""

    updated: date
    entries: tuple[Entry, ...]

    def __post_init__(self) -> None:
        """Refuse two values of the same component on the same day."""
        problems = table_problems(tuple(item.rate() for item in self.entries))
        if problems:
            raise PublishedRatesError("; ".join(problems))

    @classmethod
    def empty(cls) -> Self:
        """Return an archive with nothing read yet."""
        return cls(date.min, ())

    @classmethod
    def from_dict(cls, data: Any) -> Self:
        """Read the file content; PublishedRatesError when it is not sound."""
        if not isinstance(data, Mapping):
            raise PublishedRatesError("the file does not hold an object")
        version = data.get("schema_version")
        if version != SCHEMA_VERSION:
            raise PublishedRatesError(
                f"schema_version {version!r} is not supported (expected {SCHEMA_VERSION})"
            )
        groups = data.get("values")
        if not isinstance(groups, Mapping):
            raise PublishedRatesError("'values' is missing")
        entries: list[Entry] = []
        for component in Component:
            items = groups.get(component.value, [])
            if not isinstance(items, list):
                raise PublishedRatesError(f"{component}: expected a list")
            entries.extend(_entry(component, n, item) for n, item in enumerate(items))
        return cls(_date(data.get("updated"), "updated"), _sorted(entries))

    def to_dict(self) -> dict[str, Any]:
        """Return the file content, sorted so that a change reads as a small diff."""
        groups: dict[str, list[dict[str, str]]] = {}
        for item in self.entries:
            groups.setdefault(item.component.value, []).append(
                {
                    "from": item.valid_from.isoformat(),
                    "to": item.valid_to.isoformat(),
                    "value": str(item.value),
                    "first_seen": item.first_seen.isoformat(),
                    "source": item.source,
                }
            )
        return {
            "schema_version": SCHEMA_VERSION,
            "updated": self.updated.isoformat(),
            "attribution": ATTRIBUTION,
            "values": dict(sorted(groups.items())),
        }

    def observe(
        self, day: date, values: Mapping[Component, Decimal], source: str
    ) -> Self:
        """Add the values of the Portale's file of `day`; return self if unchanged.

        A value gives its quarter one entry. A value equal to the one already
        there changes nothing; a different one replaces it for the whole
        quarter, and its first day becomes `day`. A value ARERA gave the
        quarter is never replaced.
        """
        start, end = quarter_bounds(day)
        by_key = {(item.component, item.valid_from): item for item in self.entries}
        changed = False
        for component, value in values.items():
            old = by_key.get((component, start))
            if old is not None and (old.from_arera or old.value == value):
                continue
            by_key[(component, start)] = Entry(
                component, start, end, value, day, source
            )
            changed = True
        if not changed:
            return self
        return replace(self, updated=day, entries=_sorted(list(by_key.values())))

    def observe_arera(
        self,
        day: date,
        start: date,
        values: Mapping[Component, Decimal],
        source: str,
    ) -> Self:
        """Add the values of ARERA's sheet for the quarter that begins on `start`.

        Read on `day`; `source` starts with ARERA_SOURCE_PREFIX. A value
        replaces the Portale's for the quarter; when the two are equal only
        the source changes, and the first day stays. A value equal to one
        ARERA already gave changes nothing, even from a file renamed since.
        Return self when nothing changes.
        """
        bounds = quarter_bounds(start)
        if bounds[0] != start:
            raise PublishedRatesError(f"{start} is not the first day of a quarter")
        if not source.startswith(ARERA_SOURCE_PREFIX):
            raise PublishedRatesError(f"'{source}' does not name ARERA")
        by_key = {(item.component, item.valid_from): item for item in self.entries}
        changed = False
        for component, value in values.items():
            old = by_key.get((component, start))
            if old is not None and old.value == value:
                if old.from_arera:
                    continue
                first_seen = old.first_seen
            else:
                first_seen = day
            by_key[(component, start)] = Entry(
                component, start, bounds[1], value, first_seen, source
            )
            changed = True
        if not changed:
            return self
        return replace(self, updated=day, entries=_sorted(list(by_key.values())))

    def previous(self, component: Component, day: date) -> Decimal | None:
        """Return the value of `component` in the quarter before the one of `day`."""
        start, _ = quarter_bounds(day)
        before = start - timedelta(days=1)
        for item in self.entries:
            if (
                item.component is component
                and item.valid_from <= before <= item.valid_to
            ):
                return item.value
        return None

    def rates(self) -> tuple[Rate, ...]:
        """Return the archive as a rate table for the calculator."""
        return tuple(item.rate() for item in self.entries)


def _uncovered(
    start: date, end: date, covered: list[tuple[date, date]]
) -> list[tuple[date, date]]:
    """Return the runs of days from `start` to `end` outside `covered`."""
    runs: list[tuple[date, date]] = []
    day = start
    for first, last in sorted(covered):
        if last < day or first > end:
            continue
        if first > day:
            runs.append((day, first - timedelta(days=1)))
        day = max(day, last + timedelta(days=1))
        if day > end:
            return runs
    if day <= end:
        runs.append((day, end))
    return runs


def combined(
    published: PublishedRates | None, builtin: tuple[Rate, ...]
) -> tuple[Rate, ...]:
    """Return the built-in table, with the archive on the days it leaves out."""
    if published is None:
        return builtin
    covered: dict[Component, list[tuple[date, date]]] = {}
    for item in builtin:
        covered.setdefault(item.component, []).append((item.valid_from, item.valid_to))
    added = [
        replace(rate, valid_from=first, valid_to=last)
        for rate in published.rates()
        for first, last in _uncovered(
            rate.valid_from, rate.valid_to, covered.get(rate.component, [])
        )
    ]
    return (*builtin, *added)


def needed_components(
    *, regulated: bool, disp_bt: bool, resident: bool, pd: bool = False
) -> frozenset[Component]:
    """Return the components the calculator looks up for a supply.

    `pd` is for a free market contract that passes ARERA's PD through.
    """
    needed = set(Component)
    if not regulated:
        needed -= _TUTELA
    if pd:
        needed.add(Component.TUTELA_PD_EUR_KWH)
    if not (regulated or disp_bt):
        needed.discard(Component.DISP_BT_EUR_POD_YEAR)
    if resident:
        needed.discard(Component.ASOS_NON_RESIDENT_EUR_POD_YEAR)
    return frozenset(needed)


def extended(
    rates: tuple[Rate, ...], until: date, components: frozenset[Component]
) -> tuple[tuple[Rate, ...], date | None]:
    """Make the last value of each needed component last until `until`.

    Return the table and the first day a value stands in for one not known
    yet, or None when every needed value is known up to `until`.
    """
    last: dict[Component, Rate] = {}
    for item in rates:
        if item.component in components and (
            item.component not in last or item.valid_to > last[item.component].valid_to
        ):
            last[item.component] = item
    added: list[Rate] = []
    for item in last.values():
        if item.valid_to >= until:
            continue
        start = item.valid_to + timedelta(days=1)
        added.append(
            Rate(
                item.component,
                start,
                until,
                item.value,
                f"{_ESTIMATED}{item.valid_from.isoformat()}: {item.source}",
            )
        )
    if not added:
        return rates, None
    return (*rates, *added), min(rate.valid_from for rate in added)
