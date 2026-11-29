# SPDX-License-Identifier: GPL-3.0-or-later
"""The official values in force on a day, as the "official values" devices show them.

A regulated value (engine.regulated.Component) is read from the table the
calculator uses: the built-in one combined with the archive of the Portale
Offerte (engine.published_rates.combined). A market value (dispatching,
capacity market, CDispD) is read from market_values.json (engine.published).

The value in force is the one whose period covers the day. When none does,
the last value known stands in, as it does in the calculator, and the result
says it is an estimate; its dates stay those of the real value it comes from.
The period before is the one ending the day before the value starts, even
when its value is the same: a quarter with an unchanged tariff is still a
quarter of its own.

These values are shown, never used for a bill: the calculator reads the same
tables on its own.

Pure Python: no Home Assistant imports are allowed in this package.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from .published import Published
from .regulated import Component, Rate


@dataclass(frozen=True, slots=True)
class Period:
    """A value, valid from `valid_from` to `valid_to` inclusive, and its source."""

    value: Decimal
    valid_from: date
    valid_to: date
    source: str

    def covers(self, day: date) -> bool:
        """True when `day` is in the period."""
        return self.valid_from <= day <= self.valid_to


@dataclass(frozen=True, slots=True)
class InForce:
    """The value shown for a day, whether it is an estimate, and the one before."""

    current: Period
    estimated: bool
    previous: Period | None


def _in_force(periods: Iterable[Period], day: date) -> InForce | None:
    """Return the period in force on `day`, or the last one before it."""
    items = list(periods)
    current = next((item for item in items if item.covers(day)), None)
    estimated = current is None
    if current is None:
        current = max(
            (item for item in items if item.valid_to < day),
            key=lambda item: item.valid_to,
            default=None,
        )
        if current is None:
            return None
    before = current.valid_from - timedelta(days=1)
    previous = next((item for item in items if item.covers(before)), None)
    return InForce(current, estimated, previous)


def regulated_in_force(
    rates: tuple[Rate, ...], component: Component, day: date
) -> InForce | None:
    """Return the value of `component` in force on `day`; None if none is known.

    `rates` is the combined table, not the extended one: an estimate keeps
    the dates of the value it repeats.
    """
    return _in_force(
        (
            Period(item.value, item.valid_from, item.valid_to, item.source)
            for item in rates
            if item.component is component
        ),
        day,
    )


def market_in_force(
    published: Published | None, name: str, day: date
) -> InForce | None:
    """Return the market value `name` in force on `day`; None if none is known.

    The CDispD of a month comes out after the month starts: until then the
    one of the month before stands in, as an estimate.
    """
    if published is None:
        return None
    return _in_force(
        (
            Period(item.eur_kwh, item.valid_from, item.valid_to, item.source)
            for item in published.values
            if item.name == name
        ),
        day,
    )
