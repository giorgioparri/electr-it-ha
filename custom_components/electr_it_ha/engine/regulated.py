# SPDX-License-Identifier: GPL-3.0-or-later
"""Regulated values (ARERA tariffs, system charges, taxes) with validity dates.

The built-in table, for household customers in low voltage, is data, not
code: regulated_builtin.json, next to this module, checked by hand against
ARERA's publications. It covers only the values that change yearly or
quarterly. Market values that change every month (PUN, dispatching, capacity
market, CDispD) are not here: they are passed to the calculator as market
data.

The file holds a list of periods, each with its dates, its source and its
values, written as strings:

    {
      "schema_version": 1,
      "note": "...",
      "periods": [
        {"from": "2027-01-01", "to": "2027-03-31",
         "source": "ARERA, ...",
         "values": {"asos_eur_kwh": "0.031515", "arim_eur_kwh": null, ...}}
      ]
    }

A null is a value not known yet: it gives no rate, so that component comes
from the downloaded archive or, past it, from the last value known. Filling a
period in means writing its numbers in place of the nulls, and its source; a
period can be filled in part. Being written by hand, the file is read
strictly: an unknown key or component is a typing error, not a newer format.

Reading the file is I/O: the integration does it once, in the executor, and
passes the table on. Every lookup takes the table as an argument.

A lookup outside the covered dates raises RegulatedDataError: the engine never
guesses a tariff.

Pure Python: no Home Assistant imports are allowed in this package.
"""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from itertools import pairwise
from pathlib import Path
from typing import Any


class Component(StrEnum):
    """A regulated value; the unit is part of the name."""

    # Transport, distribution and metering (TD tariff for household customers).
    NETWORK_FIXED_EUR_POD_YEAR = "network_fixed_eur_pod_year"  # sigma1
    NETWORK_POWER_EUR_KW_YEAR = "network_power_eur_kw_year"  # sigma2
    NETWORK_ENERGY_EUR_KWH = "network_energy_eur_kwh"  # sigma3
    UC3_EUR_KWH = "uc3_eur_kwh"
    UC6_EUR_KWH = "uc6_eur_kwh"
    UC6_POWER_EUR_KW_YEAR = "uc6_power_eur_kw_year"
    # General system charges. The fixed quota applies to non-residents only.
    ASOS_EUR_KWH = "asos_eur_kwh"
    ARIM_EUR_KWH = "arim_eur_kwh"
    ASOS_NON_RESIDENT_EUR_POD_YEAR = "asos_non_resident_eur_pod_year"
    # Sale-side regulated component, also billed by free-market suppliers.
    DISP_BT_EUR_POD_YEAR = "disp_bt_eur_pod_year"
    # Regulated service (tutela) sale prices, EUR/kWh as billed on metered kWh.
    TUTELA_PE_MONO_EUR_KWH = "tutela_pe_mono_eur_kwh"
    TUTELA_PE_F1_EUR_KWH = "tutela_pe_f1_eur_kwh"
    TUTELA_PE_F23_EUR_KWH = "tutela_pe_f23_eur_kwh"
    TUTELA_PD_EUR_KWH = "tutela_pd_eur_kwh"
    TUTELA_PPE_EUR_KWH = "tutela_ppe_eur_kwh"
    TUTELA_PCV_EUR_POD_YEAR = "tutela_pcv_eur_pod_year"
    # Taxes.
    EXCISE_EUR_KWH = "excise_eur_kwh"
    VAT_RATE = "vat_rate"


class RegulatedDataError(LookupError):
    """No regulated value is known for the requested component and date."""


@dataclass(frozen=True, slots=True)
class Rate:
    """One value of a component, valid from `valid_from` to `valid_to` inclusive."""

    component: Component
    valid_from: date
    valid_to: date
    value: Decimal
    source: str


@dataclass(frozen=True, slots=True)
class Span:
    """A run of consecutive days sharing the same value."""

    start: date
    end: date
    value: Decimal

    @property
    def days(self) -> int:
        """Number of days in the span, both ends included."""
        return (self.end - self.start).days + 1


BUILTIN_FILE = Path(__file__).with_name("regulated_builtin.json")
SCHEMA_VERSION = 1
_KEYS = frozenset({"schema_version", "note", "periods"})
_PERIOD_KEYS = frozenset({"from", "to", "source", "values"})
_ORDER = {component: position for position, component in enumerate(Component)}


class BuiltinTableError(ValueError):
    """The built-in table cannot be read, or its values contradict each other."""


def _date(text: Any, what: str) -> date:
    if not isinstance(text, str):
        raise BuiltinTableError(f"{what}: expected a date as YYYY-MM-DD")
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise BuiltinTableError(f"{what}: '{text}' is not a date") from None


def _decimal(value: Any, what: str) -> Decimal:
    # A float would carry its binary error into the bill: numbers are strings.
    if not isinstance(value, str):
        raise BuiltinTableError(f"{what}: expected a number written as a string")
    try:
        number = Decimal(value)
    except InvalidOperation:
        raise BuiltinTableError(f"{what}: '{value}' is not a number") from None
    if not number.is_finite():
        raise BuiltinTableError(f"{what}: '{value}' is not a finite number")
    return number


def _period(position: int, item: Any) -> list[Rate]:
    what = f"periods[{position}]"
    if not isinstance(item, Mapping):
        raise BuiltinTableError(f"{what}: expected an object")
    unknown = sorted(set(item) - _PERIOD_KEYS)
    if unknown:
        raise BuiltinTableError(f"{what}: unknown keys {', '.join(unknown)}")
    valid_from = _date(item.get("from"), f"{what}.from")
    valid_to = _date(item.get("to"), f"{what}.to")
    if valid_to < valid_from:
        raise BuiltinTableError(f"{what}: it ends before it starts")
    values = item.get("values")
    if not isinstance(values, Mapping) or not values:
        raise BuiltinTableError(f"{what}.values: expected a non-empty object")
    source = item.get("source")
    if source is not None and (not isinstance(source, str) or not source.strip()):
        raise BuiltinTableError(f"{what}.source: expected text or null")
    rates: list[Rate] = []
    for name, value in values.items():
        try:
            component = Component(name)
        except ValueError:
            raise BuiltinTableError(f"{what}: '{name}' is not a component") from None
        if value is None:
            continue
        if source is None:
            raise BuiltinTableError(
                f"{what}: {name} has a value but the period no source"
            )
        number = _decimal(value, f"{what}.{name}")
        rates.append(Rate(component, valid_from, valid_to, number, source.strip()))
    return rates


def load_table(data: Any) -> tuple[Rate, ...]:
    """Read the content of the built-in table; BuiltinTableError when not sound.

    Rates come out by component, in the order of Component, then by date.
    """
    if not isinstance(data, Mapping):
        raise BuiltinTableError("the file does not hold an object")
    unknown = sorted(set(data) - _KEYS)
    if unknown:
        raise BuiltinTableError(f"unknown keys {', '.join(unknown)}")
    version = data.get("schema_version")
    if version != SCHEMA_VERSION:
        raise BuiltinTableError(
            f"schema_version {version!r} is not supported (expected {SCHEMA_VERSION})"
        )
    periods = data.get("periods")
    if not isinstance(periods, list):
        raise BuiltinTableError("'periods' is missing")
    rates = sorted(
        (found for n, item in enumerate(periods) for found in _period(n, item)),
        key=lambda item: (_ORDER[item.component], item.valid_from),
    )
    problems = table_problems(tuple(rates))
    if problems:
        raise BuiltinTableError("; ".join(problems))
    return tuple(rates)


def read_builtin(path: Path = BUILTIN_FILE) -> tuple[Rate, ...]:
    """Read the built-in table from disk. This is I/O: off the event loop."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as err:
        raise BuiltinTableError(f"{path.name}: {err}") from err
    return load_table(data)


def find_rate(component: Component, day: date, rates: tuple[Rate, ...]) -> Rate:
    """Return the rate in force for `component` on `day`."""
    for item in rates:
        if item.component is component and item.valid_from <= day <= item.valid_to:
            return item
    raise RegulatedDataError(f"no value for {component} on {day.isoformat()}")


def rate(component: Component, day: date, rates: tuple[Rate, ...]) -> Decimal:
    """Return the value in force for `component` on `day`."""
    return find_rate(component, day, rates).value


def spans(
    component: Component, start: date, end: date, rates: tuple[Rate, ...]
) -> list[Span]:
    """Split `start`..`end` (inclusive) into runs of days with the same value.

    Tariffs can change in the middle of a billing period, so charges are
    computed span by span.
    """
    if end < start:
        raise ValueError(f"end {end.isoformat()} is before start {start.isoformat()}")
    result: list[Span] = []
    day = start
    while day <= end:
        item = find_rate(component, day, rates)
        last = min(item.valid_to, end)
        if result and result[-1].value == item.value:
            result[-1] = Span(result[-1].start, last, item.value)
        else:
            result.append(Span(day, last, item.value))
        day = last + timedelta(days=1)
    return result


def table_problems(rates: tuple[Rate, ...]) -> list[str]:
    """Return the inconsistencies found in a rate table (empty when sound).

    Checks that no period is reversed and that two periods of the same
    component never overlap. Gaps are allowed: they raise at lookup time.
    """
    problems: list[str] = []
    by_component: dict[Component, list[Rate]] = {}
    for item in rates:
        if item.valid_to < item.valid_from:
            problems.append(f"{item.component}: period ends before it starts")
        by_component.setdefault(item.component, []).append(item)
    for component, items in by_component.items():
        items.sort(key=lambda item: item.valid_from)
        problems.extend(
            f"{component}: periods overlap on {later.valid_from.isoformat()}"
            for earlier, later in pairwise(items)
            if later.valid_from <= earlier.valid_to
        )
    return problems
