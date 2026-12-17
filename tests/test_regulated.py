# SPDX-License-Identifier: GPL-3.0-or-later
"""The built-in table of regulated values. Run as a script:

    python3 tests/test_regulated.py

The table is data, engine/regulated_builtin.json, written by hand. A value
left as null is not known yet: it gives no rate, and the integration takes
that component from the downloaded archive, or from the last value known. A
period with a value needs its source. Every value written must also be
plausible, with the same bounds the ARERA updater applies to what it reads,
so that a figure typed in the wrong unit fails here instead of in a bill.
"""

import json
import sys
import tempfile
from collections.abc import Callable
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parents[1] / "tools"))

import update_arera_regulated as arera

from engine.regulated import (
    BUILTIN_FILE,
    BuiltinTableError,
    Component,
    RegulatedDataError,
    load_table,
    rate,
    read_builtin,
)

D = Decimal
C = Component
_failures: list[str] = []

# Taxes are not in ARERA's tables: their bounds are set here.
TAX_BOUNDS: dict[Component, tuple[Decimal, Decimal]] = {
    C.EXCISE_EUR_KWH: (D(0), D("0.1")),
    C.VAT_RATE: (D(0), D("0.25")),
}
TAXES = frozenset(TAX_BOUNDS)
QUARTERLY = frozenset(Component) - TAXES
SMT_2026 = (
    "ARERA, 'Condizioni economiche per i clienti del Servizio di maggior tutela', "
    "E2026-smt.xlsx, sheets gen-mar / apr-giu / lug-set / ott-dic 2026"
)
TAX_2026 = "Testo Unico Accise, household use; VAT 10% household supply"


def check(what: str, actual: object, expected: object) -> None:
    """Compare a value with the expected one."""
    ok = actual == expected
    print(f"{'PASS' if ok else 'FAIL'}  {what}: {actual}, expected {expected}")
    if not ok:
        _failures.append(what)


def raises(what: str, call: Callable[[], object], fragment: str) -> None:
    """Check that a call raises BuiltinTableError naming `fragment`."""
    try:
        call()
    except BuiltinTableError as err:
        check(what, fragment in str(err), True)
        return
    check(what, "no error", f"an error naming '{fragment}'")


def period(values: dict[str, Any], source: str | None = "a source") -> dict[str, Any]:
    """A period of the first quarter of 2030."""
    return {
        "from": "2030-01-01",
        "to": "2030-03-31",
        "source": source,
        "values": values,
    }


def table(*periods: dict[str, Any]) -> dict[str, Any]:
    """A file holding `periods`."""
    return {"schema_version": 1, "note": "a note", "periods": list(periods)}


def test_shipped_2026() -> None:
    """The shipped file holds every value of 2026, as the code table did."""
    rates = read_builtin()
    check("66 values", len(rates), 66)
    known = [item for item in rates if item.valid_from.year == 2026]
    check("all of them in 2026", len(known), 66)
    for component in Component:
        days = sum(
            (item.valid_to - item.valid_from).days + 1
            for item in rates
            if item.component is component
        )
        check(f"{component} covers 2026", days, 365)
    check(
        "ASOS in Q3",
        rate(C.ASOS_EUR_KWH, date(2026, 8, 1), rates),
        D("0.031515"),
    )
    check(
        "the value as written",
        str(rate(C.NETWORK_ENERGY_EUR_KWH, date(2026, 1, 1), rates)),
        "0.011900",
    )
    check("VAT", rate(C.VAT_RATE, date(2026, 5, 1), rates), D("0.10"))
    check(
        "the sources",
        {item.source for item in rates},
        {SMT_2026, TAX_2026},
    )
    check(
        "ordered by component, then by date",
        list(rates),
        sorted(
            rates,
            key=lambda item: (list(Component).index(item.component), item.valid_from),
        ),
    )


def test_shipped_2027() -> None:
    """2027 is there to be filled in, and gives no value yet."""
    data = json.loads(BUILTIN_FILE.read_text(encoding="utf-8"))
    empty = [
        item
        for item in data["periods"]
        if item["from"].startswith("2027")
        and item["source"] is None
        and all(value is None for value in item["values"].values())
    ]
    quarters = [
        (item["from"], item["to"])
        for item in empty
        if set(item["values"]) == set(QUARTERLY)
    ]
    check(
        "four quarters of 2027, every quarterly component null",
        quarters,
        [
            ("2027-01-01", "2027-03-31"),
            ("2027-04-01", "2027-06-30"),
            ("2027-07-01", "2027-09-30"),
            ("2027-10-01", "2027-12-31"),
        ],
    )
    yearly = [
        (item["from"], item["to"]) for item in empty if set(item["values"]) == TAXES
    ]
    check("the taxes of 2027, null", yearly, [("2027-01-01", "2027-12-31")])
    rates = read_builtin()
    try:
        rate(C.ASOS_EUR_KWH, date(2027, 1, 1), rates)
        found = "a value"
    except RegulatedDataError:
        found = "no value"
    check("no value in 2027 yet", found, "no value")


def test_plausible() -> None:
    """Every value written lies within the bounds of the ARERA updater."""
    for item in read_builtin():
        low, high = {**arera.BOUNDS, **TAX_BOUNDS}[item.component]
        check(
            f"{item.component} from {item.valid_from} is plausible",
            low <= item.value <= high,
            True,
        )


def test_nulls() -> None:
    """A null gives no rate; a period can be filled in part."""
    rates = load_table(
        table(period({"asos_eur_kwh": "0.03", "arim_eur_kwh": None}, "sheet gen-mar"))
    )
    check(
        "one value",
        [(r.component, r.value, r.source) for r in rates],
        [(C.ASOS_EUR_KWH, D("0.03"), "sheet gen-mar")],
    )
    check(
        "all null, no source", load_table(table(period({"vat_rate": None}, None))), ()
    )


def test_broken() -> None:
    """A file written by hand is read strictly."""
    raises("not an object", lambda: load_table([]), "object")
    raises("unknown key", lambda: load_table({**table(), "extra": 1}), "extra")
    raises(
        "schema version",
        lambda: load_table({**table(), "schema_version": 2}),
        "schema_version",
    )
    raises(
        "no periods",
        lambda: load_table({"schema_version": 1}),
        "'periods' is missing",
    )
    raises("a period not an object", lambda: load_table(table([])), "periods[0]")
    raises(
        "unknown period key",
        lambda: load_table(table({**period({"vat_rate": "0.1"}), "until": 1})),
        "until",
    )
    raises(
        "bad date",
        lambda: load_table(table({**period({"vat_rate": "0.1"}), "to": "31/03"})),
        "'31/03' is not a date",
    )
    raises(
        "reversed",
        lambda: load_table(table({**period({"vat_rate": "0.1"}), "to": "2029-12-31"})),
        "ends before it starts",
    )
    raises("no values", lambda: load_table(table(period({}))), "non-empty")
    raises(
        "unknown component",
        lambda: load_table(table(period({"asos_eur_kw": "0.03"}))),
        "'asos_eur_kw' is not a component",
    )
    raises(
        "a float",
        lambda: load_table(table(period({"vat_rate": 0.1}))),
        "written as a string",
    )
    raises(
        "not a number",
        lambda: load_table(table(period({"vat_rate": "10%"}))),
        "'10%' is not a number",
    )
    raises(
        "not finite",
        lambda: load_table(table(period({"vat_rate": "NaN"}))),
        "not a finite number",
    )
    raises(
        "a value without source",
        lambda: load_table(table(period({"vat_rate": "0.1"}, None))),
        "no source",
    )
    raises(
        "an empty source",
        lambda: load_table(table(period({"vat_rate": "0.1"}, " "))),
        "source",
    )
    raises(
        "overlapping periods",
        lambda: load_table(
            table(
                period({"vat_rate": "0.1"}),
                {**period({"vat_rate": "0.2"}), "from": "2030-03-01"},
            )
        ),
        "overlap",
    )


def test_read_errors() -> None:
    """A missing or broken file is a BuiltinTableError too."""
    with tempfile.TemporaryDirectory() as folder:
        missing = Path(folder) / "missing.json"
        raises("missing file", lambda: read_builtin(missing), "missing.json")
        broken = Path(folder) / "broken.json"
        broken.write_text("{", encoding="utf-8")
        raises("broken JSON", lambda: read_builtin(broken), "broken.json")


def main() -> int:
    """Run every case and report."""
    for test in (
        test_shipped_2026,
        test_shipped_2027,
        test_plausible,
        test_nulls,
        test_broken,
        test_read_errors,
    ):
        test()
    if _failures:
        print(f"\n{len(_failures)} check(s) failed")
        return 1
    print("\nAll checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
