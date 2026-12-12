# SPDX-License-Identifier: GPL-3.0-or-later
"""The contracts of a supply over time, and the billing periods they make.

Run as a script: python3 tests/test_timeline.py
"""

import sys
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

sys.path.insert(
    0, str(Path(__file__).parents[1] / "custom_components" / "electr_it_ha")
)

from engine.billing import Billing
from engine.contract import Contract
from engine.timeline import CHANGES, Timeline, TimelineError

D = Decimal
_failures: list[str] = []

OLD = Contract.from_dict(
    {
        "schema_version": 1,
        "supplier": "Old Energy",
        "offer_name": "Old Flex",
        "offer_code": "OLD_001",
        "price_type": "indexed",
        "time_bands": "f1_f2_f3",
        "index": {"name": "pun_index_gme", "period": "monthly", "coefficient": 1},
        "dispatching": {
            "mode": "cdispd",
            "fixed_value": None,
            "capacity_market": False,
        },
    }
)
NEW = Contract.from_dict(
    {
        "schema_version": 1,
        "supplier": "New Energy",
        "offer_name": "New Fixed",
        "offer_code": "NEW_001",
        "price_type": "fixed",
        "time_bands": "mono",
        "energy_price": {"f0": D("0.12")},
        "dispatching": {
            "mode": "included",
            "fixed_value": None,
            "capacity_market": False,
        },
    }
)
THIRD = Contract.from_dict({**NEW.to_dict(), "offer_code": "NEW_002"})

OLD_MARKET = {"pun_f1": "sensor.pun_f1", "pun_f2": "sensor.pun_f2", "pun_f3": 0.11}


def month(year: int, number: int) -> date:
    """The first day of a month."""
    return date(year, number, 1)


def change(
    start: str, contract: Contract, billing: str = "monthly", **market: object
) -> dict[str, Any]:
    """A change of contract as the configuration stores it."""
    return {
        "start": start,
        "contract": contract.to_dict(),
        "billing": billing,
        "market": dict(market),
    }


def data(*changes: dict[str, Any], billing: str | None = "monthly") -> dict[str, Any]:
    """The configuration of a supply, with the contract it started with."""
    stored: dict[str, Any] = {
        "contract": OLD.to_dict(),
        "market": dict(OLD_MARKET),
        "resident": True,
        "power_kw": 3,
        "meters": ["sensor.grid_import"],
    }
    if billing is not None:
        stored["billing"] = billing
    if changes:
        stored[CHANGES] = list(changes)
    return stored


def check(what: str, actual: object, expected: object) -> None:
    """Compare a value with the expected one."""
    ok = actual == expected
    print(f"{'PASS' if ok else 'FAIL'}  {what}: {actual}, expected {expected}")
    if not ok:
        _failures.append(what)


def raises(what: str, stored: dict[str, Any]) -> None:
    """Check that reading `stored` raises TimelineError."""
    try:
        Timeline.from_data(stored)
    except TimelineError as err:
        print(f"PASS  {what}: {err}")
    else:
        print(f"FAIL  {what}: no error raised")
        _failures.append(what)


def code(timeline: Timeline, first_day: date) -> str | None:
    """The offer code of the contract in force in a month."""
    return timeline.term_for(first_day).contract.offer_code


def test_no_changes() -> None:
    """A supply set up before contract changes existed has one contract."""
    timeline = Timeline.from_data(data())
    check("one contract", len(timeline.terms), 1)
    term = timeline.terms[0]
    check("start unknown", term.start, None)
    check("contract", term.contract, OLD)
    check("market sources", dict(term.market), OLD_MARKET)
    check("billing", term.billing, Billing.MONTHLY)
    check("in force in 2020", code(timeline, month(2020, 1)), "OLD_001")
    check("in force in 2030", code(timeline, month(2030, 12)), "OLD_001")
    check("no change to come", timeline.next_change(date(2026, 12, 12)), None)
    check("nothing to save", timeline.changes_data(), [])


def test_billing() -> None:
    """Billing as v0.1.0 left it, or unknown, means monthly."""
    check(
        "missing",
        Timeline.from_data(data(billing=None)).terms[0].billing,
        Billing.MONTHLY,
    )
    check(
        "unknown",
        Timeline.from_data(data(billing="weekly")).terms[0].billing,
        Billing.MONTHLY,
    )
    check(
        "bimonthly",
        Timeline.from_data(data(billing="bimonthly_feb_mar")).terms[0].billing,
        Billing.BIMONTHLY_FEB_MAR,
    )
    timeline = Timeline.from_data(data(change("2027-01-01", NEW, "weekly")))
    check("unknown in a change", timeline.terms[1].billing, Billing.MONTHLY)


def test_term_for() -> None:
    """Each month takes the last contract that started by then."""
    timeline = Timeline.from_data(
        data(
            change("2027-01-01", NEW),
            change("2027-04-01", THIRD, "bimonthly_jan_feb"),
        )
    )
    check("three contracts", len(timeline.terms), 3)
    check(
        "starts",
        [t.start for t in timeline.terms],
        [None, month(2027, 1), month(2027, 4)],
    )
    # The month that ended still waits for its CDispD after the change: it
    # keeps the contract it was consumed under.
    check("November 2026", code(timeline, month(2026, 11)), "OLD_001")
    check("December 2026", code(timeline, month(2026, 12)), "OLD_001")
    check("January 2027", code(timeline, month(2027, 1)), "NEW_001")
    check("March 2027", code(timeline, month(2027, 3)), "NEW_001")
    check("April 2027", code(timeline, month(2027, 4)), "NEW_002")
    check("any day of a month", code(timeline, date(2027, 1, 31)), "NEW_001")
    check("market of the start", dict(timeline.terms[0].market), OLD_MARKET)
    check("market of a change", dict(timeline.terms[1].market), {})


def test_next_change() -> None:
    """The change still to come, until its first day."""
    timeline = Timeline.from_data(data(change("2027-01-01", NEW, pun_f0=0.1)))
    upcoming = timeline.next_change(date(2026, 12, 12))
    check("before", None if upcoming is None else upcoming.start, month(2027, 1))
    check("before, contract", None if upcoming is None else upcoming.contract, NEW)
    check("last day before", timeline.next_change(date(2026, 12, 31)) is not None, True)
    check("on the day it starts", timeline.next_change(date(2027, 1, 1)), None)
    check("after", timeline.next_change(date(2027, 3, 1)), None)


def test_round_trip() -> None:
    """The changes are saved as they were read, in order."""
    stored = [
        change("2027-01-01", NEW, "bimonthly_feb_mar", pun_f0="sensor.pun"),
        change("2027-06-01", THIRD),
    ]
    timeline = Timeline.from_data(data(*stored))
    check("saved as read", timeline.changes_data(), stored)
    again = Timeline.from_data(data(*timeline.changes_data()))
    check("read back", again, timeline)


def test_invalid() -> None:
    """Changes only the config flow could have written wrong."""
    raises("not the first of a month", data(change("2027-01-15", NEW)))
    raises("not a date", data(change("January", NEW)))
    raises("no start", data({"contract": NEW.to_dict(), "market": {}}))
    raises(
        "out of order",
        data(change("2027-04-01", NEW), change("2027-01-01", THIRD)),
    )
    raises(
        "same start twice",
        data(change("2027-01-01", NEW), change("2027-01-01", THIRD)),
    )
    raises(
        "invalid contract",
        data({"start": "2027-01-01", "contract": {"supplier": "X"}, "market": {}}),
    )
    raises("not a list", data() | {CHANGES: {"start": "2027-01-01"}})


def test_periods() -> None:
    """A change of contract closes the billing period of the old one."""
    timeline = Timeline.from_data(
        data(change("2027-02-01", NEW, "monthly"), billing="bimonthly_jan_feb")
    )
    check(
        "pair before the change",
        timeline.period(month(2026, 11)),
        (month(2026, 11), month(2026, 12)),
    )
    # January and February were a pair: the old contract ends with January.
    check("pair cut by the change", timeline.period(month(2027, 1)), (month(2027, 1),))
    check(
        "first month of the new one", timeline.period(month(2027, 2)), (month(2027, 2),)
    )
    check(
        "previous of the new one",
        timeline.previous_period(month(2027, 2)),
        (month(2027, 1),),
    )
    check(
        "previous of the cut pair",
        timeline.previous_period(month(2027, 1)),
        (month(2026, 11), month(2026, 12)),
    )

    timeline = Timeline.from_data(
        data(
            change("2027-03-01", NEW, "bimonthly_feb_mar"), billing="bimonthly_jan_feb"
        )
    )
    check(
        "last pair of the old one",
        timeline.period(month(2027, 2)),
        (month(2027, 1), month(2027, 2)),
    )
    # The new contract pairs February with March, but February is not its own.
    check(
        "new pair cut at the start", timeline.period(month(2027, 3)), (month(2027, 3),)
    )
    check(
        "first whole pair",
        timeline.period(month(2027, 4)),
        (month(2027, 4), month(2027, 5)),
    )
    check(
        "previous across the change",
        timeline.previous_period(month(2027, 3)),
        (month(2027, 1), month(2027, 2)),
    )
    check(
        "previous within the new one",
        timeline.previous_period(month(2027, 4)),
        (month(2027, 3),),
    )

    monthly = Timeline.from_data(data())
    check("monthly", monthly.period(month(2026, 12)), (month(2026, 12),))
    check(
        "monthly previous", monthly.previous_period(month(2027, 1)), (month(2026, 12),)
    )


def main() -> int:
    """Run every case and report."""
    for test in (
        test_no_changes,
        test_billing,
        test_term_for,
        test_next_change,
        test_round_trip,
        test_invalid,
        test_periods,
    ):
        test()
    if _failures:
        print(f"\n{len(_failures)} check(s) failed")
        return 1
    print("\nAll checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
