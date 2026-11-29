# SPDX-License-Identifier: GPL-3.0-or-later
"""The bill of a month that ended. Run as a script: python3 tests/test_billing.py"""

import json
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

sys.path.insert(
    0, str(Path(__file__).parents[1] / "custom_components" / "electr_it_ha")
)

from engine.bands import Band
from engine.billing import ClosedMonth
from engine.calculator import Bill, Category, Line, Unit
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
    for closed in (
        ClosedMonth.billed(ENERGY, BILL),
        ClosedMonth.failed(ENERGY, "no PUN"),
    ):
        text = json.dumps(closed.to_dict())
        check(
            f"read back ({closed.problem or 'billed'})",
            ClosedMonth.from_dict(json.loads(text)),
            closed,
        )
    data = ClosedMonth.billed(ENERGY, BILL).to_dict()
    check("amounts as strings", data["sections"]["network"], "5.49")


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


def main() -> int:
    """Run every case and report."""
    for test in (
        test_billed,
        test_failed,
        test_round_trip,
        test_saved_by_older_versions,
    ):
        test()
    if _failures:
        print(f"\n{len(_failures)} check(s) failed")
        return 1
    print("\nAll checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
