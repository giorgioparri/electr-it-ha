# SPDX-License-Identifier: GPL-3.0-or-later
"""The official values in force on a day, as the "official values" devices
show them. Run as a script:

    python3 tests/test_official.py

The regulated values come from the built-in table of 2026 and, from 2027, from
an archive of the Portale Offerte made up here; the market values from a
market_values.json made up here with the real figures of 2026.
"""

import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

sys.path.insert(
    0, str(Path(__file__).parents[1] / "custom_components" / "electr_it_ha")
)

from engine.official import InForce, Period, market_in_force, regulated_in_force
from engine.published import Published
from engine.published_rates import PublishedRates, combined
from engine.regulated import Component, Rate, read_builtin

D = Decimal
C = Component
RATES = read_builtin()
_failures: list[str] = []

Q1_2027_FILE = "PO_Parametri_Mercato_Libero_E_20270105.csv"
PORTALE = f"Portale Offerte, {Q1_2027_FILE}"


def check(what: str, actual: object, expected: object) -> None:
    """Compare a value with the expected one."""
    ok = actual == expected
    print(f"{'PASS' if ok else 'FAIL'}  {what}: {actual}, expected {expected}")
    if not ok:
        _failures.append(what)


def builtin(component: Component, start: date, end: date, value: str) -> Period:
    """A period of the built-in table, with the source it carries."""
    rate = next(
        item
        for item in RATES
        if item.component is component and item.valid_from == start
    )
    return Period(D(value), start, end, rate.source)


def with_q1_2027() -> tuple[Rate, ...]:
    """The built-in table, with an archive that holds ASOS for Q1 2027."""
    archive = PublishedRates.empty().observe(
        date(2027, 1, 5), {C.ASOS_EUR_KWH: D("0.030000")}, Q1_2027_FILE
    )
    return combined(archive, RATES)


def test_regulated_in_force() -> None:
    """A value of the built-in table, with the quarter before it."""
    day = date(2026, 8, 15)
    check(
        "ASOS in force in August 2026",
        regulated_in_force(RATES, C.ASOS_EUR_KWH, day),
        InForce(
            builtin(C.ASOS_EUR_KWH, date(2026, 7, 1), date(2026, 9, 30), "0.031515"),
            False,
            builtin(C.ASOS_EUR_KWH, date(2026, 4, 1), date(2026, 6, 30), "0.028657"),
        ),
    )
    # The same value as the quarter before is still a period of its own.
    found = regulated_in_force(RATES, C.NETWORK_FIXED_EUR_POD_YEAR, date(2026, 11, 29))
    check(
        "sigma1, previous quarter unchanged",
        None if found is None else found.previous,
        builtin(
            C.NETWORK_FIXED_EUR_POD_YEAR, date(2026, 7, 1), date(2026, 9, 30), "23.04"
        ),
    )


def test_regulated_yearly() -> None:
    """A value for the whole year has no period before it in the table."""
    check(
        "excise in force in November 2026",
        regulated_in_force(RATES, C.EXCISE_EUR_KWH, date(2026, 11, 29)),
        InForce(
            builtin(C.EXCISE_EUR_KWH, date(2026, 1, 1), date(2026, 12, 31), "0.0227"),
            False,
            None,
        ),
    )


def test_regulated_from_archive() -> None:
    """A quarter the archive covers: the Portale is the source."""
    check(
        "ASOS in force in February 2027",
        regulated_in_force(with_q1_2027(), C.ASOS_EUR_KWH, date(2027, 2, 10)),
        InForce(
            Period(D("0.030000"), date(2027, 1, 1), date(2027, 3, 31), PORTALE),
            False,
            builtin(C.ASOS_EUR_KWH, date(2026, 10, 1), date(2026, 12, 31), "0.031515"),
        ),
    )


def test_regulated_estimated() -> None:
    """Past the last value known, the last value stands in, with its own dates."""
    check(
        "sigma1 in February 2027, built-in table only",
        regulated_in_force(RATES, C.NETWORK_FIXED_EUR_POD_YEAR, date(2027, 2, 10)),
        InForce(
            builtin(
                C.NETWORK_FIXED_EUR_POD_YEAR,
                date(2026, 10, 1),
                date(2026, 12, 31),
                "23.04",
            ),
            True,
            builtin(
                C.NETWORK_FIXED_EUR_POD_YEAR,
                date(2026, 7, 1),
                date(2026, 9, 30),
                "23.04",
            ),
        ),
    )
    # The Portale never publishes the prices of the regulated service.
    found = regulated_in_force(
        with_q1_2027(), C.TUTELA_PE_MONO_EUR_KWH, date(2027, 2, 10)
    )
    check(
        "tutela PE in 2027 is an estimate",
        None if found is None else (found.current.value, found.estimated),
        (D("0.26898"), True),
    )


def test_regulated_unknown() -> None:
    """No value at all: nothing to show."""
    check(
        "empty table",
        regulated_in_force((), C.ASOS_EUR_KWH, date(2026, 11, 29)),
        None,
    )
    check(
        "a day before the table starts",
        regulated_in_force(RATES, C.ASOS_EUR_KWH, date(2025, 12, 31)),
        None,
    )


DISPATCHING_Q3 = "Terna, 3Q2026"
DISPATCHING_Q4 = "Terna, 4Q2026"
CDISPD_SEP = "ARERA, settembre 2026"
CDISPD_OCT = "ARERA, ottobre 2026"

MARKET = Published.from_dict(
    {
        "schema_version": 1,
        "updated": "2026-11-21",
        "values": {
            "dispatching": [
                {
                    "from": "2026-07-01",
                    "to": "2026-09-30",
                    "eur_kwh": "0.010501",
                    "source": DISPATCHING_Q3,
                },
                {
                    "from": "2026-10-01",
                    "to": "2026-12-31",
                    "eur_kwh": "0.009888",
                    "source": DISPATCHING_Q4,
                },
            ],
            "cdispd": [
                {
                    "from": "2026-09-01",
                    "to": "2026-09-30",
                    "eur_kwh": "0.015068",
                    "source": CDISPD_SEP,
                },
                {
                    "from": "2026-10-01",
                    "to": "2026-10-31",
                    "eur_kwh": "0.014642",
                    "source": CDISPD_OCT,
                },
            ],
        },
    }
)

SEP = Period(D("0.015068"), date(2026, 9, 1), date(2026, 9, 30), CDISPD_SEP)
OCT = Period(D("0.014642"), date(2026, 10, 1), date(2026, 10, 31), CDISPD_OCT)


def test_market_in_force() -> None:
    """A published value that covers the day, with the one before it."""
    check(
        "dispatching in November 2026",
        market_in_force(MARKET, "dispatching", date(2026, 11, 29)),
        InForce(
            Period(
                D("0.009888"), date(2026, 10, 1), date(2026, 12, 31), DISPATCHING_Q4
            ),
            False,
            Period(D("0.010501"), date(2026, 7, 1), date(2026, 9, 30), DISPATCHING_Q3),
        ),
    )
    check(
        "CDispD of October, in October",
        market_in_force(MARKET, "cdispd", date(2026, 10, 15)),
        InForce(OCT, False, SEP),
    )


def test_market_estimated() -> None:
    """ARERA publishes the CDispD after the month: the last one stands in."""
    check(
        "CDispD in November 2026",
        market_in_force(MARKET, "cdispd", date(2026, 11, 29)),
        InForce(OCT, True, SEP),
    )


def test_market_unknown() -> None:
    """A value never published, or no file at all."""
    check(
        "capacity not in the file",
        market_in_force(MARKET, "capacity", date(2026, 11, 29)),
        None,
    )
    check(
        "no file",
        market_in_force(None, "dispatching", date(2026, 11, 29)),
        None,
    )
    check(
        "a day before the first value",
        market_in_force(MARKET, "cdispd", date(2026, 8, 31)),
        None,
    )


def main() -> int:
    """Run every case and report."""
    for test in (
        test_regulated_in_force,
        test_regulated_yearly,
        test_regulated_from_archive,
        test_regulated_estimated,
        test_regulated_unknown,
        test_market_in_force,
        test_market_estimated,
        test_market_unknown,
    ):
        test()
    if _failures:
        print(f"\n{len(_failures)} check(s) failed")
        return 1
    print("\nAll checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
