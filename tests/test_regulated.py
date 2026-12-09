# SPDX-License-Identifier: GPL-3.0-or-later
"""The built-in table of regulated values. Run as a script:

    python3 tests/test_regulated.py

The table is written by hand, one column per quarter. A cell left as None is
not known yet: it gives no value, and the integration takes that component
from the downloaded archive, or from the last value known. A cell filled in
needs the source of its quarter. Every value written must also be plausible,
with the same bounds the ARERA updater applies to what it reads, so that a
figure typed in the wrong unit fails here instead of in a bill.
"""

import sys
from collections.abc import Callable
from datetime import date
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "tools"))

import update_arera_regulated as arera

from engine import regulated as r
from engine.regulated import RATES, Component, Rate, table_problems

D = Decimal
C = Component
_failures: list[str] = []

QUARTERS = (
    (date(2030, 1, 1), date(2030, 3, 31)),
    (date(2030, 4, 1), date(2030, 6, 30)),
    (date(2030, 7, 1), date(2030, 9, 30)),
    (date(2030, 10, 1), date(2030, 12, 31)),
)
NO_SOURCES = (None, None, None, None)
SOURCES = ("sheet gen-mar", None, None, None)

# Taxes are not in ARERA's tables: their bounds are set here.
TAX_BOUNDS: dict[Component, tuple[Decimal, Decimal]] = {
    C.EXCISE_EUR_KWH: (D(0), D("0.1")),
    C.VAT_RATE: (D(0), D("0.25")),
}


def check(what: str, actual: object, expected: object) -> None:
    """Compare a value with the expected one."""
    ok = actual == expected
    print(f"{'PASS' if ok else 'FAIL'}  {what}: {actual}, expected {expected}")
    if not ok:
        _failures.append(what)


def raises(
    what: str, error: type[Exception], call: Callable[..., object], *args: object
) -> None:
    """Check that a call raises `error`."""
    try:
        call(*args)
    except error as err:
        print(f"PASS  {what}: {err}")
    else:
        print(f"FAIL  {what}: no {error.__name__} raised")
        _failures.append(what)


def test_empty_quarters() -> None:
    """Cells left as None give no value."""
    rows = (
        (C.ASOS_EUR_KWH, None, None, None, None),
        (C.ARIM_EUR_KWH, None, None, None, None),
    )
    check("nothing filled", r.quarterly_rates(QUARTERS, rows, NO_SOURCES), ())


def test_first_quarter_filled() -> None:
    """A filled cell is a value for its quarter, with the quarter's source."""
    rows = (
        (C.ASOS_EUR_KWH, "0.031515", None, None, None),
        (C.ARIM_EUR_KWH, None, None, None, None),
    )
    check(
        "one value",
        r.quarterly_rates(QUARTERS, rows, SOURCES),
        (
            Rate(
                C.ASOS_EUR_KWH,
                date(2030, 1, 1),
                date(2030, 3, 31),
                D("0.031515"),
                "sheet gen-mar",
            ),
        ),
    )


def test_value_without_source() -> None:
    """A filled cell in a quarter with no source is refused."""
    rows = ((C.ASOS_EUR_KWH, None, "0.031515", None, None),)
    raises("no source", ValueError, r.quarterly_rates, QUARTERS, rows, SOURCES)


def test_wrong_columns() -> None:
    """A row must have one cell per quarter."""
    rows = ((C.ASOS_EUR_KWH, "0.031515", None, None),)
    raises("three cells", ValueError, r.quarterly_rates, QUARTERS, rows, SOURCES)
    raises(
        "three sources",
        ValueError,
        r.quarterly_rates,
        QUARTERS,
        ((C.ASOS_EUR_KWH, None, None, None, None),),
        ("a", None, None),
    )


def test_annual() -> None:
    """A yearly value covers the whole year; None gives nothing."""
    check(
        "nothing filled",
        r.annual_rates(2030, ((C.EXCISE_EUR_KWH, None),), "law"),
        (),
    )
    check(
        "one value",
        r.annual_rates(2030, ((C.EXCISE_EUR_KWH, "0.0227"), (C.VAT_RATE, None)), "law"),
        (
            Rate(
                C.EXCISE_EUR_KWH,
                date(2030, 1, 1),
                date(2030, 12, 31),
                D("0.0227"),
                "law",
            ),
        ),
    )


def test_2027_lists_every_component() -> None:
    """The 2027 placeholders name the same components as 2026, in order."""
    check(
        "quarterly",
        [row[0] for row in r._BY_QUARTER_2027],
        [row[0] for row in r._BY_QUARTER_2026],
    )
    check(
        "annual",
        [row[0] for row in r._ANNUAL_2027],
        [row[0] for row in r._ANNUAL_2026],
    )


def test_2026_unchanged() -> None:
    """The 2026 table gives four values a component, two for the taxes."""
    in_2026 = [item for item in RATES if item.valid_from.year == 2026]
    check("count", len(in_2026), 16 * 4 + 2)
    check(
        "ASOS Q3",
        r.rate(C.ASOS_EUR_KWH, date(2026, 8, 15)),
        D("0.031515"),
    )


def test_table_sound() -> None:
    """No period of the built-in table is reversed or overlaps another."""
    check("problems", table_problems(RATES), [])


def test_values_plausible() -> None:
    """Every built-in value lies in the bounds, and PE single lies between bands."""
    bounds = {**arera.BOUNDS, **TAX_BOUNDS}
    outside = [
        f"{item.component} {item.valid_from}: {item.value}"
        for item in RATES
        if not bounds[item.component][0] <= item.value <= bounds[item.component][1]
    ]
    check("outside the bounds", outside, [])
    by_start: dict[date, dict[Component, Decimal]] = {}
    for item in RATES:
        by_start.setdefault(item.valid_from, {})[item.component] = item.value
    wrong = []
    for start, values in sorted(by_start.items()):
        if all(component in values for component in arera.PE_BANDS):
            mono, f1, f23 = (values[component] for component in arera.PE_BANDS)
            if not min(f1, f23) <= mono <= max(f1, f23):
                wrong.append(f"{start}: PE {mono} not between {f1} and {f23}")
    check("PE single between F1 and F23", wrong, [])


def main() -> int:
    """Run every case and report."""
    for test in (
        test_empty_quarters,
        test_first_quarter_filled,
        test_value_without_source,
        test_wrong_columns,
        test_annual,
        test_2027_lists_every_component,
        test_2026_unchanged,
        test_table_sound,
        test_values_plausible,
    ):
        test()
    if _failures:
        print(f"\n{len(_failures)} check(s) failed")
        return 1
    print("\nAll checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
