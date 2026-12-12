# SPDX-License-Identifier: GPL-3.0-or-later
"""The bill of a month that ended, and of a billing period of one or two months.

Run as a script: python3 tests/test_billing.py
"""

import json
import math
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

sys.path.insert(
    0, str(Path(__file__).parents[1] / "custom_components" / "electr_it_ha")
)

from engine.bands import Band
from engine.billing import (
    DEFAULT_KEEP_MONTHS,
    MAX_KEEP_MONTHS,
    MIN_KEEP_MONTHS,
    Billing,
    ClosedMonth,
    ContractRef,
    PeriodBill,
    keep_months,
    period_bill,
    period_of,
    plain_number,
    previous_period,
    remember,
    report,
    select_months,
    trimmed,
)
from engine.calculator import Bill, Category, Line, Unit
from engine.contract import Contract
from engine.counters import MonthEnergy

D = Decimal
_failures: list[str] = []

OCTOBER = date(2026, 10, 1)
ENERGY = MonthEnergy(OCTOBER, {Band.F1: D("100.5"), Band.F2: D(80), Band.F3: D(120)})


def check(what: str, actual: object, expected: object) -> None:
    """Compare a value with the expected one."""
    ok = actual == expected
    print(f"{'PASS' if ok else 'FAIL'}  {what}: {actual}, expected {expected}")
    if not ok:
        _failures.append(what)


def line(code: str, category: Category, amount: str, vat: str) -> Line:
    """A line of October 2026; only amount, VAT and category matter here."""
    return Line(
        code,
        category,
        OCTOBER,
        date(2026, 10, 31),
        D(1),
        Unit.MONTH,
        D(amount),
        D(amount),
        D(vat),
    )


BILL = Bill(
    (
        line("index_f1", Category.SALE_ENERGY, "12.34", "1.23"),
        line("cdispd", Category.SALE_ENERGY, "5.00", "0.50"),
        line("fixed_fee", Category.SALE_FIXED, "7.50", "0.75"),
        line("network_fixed", Category.NETWORK, "1.92", "0.19"),
        line("network_energy", Category.NETWORK, "3.57", "0.36"),
        line("asos", Category.SYSTEM_CHARGES, "9.45", "0.95"),
        line("excise", Category.EXCISE, "2.27", "0.23"),
    )
)


def test_billed() -> None:
    """A billed month keeps the totals and the subtotal of every section."""
    closed = ClosedMonth.billed(ENERGY, BILL)
    check("taxable", closed.taxable, D("42.05"))
    check("vat", closed.vat, D("4.21"))
    check("total", closed.total, D("46.26"))
    check("no problem", closed.problem, None)
    check("every section", set(closed.sections), set(Category))
    check("sale energy", closed.sections[Category.SALE_ENERGY], D("17.34"))
    check("sale fixed", closed.sections[Category.SALE_FIXED], D("7.50"))
    check("network", closed.sections[Category.NETWORK], D("5.49"))
    check("system charges", closed.sections[Category.SYSTEM_CHARGES], D("9.45"))
    check("excise", closed.sections[Category.EXCISE], D("2.27"))
    check(
        "sections add up to the taxable amount",
        sum(closed.sections.values(), D(0)),
        closed.taxable,
    )
    check("section()", closed.section(Category.NETWORK), D("5.49"))
    check("every line", closed.lines, BILL.lines)
    check("no warnings", closed.warnings, ())
    check("contract not given", closed.contract, None)
    check("market values not given", closed.market, None)


CONTRACT = Contract.from_dict(
    {
        "schema_version": 1,
        "supplier": "Enel Energia",
        "offer_name": "Flex",
        "offer_code": "ENEL_FLEX_01",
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
MARKET = {
    "pun_f1": D("0.123456"),
    "pun_f2": D("0.111"),
    "pun_f3": D("0.098765"),
    "cdispd": D("0.0123"),
}
WARNED = Bill(BILL.lines, ("discounts are not applied: Welcome",))


def detailed() -> ClosedMonth:
    """A month billed with its contract, market values and warnings."""
    return ClosedMonth.billed(ENERGY, WARNED, ContractRef.of(CONTRACT), MARKET)


def test_details() -> None:
    """A billed month keeps how it was billed: contract, values, lines."""
    closed = detailed()
    check("supplier", closed.contract.supplier, "Enel Energia")
    check("offer code", closed.contract.offer_code, "ENEL_FLEX_01")
    check("offer name", closed.contract.offer_name, "Flex")
    check("market values", dict(closed.market), MARKET)
    check("lines", closed.lines, BILL.lines)
    check("warnings", closed.warnings, ("discounts are not applied: Welcome",))
    check("totals unchanged", closed.total, D("46.26"))
    bare = ContractRef.of(
        Contract.from_dict(
            {**CONTRACT.to_dict(), "offer_code": None, "offer_name": None}
        )
    )
    check(
        "a contract pasted without code",
        (bare.supplier, bare.offer_code, bare.offer_name),
        ("Enel Energia", None, None),
    )
    failed = ClosedMonth.failed(ENERGY, "no PUN", ContractRef.of(CONTRACT))
    check(
        "a month that failed keeps its contract",
        failed.contract,
        ContractRef.of(CONTRACT),
    )
    check("a month that failed has no lines", failed.lines, None)


def test_failed() -> None:
    """A month that could not be billed says why and has no figures."""
    closed = ClosedMonth.failed(ENERGY, "no value for vat_rate on 2026-10-01")
    check("taxable", closed.taxable, None)
    check("vat", closed.vat, None)
    check("total", closed.total, None)
    check("sections", closed.sections, None)
    check("section()", closed.section(Category.NETWORK), None)
    check("problem", closed.problem, "no value for vat_rate on 2026-10-01")


def test_round_trip() -> None:
    """Saved to disk as JSON and read back, nothing changes."""
    for what, closed in (
        ("billed", ClosedMonth.billed(ENERGY, BILL)),
        ("failed", ClosedMonth.failed(ENERGY, "no PUN")),
        ("detailed", detailed()),
        (
            "failed with contract",
            ClosedMonth.failed(ENERGY, "no PUN", ContractRef.of(CONTRACT)),
        ),
    ):
        text = json.dumps(closed.to_dict())
        check(f"read back ({what})", ClosedMonth.from_dict(json.loads(text)), closed)
    data = detailed().to_dict()
    check("amounts as strings", data["sections"]["network"], "5.49")
    check("market values as strings", data["market"]["pun_f1"], "0.123456")
    check(
        "a line as saved",
        data["lines"][0],
        {
            "code": "index_f1",
            "category": "sale_energy",
            "start": "2026-10-01",
            "end": "2026-10-31",
            "quantity": "1",
            "unit": "month",
            "unit_price": "12.34",
            "amount": "12.34",
            "vat": "1.23",
        },
    )
    check(
        "contract as saved",
        data["contract"],
        {
            "supplier": "Enel Energia",
            "offer_code": "ENEL_FLEX_01",
            "offer_name": "Flex",
        },
    )


def test_saved_by_older_versions() -> None:
    """A month saved by v0.1.0 has no sections: totals stay, sections are unknown."""
    old = {
        "energy": ENERGY.to_dict(),
        "taxable": "42.05",
        "vat": "4.21",
        "problem": None,
    }
    closed = ClosedMonth.from_dict(old)
    check("total kept", closed.total, D("46.26"))
    check("sections unknown", closed.sections, None)
    check("section() unknown", closed.section(Category.EXCISE), None)
    check("energy kept", closed.energy, ENERGY)
    newer = {**ClosedMonth.billed(ENERGY, BILL).to_dict()}
    newer["sections"] = {**newer["sections"], "a_later_section": "1.00"}
    check(
        "a section of a later version is ignored",
        ClosedMonth.from_dict(newer),
        ClosedMonth.billed(ENERGY, BILL),
    )
    # v0.2.0 to v0.4.0 saved the sections, not the lines nor how they billed.
    v040 = {
        key: value
        for key, value in detailed().to_dict().items()
        if key in ("energy", "taxable", "vat", "sections", "problem")
    }
    closed = ClosedMonth.from_dict(v040)
    check("v0.4.0: sections kept", closed.section(Category.NETWORK), D("5.49"))
    check("v0.4.0: lines unknown", closed.lines, None)
    check("v0.4.0: contract unknown", closed.contract, None)
    check("v0.4.0: market values unknown", closed.market, None)
    check("v0.4.0: no warnings", closed.warnings, ())
    later = detailed().to_dict()
    later["lines"] = [*later["lines"], {**later["lines"][0], "category": "later"}]
    check(
        "a line of a later version: lines unknown, totals kept",
        (ClosedMonth.from_dict(later).lines, ClosedMonth.from_dict(later).total),
        (None, D("46.26")),
    )


def month(year: int, number: int) -> date:
    """The first day of a month."""
    return date(year, number, 1)


def billed(first: date) -> ClosedMonth:
    """A month billed with BILL: taxable 42.05, VAT 4.21."""
    return ClosedMonth.billed(MonthEnergy.empty(first), BILL)


def test_periods() -> None:
    """The months billed together, and the period before."""
    nov, dec = month(2026, 11), month(2026, 12)
    jan, feb, mar = month(2027, 1), month(2027, 2), month(2027, 3)
    sep, oct_ = month(2026, 9), month(2026, 10)

    monthly = Billing.MONTHLY
    check("monthly: one month", period_of(monthly, nov), (nov,))
    check("monthly: the month before", previous_period(monthly, jan), (dec,))

    odd = Billing.BIMONTHLY_JAN_FEB
    check("Jan-Feb pairs: November", period_of(odd, nov), (nov, dec))
    check("Jan-Feb pairs: December", period_of(odd, dec), (nov, dec))
    check("Jan-Feb pairs: January", period_of(odd, jan), (jan, feb))
    check("Jan-Feb pairs: before December", previous_period(odd, dec), (sep, oct_))
    check("Jan-Feb pairs: before January", previous_period(odd, jan), (nov, dec))

    even = Billing.BIMONTHLY_FEB_MAR
    check("Feb-Mar pairs: December", period_of(even, dec), (dec, jan))
    check("Feb-Mar pairs: January", period_of(even, jan), (dec, jan))
    check("Feb-Mar pairs: February", period_of(even, feb), (feb, mar))
    check("Feb-Mar pairs: before January", previous_period(even, jan), (oct_, nov))
    check("Feb-Mar pairs: before February", previous_period(even, feb), (dec, jan))

    check(
        "values as stored",
        [b.value for b in Billing],
        ["monthly", "bimonthly_jan_feb", "bimonthly_feb_mar"],
    )


def test_period_bill() -> None:
    """A period is the sum of its months, when all of them are billed."""
    nov, dec = month(2026, 11), month(2026, 12)
    both = period_bill((nov, dec), [billed(dec), billed(nov), billed(month(2026, 10))])
    check("months", both.months, (nov, dec))
    check("start", both.start, nov)
    check("taxable", both.taxable, D("84.10"))
    check("vat", both.vat, D("8.42"))
    check("total", both.total, D("92.52"))
    check("network", both.section(Category.NETWORK), D("10.98"))
    check("nothing missing", both.missing, ())
    check("no problem", both.problem, None)

    waiting = period_bill((nov, dec), [billed(nov)])
    check("a month not billed yet: no total", waiting.total, None)
    check("a month not billed yet: which", waiting.missing, (dec,))
    check(
        "a month not billed yet: no sections", waiting.section(Category.NETWORK), None
    )

    failed = period_bill(
        (nov, dec), [billed(nov), ClosedMonth.failed(MonthEnergy.empty(dec), "no PUN")]
    )
    check("a month that failed: no total", failed.total, None)
    check("a month that failed: why", failed.problem, "no PUN")
    check("a month that failed: not missing", failed.missing, ())

    old = ClosedMonth(MonthEnergy.empty(nov), D("42.05"), D("4.21"))
    partial = period_bill((nov, dec), [old, billed(dec)])
    check("a month of v0.1.0: total kept", partial.total, D("92.52"))
    check("a month of v0.1.0: sections unknown", partial.sections, None)

    running = period_bill((nov, dec), [billed(nov)], until=nov)
    check("the running period: months still to come", running.months, (nov, dec))
    check("the running period: not missing", running.missing, ())
    check("the running period: total so far", running.total, billed(nov).total)
    second = period_bill((nov, dec), [billed(dec)], until=dec)
    check("the running period: the month before is missing", second.missing, (nov,))

    one = period_bill((nov,), [billed(nov)])
    check("one month is that month", one.total, billed(nov).total)
    check("a period bill", isinstance(one, PeriodBill), True)


def months_from(first: date, count: int) -> list[date]:
    """`count` consecutive months starting from `first`."""
    return [
        date(
            first.year + (first.month - 1 + n) // 12, (first.month - 1 + n) % 12 + 1, 1
        )
        for n in range(count)
    ]


def test_remember() -> None:
    """The months billed are kept, one bill per month, up to `keep` months."""
    history: tuple[ClosedMonth, ...] = ()
    for number in (8, 9, 10, 11):
        history = remember(history, billed(month(2026, number)), keep=3)
    check("three kept", [c.energy.month.month for c in history], [9, 10, 11])
    again = ClosedMonth.failed(MonthEnergy.empty(month(2026, 10)), "redone")
    history = remember(history, again, keep=3)
    check(
        "a month billed again replaces it",
        [c.problem for c in history],
        [None, "redone", None],
    )
    history = remember((), billed(month(2026, 11)))
    history = remember(history, billed(month(2026, 9)))
    check("kept in month order", [c.energy.month.month for c in history], [9, 11])

    history = ()
    for first in months_from(month(2025, 1), 30):
        history = remember(history, billed(first))
    check("two years by default", len(history), 24)
    check("the oldest of two years", history[0].energy.month, month(2025, 7))
    check("the newest", history[-1].energy.month, month(2027, 6))

    # Calendar months, not bills: a month the supply was not billed counts.
    gap = (billed(month(2025, 1)),)
    check(
        "a year back is out of 12 months",
        [c.energy.month for c in remember(gap, billed(month(2026, 1)), keep=12)],
        [month(2026, 1)],
    )
    check(
        "a year back is in 13 months",
        [c.energy.month for c in remember(gap, billed(month(2026, 1)), keep=13)],
        [month(2025, 1), month(2026, 1)],
    )
    check(
        "an older month billed late does not push out newer ones",
        [
            c.energy.month
            for c in remember(
                (billed(month(2026, 6)),), billed(month(2025, 1)), keep=12
            )
        ],
        [month(2026, 6)],
    )


def test_trimmed() -> None:
    """Fewer months chosen: the oldest go, counted from the newest kept."""
    history: tuple[ClosedMonth, ...] = ()
    for first in months_from(month(2025, 1), 24):
        history = remember(history, billed(first))
    shorter = trimmed(history, 12)
    check("twelve left", len(shorter), 12)
    check("the oldest left", shorter[0].energy.month, month(2026, 1))
    check("the newest left", shorter[-1].energy.month, month(2026, 12))
    check("more months than kept: unchanged", trimmed(history, 36), history)
    check("nothing kept", trimmed((), 12), ())


def test_keep_months() -> None:
    """How many months to keep, as the configuration stores it."""
    check(
        "limits", (MIN_KEEP_MONTHS, DEFAULT_KEEP_MONTHS, MAX_KEEP_MONTHS), (12, 24, 120)
    )
    check("not set: two years", keep_months(None), 24)
    check("not a number: two years", keep_months("many"), 24)
    check("a number", keep_months(36), 36)
    check("as the number selector stores it", keep_months(36.0), 36)
    check("less than a year", keep_months(6), 12)
    check("a year", keep_months(12), 12)
    check("ten years", keep_months(120), 120)
    check("more than ten years", keep_months(500), 120)


def test_report() -> None:
    """A month as the get_bills action returns it: plain numbers, JSON-ready."""
    data = report(detailed())
    lines = data.pop("lines")
    check(
        "a month billed",
        data,
        {
            "month": "2026-10",
            "status": "billed",
            "problem": None,
            "supplier": "Enel Energia",
            "offer_name": "Flex",
            "offer_code": "ENEL_FLEX_01",
            "energy": {"total": 300.5, "f1": 100.5, "f2": 80.0, "f3": 120.0},
            "taxable": 42.05,
            "vat": 4.21,
            "total": 46.26,
            "sections": {
                "sale_energy": 17.34,
                "sale_fixed": 7.5,
                "network": 5.49,
                "system_charges": 9.45,
                "excise": 2.27,
            },
            "market": {
                "pun_f1": 0.123456,
                "pun_f2": 0.111,
                "pun_f3": 0.098765,
                "cdispd": 0.0123,
            },
            "warnings": ["discounts are not applied: Welcome"],
        },
    )
    check("every line", len(lines), 7)
    check(
        "a line",
        lines[0],
        {
            "code": "index_f1",
            "category": "sale_energy",
            "start": "2026-10-01",
            "end": "2026-10-31",
            "quantity": 1.0,
            "unit": "month",
            "unit_price": 12.34,
            "amount": 12.34,
            "vat": 1.23,
        },
    )
    check("JSON-ready", json.loads(json.dumps(report(detailed()))), report(detailed()))
    check("the running month", report(detailed(), running=True)["status"], "running")

    failed = report(ClosedMonth.failed(ENERGY, "no PUN", ContractRef.of(CONTRACT)))
    check(
        "a month that failed",
        {key: failed[key] for key in ("status", "problem", "offer_code", "total")},
        {
            "status": "failed",
            "problem": "no PUN",
            "offer_code": "ENEL_FLEX_01",
            "total": None,
        },
    )
    check(
        "a month that failed: no detail",
        (failed["sections"], failed["market"], failed["lines"]),
        (None, None, None),
    )
    check("a month that failed: its energy", failed["energy"]["total"], 300.5)

    old = report(ClosedMonth.billed(ENERGY, BILL))
    check(
        "a month of v0.4.0: how it was billed is unknown",
        (old["supplier"], old["offer_code"], old["market"], old["warnings"]),
        (None, None, None, []),
    )
    old_saved = {
        key: value
        for key, value in detailed().to_dict().items()
        if key in ("energy", "taxable", "vat", "sections", "problem")
    }
    check(
        "a month of v0.4.0: no lines, totals kept",
        (
            report(ClosedMonth.from_dict(old_saved))["lines"],
            report(ClosedMonth.from_dict(old_saved))["total"],
        ),
        (None, 46.26),
    )


def test_plain_number() -> None:
    """Rounded for display, never a zero with a minus sign."""
    check("rounded", plain_number(D("0.1234567"), 6), 0.123457)
    check("negative", plain_number(D("-1.005"), 2), -1.0)
    check("unknown", plain_number(None, 2), None)
    for what, value in (
        ("zero kWh at a negative price", D(0) * D(-1)),
        ("a negative amount rounded to zero", D("-0.001")),
    ):
        number = plain_number(value, 2)
        check(f"{what}: zero", number, 0.0)
        check(f"{what}: no minus sign", math.copysign(1, number or 0.0), 1.0)
    negative = Line(
        "index_f3",
        Category.SALE_ENERGY,
        OCTOBER,
        date(2026, 10, 31),
        D(0),
        Unit.KWH,
        D(-1),
        D("-0.00"),
        D("-0.00"),
    )
    lines = report(ClosedMonth.billed(ENERGY, Bill((negative,))))["lines"]
    check(
        "a line of 0 kWh at a negative price",
        json.dumps({key: lines[0][key] for key in ("unit_price", "amount", "vat")}),
        '{"unit_price": -1.0, "amount": 0.0, "vat": 0.0}',
    )


def test_select_months() -> None:
    """The months asked for, by any day of the first and of the last."""
    bills = tuple(billed(month(2026, number)) for number in (8, 9, 10, 11))

    def months(*args: date | None) -> list[int]:
        return [bill.energy.month.month for bill in select_months(bills, *args)]

    check("all", months(), [8, 9, 10, 11])
    check("from", months(date(2026, 9, 15)), [9, 10, 11])
    check("to", months(None, date(2026, 9, 3)), [8, 9])
    check("from and to", months(date(2026, 9, 30), date(2026, 10, 1)), [9, 10])
    check("one month", months(date(2026, 10, 7), date(2026, 10, 20)), [10])
    check("none", months(date(2027, 1, 1)), [])
    check("the wrong way round", months(date(2026, 11, 1), date(2026, 8, 1)), [])


def main() -> int:
    """Run every case and report."""
    for test in (
        test_billed,
        test_details,
        test_failed,
        test_round_trip,
        test_saved_by_older_versions,
        test_periods,
        test_period_bill,
        test_remember,
        test_trimmed,
        test_keep_months,
        test_report,
        test_plain_number,
        test_select_months,
    ):
        test()
    if _failures:
        print(f"\n{len(_failures)} check(s) failed")
        return 1
    print("\nAll checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
