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
from engine.timeline import (
    CHANGES,
    Term,
    Timeline,
    TimelineError,
    earliest_start,
    month_choices,
    month_label,
)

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


def term(start: date | None, contract: Contract, billing: str = "monthly") -> Term:
    """A contract with no market sources, as the config flow builds it."""
    return Term(start, contract, Billing(billing), {})


def test_earliest_start() -> None:
    """A change may not reach back into a month already billed."""
    check("the running month", earliest_start(month(2026, 12), None), month(2026, 12))
    check(
        "the month that waits for its values",
        earliest_start(month(2026, 12), month(2026, 11)),
        month(2026, 11),
    )


def test_with_change() -> None:
    """Scheduling a change replaces the one still to come, if any."""
    today = date(2026, 12, 12)
    timeline = Timeline.from_data(data())
    one = timeline.with_change(term(month(2027, 1), NEW), today)
    check("added", [t.start for t in one.terms], [None, month(2027, 1)])
    other = one.with_change(term(month(2027, 2), THIRD), today)
    check(
        "the change to come is replaced",
        [(t.start, t.contract.offer_code) for t in other.terms],
        [(None, "OLD_001"), (month(2027, 2), "NEW_002")],
    )
    earlier = one.with_change(term(month(2026, 12), THIRD), today)
    check(
        "a change already in force today",
        [(t.start, t.contract.offer_code) for t in earlier.terms],
        [(None, "OLD_001"), (month(2026, 12), "NEW_002")],
    )
    past = Timeline.from_data(data(change("2026-10-01", NEW)))
    kept = past.with_change(term(month(2027, 1), THIRD), today)
    check(
        "the changes of the past are kept",
        [t.start for t in kept.terms],
        [None, month(2026, 10), month(2027, 1)],
    )
    try:
        past.with_change(term(month(2026, 9), THIRD), today)
    except TimelineError as err:
        print(f"PASS  not before the contract in force: {err}")
    else:
        print("FAIL  not before the contract in force: no error raised")
        _failures.append("not before the contract in force")
    try:
        timeline.with_change(term(date(2027, 1, 15), NEW), today)
    except TimelineError as err:
        print(f"PASS  not the first of a month: {err}")
    else:
        print("FAIL  not the first of a month: no error raised")
        _failures.append("not the first of a month")


def test_without_change() -> None:
    """Cancelling removes the change still to come, and nothing else."""
    today = date(2026, 12, 12)
    timeline = Timeline.from_data(
        data(change("2026-10-01", NEW), change("2027-01-01", THIRD))
    )
    cancelled = timeline.without_change(today)
    check("cancelled", [t.start for t in cancelled.terms], [None, month(2026, 10)])
    check("nothing to cancel", cancelled.without_change(today), cancelled)


def test_corrected() -> None:
    """A correction changes the contract in force today, from its own start."""
    today = date(2026, 12, 12)
    timeline = Timeline.from_data(
        data(change("2026-10-01", NEW), change("2027-01-01", THIRD))
    )
    fixed = timeline.corrected(
        today, Term(None, THIRD, Billing.BIMONTHLY_JAN_FEB, {"pun_f0": 0.1})
    )
    check(
        "the contract in force is replaced, keeping its start",
        [(t.start, t.contract.offer_code, t.billing.value) for t in fixed.terms],
        [
            (None, "OLD_001", "monthly"),
            (month(2026, 10), "NEW_002", "bimonthly_jan_feb"),
            (month(2027, 1), "NEW_002", "monthly"),
        ],
    )
    first = Timeline.from_data(data()).corrected(today, term(None, NEW))
    check("the contract the supply started with", first.terms[0].contract, NEW)


def test_to_data() -> None:
    """The timeline goes back into the configuration, the rest untouched."""
    stored = data(change("2026-10-01", NEW))
    timeline = Timeline.from_data(stored).corrected(
        date(2026, 9, 1), Term(None, THIRD, Billing.BIMONTHLY_FEB_MAR, {"pun_f0": 0.2})
    )
    written = timeline.to_data(stored | {"keep_months": 36})
    check("the contract it started with", written["contract"], THIRD.to_dict())
    check("its billing", written["billing"], "bimonthly_feb_mar")
    check("its market sources", written["market"], {"pun_f0": 0.2})
    check("the changes", written[CHANGES], [change("2026-10-01", NEW)])
    check(
        "the rest untouched",
        {k: written[k] for k in ("resident", "power_kw", "meters", "keep_months")},
        {
            "resident": True,
            "power_kw": 3,
            "meters": ["sensor.grid_import"],
            "keep_months": 36,
        },
    )
    check(
        "no changes: no key",
        CHANGES in Timeline.from_data(data()).to_data(data()),
        False,
    )
    check("read back", Timeline.from_data(written), timeline)


def test_month_choices() -> None:
    """The months a change may start from, as the menu lists them."""
    months = month_choices(month(2026, 11))
    check("thirteen months", len(months), 13)
    check("from the first allowed", months[0], month(2026, 11))
    check("to a year later", months[-1], month(2027, 11))
    check("across the year", months[1:3], [month(2026, 12), month(2027, 1)])
    check(
        "the month of a change already scheduled, further on",
        month_choices(month(2026, 12), month(2028, 3))[-1],
        month(2028, 3),
    )
    check(
        "... once only when it is in the list",
        len(month_choices(month(2026, 12), month(2027, 1))),
        13,
    )
    check(
        "... not before the first allowed",
        month_choices(month(2026, 12), month(2026, 10))[0],
        month(2026, 12),
    )


def test_month_label() -> None:
    """The months by name, in Italian or in English."""
    check("Italian", month_label(month(2027, 1), "it"), "gennaio 2027")
    check("Italian, regional", month_label(month(2026, 12), "it-IT"), "dicembre 2026")
    check("English", month_label(month(2027, 1), "en"), "January 2027")
    check("any other language", month_label(month(2027, 8), "de"), "August 2027")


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
        test_earliest_start,
        test_with_change,
        test_without_change,
        test_corrected,
        test_to_data,
        test_month_choices,
        test_month_label,
    ):
        test()
    if _failures:
        print(f"\n{len(_failures)} check(s) failed")
        return 1
    print("\nAll checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
