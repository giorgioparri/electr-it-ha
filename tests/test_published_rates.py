# SPDX-License-Identifier: GPL-3.0-or-later
"""Regulated values read from ARERA's tables and from the Portale Offerte, and
the table they make together with the built-in one. Run as a script:

    python3 tests/test_published_rates.py

The values below are those of the Portale's parameters file of 27 November
2026 (tests/fixtures/portale_parametri_20261127.csv), which match the
built-in table for the fourth quarter of 2026. The values of ARERA for the
first quarter of 2027 are made up: they are not out yet.
"""

import copy
import json
import sys
from collections.abc import Callable
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

sys.path.insert(
    0, str(Path(__file__).parents[1] / "custom_components" / "electr_it_ha")
)

from engine.published_rates import (
    SCHEMA_VERSION,
    PublishedRates,
    PublishedRatesError,
    combined,
    extended,
    needed_components,
    quarter_bounds,
)
from engine.regulated import Component, Rate, rate, read_builtin, table_problems

D = Decimal
C = Component
RATES = read_builtin()
_failures: list[str] = []

SOURCE = "PO_Parametri_Mercato_Libero_E_20261127.csv"

# The thirteen values of the 27 November 2026 file, by component.
Q4_2026: dict[Component, Decimal] = {
    C.NETWORK_FIXED_EUR_POD_YEAR: D("23.04"),
    C.NETWORK_POWER_EUR_KW_YEAR: D("23.52"),
    C.NETWORK_ENERGY_EUR_KWH: D("0.0119"),
    C.UC3_EUR_KWH: D("0.00276"),
    C.UC6_EUR_KWH: D("0.00007"),
    C.UC6_POWER_EUR_KW_YEAR: D("0.1988"),
    C.ASOS_EUR_KWH: D("0.031515"),
    C.ARIM_EUR_KWH: D("0.001638"),
    C.ASOS_NON_RESIDENT_EUR_POD_YEAR: D("95.0916"),
    C.DISP_BT_EUR_POD_YEAR: D("1.107"),
    C.TUTELA_PCV_EUR_POD_YEAR: D("41.18"),
    C.EXCISE_EUR_KWH: D("0.0227"),
    C.VAT_RATE: D("0.1"),
}

ARERA_URL = (
    "https://www.arera.it/fileadmin/area_operatori/prezzi_e_tariffe/E2026-smt.xlsx"
)
ARERA_Q4 = f"ARERA, sheet 'ott-dic 2026' of {ARERA_URL}"
ARERA_Q1 = f"ARERA, sheet 'gen-mar 2027' of {ARERA_URL}"

# A few values of ARERA's sheet for the first quarter of 2027. ARERA does not
# publish excise and VAT: those come from the Portale only.
Q1_2027_ARERA: dict[Component, Decimal] = {
    C.ASOS_EUR_KWH: D("0.0325"),
    C.TUTELA_PE_MONO_EUR_KWH: D("0.21"),
    C.TUTELA_PCV_EUR_POD_YEAR: D("41.18"),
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


def first_read() -> PublishedRates:
    """The archive after reading the file of 27 November 2026."""
    return PublishedRates.empty().observe(date(2026, 11, 27), Q4_2026, SOURCE)


def entry(published: PublishedRates, component: Component, day: date) -> Any:
    """The entry of `component` that covers `day`, or None."""
    return next(
        (
            item
            for item in published.entries
            if item.component is component and item.valid_from <= day <= item.valid_to
        ),
        None,
    )


def test_quarters() -> None:
    """A day belongs to its calendar quarter."""
    check(
        "1 Jan", quarter_bounds(date(2027, 1, 1)), (date(2027, 1, 1), date(2027, 3, 31))
    )
    check(
        "31 Mar",
        quarter_bounds(date(2027, 3, 31)),
        (date(2027, 1, 1), date(2027, 3, 31)),
    )
    check(
        "1 Apr", quarter_bounds(date(2027, 4, 1)), (date(2027, 4, 1), date(2027, 6, 30))
    )
    check(
        "15 Aug",
        quarter_bounds(date(2027, 8, 15)),
        (date(2027, 7, 1), date(2027, 9, 30)),
    )
    check(
        "31 Dec",
        quarter_bounds(date(2026, 12, 31)),
        (date(2026, 10, 1), date(2026, 12, 31)),
    )


def test_first_read() -> None:
    """A file read in a quarter gives a value to the whole quarter."""
    published = first_read()
    check("one entry per component", len(published.entries), len(Q4_2026))
    check("updated", published.updated, date(2026, 11, 27))
    asos = entry(published, C.ASOS_EUR_KWH, date(2026, 10, 1))
    check("from the first day of the quarter", asos.valid_from, date(2026, 10, 1))
    check("to the last day of the quarter", asos.valid_to, date(2026, 12, 31))
    check("value", asos.value, D("0.031515"))
    check("source", asos.source, SOURCE)
    check("first seen", asos.first_seen, date(2026, 11, 27))
    check(
        "nothing before the quarter",
        entry(published, C.ASOS_EUR_KWH, date(2026, 9, 30)),
        None,
    )


def test_same_file_again() -> None:
    """A file with the same values changes nothing, not even the date."""
    published = first_read()
    again = published.observe(date(2026, 11, 28), Q4_2026, "next day.csv")
    check("same object", again is published, True)


def test_change_within_quarter() -> None:
    """A value that changes within a quarter replaces it for the whole quarter."""
    published = first_read()
    values = {**Q4_2026, C.ASOS_EUR_KWH: D("0.03")}
    changed = published.observe(date(2026, 12, 3), values, "3 Dec.csv")
    check("still one entry per component", len(changed.entries), len(Q4_2026))
    asos = entry(changed, C.ASOS_EUR_KWH, date(2026, 10, 1))
    check("new value from the first day", asos.value, D("0.03"))
    check("first seen on the change", asos.first_seen, date(2026, 12, 3))
    check("source of the change", asos.source, "3 Dec.csv")
    arim = entry(changed, C.ARIM_EUR_KWH, date(2026, 10, 1))
    check("unchanged value keeps its first day", arim.first_seen, date(2026, 11, 27))
    check("unchanged value keeps its source", arim.source, SOURCE)
    check("updated", changed.updated, date(2026, 12, 3))
    check(
        "the old archive is untouched",
        entry(published, C.ASOS_EUR_KWH, date(2026, 10, 1)).value,
        D("0.031515"),
    )


def test_late_update() -> None:
    """The Portale may still show last quarter's values on the first days."""
    published = first_read()
    late = published.observe(date(2027, 1, 2), Q4_2026, "2 Jan.csv")
    q1 = entry(late, C.ASOS_EUR_KWH, date(2027, 1, 1))
    check("a new quarter gets its own entry", q1.valid_from, date(2027, 1, 1))
    check("with the values read, even if old", q1.value, D("0.031515"))
    check(
        "the quarter before stays",
        entry(late, C.ASOS_EUR_KWH, date(2026, 12, 31)).value,
        D("0.031515"),
    )
    check("two quarters of entries", len(late.entries), 2 * len(Q4_2026))
    fixed = late.observe(
        date(2027, 1, 5), {**Q4_2026, C.ASOS_EUR_KWH: D("0.0325")}, "5 Jan.csv"
    )
    q1 = entry(fixed, C.ASOS_EUR_KWH, date(2027, 1, 1))
    check("the update covers the whole quarter", q1.value, D("0.0325"))
    check("its first day says when it came", q1.first_seen, date(2027, 1, 5))
    check(
        "the quarter before is not touched",
        entry(fixed, C.ASOS_EUR_KWH, date(2026, 12, 31)).value,
        D("0.031515"),
    )
    check("same entries after the update", len(fixed.entries), 2 * len(Q4_2026))


def test_previous_quarter() -> None:
    """The value of the quarter before, to tell whether a quarter changed."""
    late = first_read().observe(date(2027, 1, 2), Q4_2026, "2 Jan.csv")
    check(
        "previous quarter",
        late.previous(C.ASOS_EUR_KWH, date(2027, 1, 2)),
        D("0.031515"),
    )
    check(
        "none before the archive",
        late.previous(C.ASOS_EUR_KWH, date(2026, 11, 27)),
        None,
    )


def test_rates() -> None:
    """The archive as a rate table the calculator can use."""
    published = first_read()
    rates = published.rates()
    check("a sound table", table_problems(rates), [])
    day = date(2026, 11, 27)
    for component, value in Q4_2026.items():
        check(
            f"{component} as the built-in table",
            rate(component, day, rates),
            rate(component, day, RATES),
        )
        check(f"{component} as read", rate(component, day, rates), value)
    check("source names the Portale", "Portale Offerte" in rates[0].source, True)


def arera_q1() -> PublishedRates:
    """The archive of 27 November 2026, then ARERA's sheet of the next quarter."""
    return first_read().observe_arera(
        date(2026, 12, 31), date(2027, 1, 1), Q1_2027_ARERA, ARERA_Q1
    )


def test_arera_quarter() -> None:
    """ARERA's sheet names its quarter: the values go to that quarter."""
    published = arera_q1()
    asos = entry(published, C.ASOS_EUR_KWH, date(2027, 1, 1))
    check("ARERA: from the first day of its quarter", asos.valid_from, date(2027, 1, 1))
    check("ARERA: to the last day of its quarter", asos.valid_to, date(2027, 3, 31))
    check("ARERA: value", asos.value, D("0.0325"))
    check("ARERA: source", asos.source, ARERA_Q1)
    check("ARERA: first seen", asos.first_seen, date(2026, 12, 31))
    check("ARERA: updated", published.updated, date(2026, 12, 31))
    check(
        "ARERA: regulated service prices too",
        entry(published, C.TUTELA_PE_MONO_EUR_KWH, date(2027, 2, 1)).value,
        D("0.21"),
    )
    check(
        "ARERA: the quarter before is not touched",
        entry(published, C.ASOS_EUR_KWH, date(2026, 12, 31)).source,
        SOURCE,
    )
    raises(
        "ARERA: a period that is not a quarter",
        ValueError,
        published.observe_arera,
        date(2026, 12, 31),
        date(2027, 1, 2),
        Q1_2027_ARERA,
        ARERA_Q1,
    )


def test_portale_does_not_replace_arera() -> None:
    """A late Portale still shows last quarter: it must not undo ARERA's values."""
    late = arera_q1().observe(date(2027, 1, 2), Q4_2026, "2 Jan.csv")
    asos = entry(late, C.ASOS_EUR_KWH, date(2027, 1, 1))
    check("ARERA's value stays", asos.value, D("0.0325"))
    check("with ARERA's source", asos.source, ARERA_Q1)
    pcv = entry(late, C.TUTELA_PCV_EUR_POD_YEAR, date(2027, 1, 1))
    check("the same value keeps ARERA's source", pcv.source, ARERA_Q1)
    excise = entry(late, C.EXCISE_EUR_KWH, date(2027, 1, 1))
    check(
        "what ARERA does not publish comes from the Portale", excise.value, D("0.0227")
    )
    check("with the Portale's source", excise.source, "2 Jan.csv")
    again = late.observe(date(2027, 1, 3), Q4_2026, "3 Jan.csv")
    check("the same file again changes nothing", again is late, True)


def test_arera_replaces_portale() -> None:
    """ARERA's values replace those the Portale gave the same quarter."""
    late = first_read().observe(date(2027, 1, 2), Q4_2026, "2 Jan.csv")
    settled = late.observe_arera(
        date(2027, 1, 3), date(2027, 1, 1), Q1_2027_ARERA, ARERA_Q1
    )
    asos = entry(settled, C.ASOS_EUR_KWH, date(2027, 1, 1))
    check("a different value is replaced", asos.value, D("0.0325"))
    check("by ARERA's", asos.source, ARERA_Q1)
    check("first seen when ARERA's came", asos.first_seen, date(2027, 1, 3))
    pcv = entry(settled, C.TUTELA_PCV_EUR_POD_YEAR, date(2027, 1, 1))
    check("the same value takes ARERA's source", pcv.source, ARERA_Q1)
    check("and keeps the day it was first seen", pcv.first_seen, date(2027, 1, 2))
    check(
        "what ARERA does not publish stays",
        entry(settled, C.VAT_RATE, date(2027, 1, 1)).source,
        "2 Jan.csv",
    )
    q4 = first_read().observe_arera(
        date(2026, 12, 3), date(2026, 10, 1), {C.ASOS_EUR_KWH: D("0.031515")}, ARERA_Q4
    )
    asos = entry(q4, C.ASOS_EUR_KWH, date(2026, 10, 1))
    check("a past quarter: ARERA's source", asos.source, ARERA_Q4)
    check("a past quarter: same first day", asos.first_seen, date(2026, 11, 27))
    check("a past quarter: updated", q4.updated, date(2026, 12, 3))


def test_arera_again() -> None:
    """ARERA renames its file and publishes corrections."""
    published = arera_q1()
    renamed = published.observe_arera(
        date(2027, 2, 10),
        date(2027, 1, 1),
        Q1_2027_ARERA,
        "ARERA, sheet 'gen-mar 2027' of https://www.arera.it/E2027-smt.xlsx",
    )
    check(
        "the same values in a renamed file change nothing", renamed is published, True
    )
    corrected = published.observe_arera(
        date(2027, 1, 16),
        date(2027, 1, 1),
        {**Q1_2027_ARERA, C.ASOS_EUR_KWH: D("0.033")},
        ARERA_Q1,
    )
    asos = entry(corrected, C.ASOS_EUR_KWH, date(2027, 1, 1))
    check("a correction replaces the value", asos.value, D("0.033"))
    check("a correction: first seen", asos.first_seen, date(2027, 1, 16))
    check(
        "a correction: the others keep their day",
        entry(corrected, C.TUTELA_PE_MONO_EUR_KWH, date(2027, 1, 1)).first_seen,
        date(2026, 12, 31),
    )


def test_arera_rates() -> None:
    """In the rate table, each value names where it comes from."""
    rates = arera_q1().rates()
    check("a sound table", table_problems(rates), [])

    def source(component: Component, day: date) -> str:
        return next(
            item.source
            for item in rates
            if item.component is component and item.valid_from <= day <= item.valid_to
        )

    check(
        "ARERA's value names ARERA", source(C.ASOS_EUR_KWH, date(2027, 1, 1)), ARERA_Q1
    )
    check(
        "the Portale's value names the Portale",
        source(C.ASOS_EUR_KWH, date(2026, 10, 1)),
        f"Portale Offerte, {SOURCE}",
    )


def test_round_trip() -> None:
    """The file is written sorted, with numbers as strings, and read back."""
    published = first_read()
    data = published.to_dict()
    check("schema version", data["schema_version"], SCHEMA_VERSION)
    check("updated", data["updated"], "2026-11-27")
    check(
        "attribution names the Portale", "Portale Offerte" in data["attribution"], True
    )
    check(
        "attribution names ARERA's tables",
        "Servizio di maggior tutela" in data["attribution"],
        True,
    )
    check(
        "groups by component, sorted",
        list(data["values"]),
        sorted(c.value for c in Q4_2026),
    )
    check(
        "one entry",
        data["values"]["asos_eur_kwh"],
        [
            {
                "from": "2026-10-01",
                "to": "2026-12-31",
                "value": "0.031515",
                "first_seen": "2026-11-27",
                "source": SOURCE,
            }
        ],
    )
    text = json.dumps(data)
    back = PublishedRates.from_dict(json.loads(text))
    check("read back", back, published)
    both = arera_q1()
    check(
        "read back with ARERA's values",
        PublishedRates.from_dict(json.loads(json.dumps(both.to_dict()))),
        both,
    )


def test_bad_files() -> None:
    """A file that cannot be trusted is refused as a whole."""
    good = first_read().to_dict()

    def edited(change: Callable[[dict[str, Any]], None]) -> dict[str, Any]:
        data = copy.deepcopy(good)
        change(data)
        return data

    def overlapping(data: dict[str, Any]) -> None:
        item = dict(
            data["values"]["asos_eur_kwh"][0],
            **{"from": "2026-11-01", "to": "2027-01-31"},
        )
        data["values"]["asos_eur_kwh"].append(item)

    raises("not an object", PublishedRatesError, PublishedRates.from_dict, [])
    raises(
        "other schema",
        PublishedRatesError,
        PublishedRates.from_dict,
        edited(lambda d: d.update(schema_version=2)),
    )
    raises(
        "float value",
        PublishedRatesError,
        PublishedRates.from_dict,
        edited(lambda d: d["values"]["asos_eur_kwh"][0].update(value=0.031515)),
    )
    raises(
        "not a number",
        PublishedRatesError,
        PublishedRates.from_dict,
        edited(lambda d: d["values"]["asos_eur_kwh"][0].update(value="abc")),
    )
    raises(
        "not a date",
        PublishedRatesError,
        PublishedRates.from_dict,
        edited(lambda d: d["values"]["asos_eur_kwh"][0].update(to="31/12/2026")),
    )
    raises(
        "no source",
        PublishedRatesError,
        PublishedRates.from_dict,
        edited(lambda d: d["values"]["asos_eur_kwh"][0].update(source=" ")),
    )
    raises(
        "ends before it starts",
        PublishedRatesError,
        PublishedRates.from_dict,
        edited(lambda d: d["values"]["asos_eur_kwh"][0].update(to="2026-09-30")),
    )
    raises(
        "two values on one day",
        PublishedRatesError,
        PublishedRates.from_dict,
        edited(overlapping),
    )

    newer = edited(lambda d: d["values"].update(future_component_eur_kwh=[]))
    check(
        "an unknown component is ignored",
        PublishedRates.from_dict(newer),
        PublishedRates.from_dict(good),
    )


def with_q1_2027() -> PublishedRates:
    """The archive with the fourth quarter of 2026 and a first of 2027."""
    q1 = {**Q4_2026, C.ASOS_EUR_KWH: D("0.0325")}
    return first_read().observe(date(2027, 1, 2), q1, "2 Jan.csv")


def test_combined() -> None:
    """The built-in table wins where it has a value; the archive fills the rest."""
    check("nothing published: the built-in table", combined(None, RATES), RATES)
    table = combined(with_q1_2027(), RATES)
    check("a sound table", table_problems(table), [])
    nov, jan = date(2026, 11, 15), date(2027, 1, 15)
    check(
        "2026 from the built-in table", rate(C.ASOS_EUR_KWH, nov, table), D("0.031515")
    )
    check("2027 from the archive", rate(C.ASOS_EUR_KWH, jan, table), D("0.0325"))
    check("VAT of 2027 from the archive", rate(C.VAT_RATE, jan, table), D("0.1"))

    # A late Portale: the archive gives the fourth quarter a wrong value.
    wrong = first_read().observe(
        date(2026, 12, 1), {**Q4_2026, C.ASOS_EUR_KWH: D("0.03")}, "1 Dec.csv"
    )
    check(
        "the built-in table wins on its own days",
        rate(C.ASOS_EUR_KWH, nov, combined(wrong, RATES)),
        D("0.031515"),
    )
    by_source = {
        item.source
        for item in table
        if item.component is C.ASOS_EUR_KWH and item.valid_from <= nov <= item.valid_to
    }
    check("one value per day", len(by_source), 1)

    # The archive starting in the middle of a period of the built-in table.
    early = PublishedRates.empty().observe(
        date(2026, 11, 27), {C.VAT_RATE: D("0.1")}, "27 Nov.csv"
    )
    # A built-in VAT that stops on 15 November, inside the archive's quarter.
    short_vat = Rate(C.VAT_RATE, date(2026, 1, 1), date(2026, 11, 15), D("0.1"), "x")
    builtin_only = (
        *(item for item in RATES if item.component is not C.VAT_RATE),
        short_vat,
    )
    mixed = combined(early, builtin_only)
    check("a split period: sound", table_problems(mixed), [])
    check(
        "a split period: built-in before",
        rate(C.VAT_RATE, date(2026, 11, 15), mixed),
        D("0.1"),
    )
    check(
        "a split period: archive after",
        next(
            item.source
            for item in mixed
            if item.component is C.VAT_RATE
            and item.valid_from <= date(2026, 11, 16) <= item.valid_to
        ).startswith("Portale Offerte"),
        True,
    )


def test_needed_components() -> None:
    """Only the values a supply uses decide whether a figure is an estimate."""
    free = needed_components(regulated=False, disp_bt=False, resident=True)
    check(
        "free market: no regulated service prices",
        C.TUTELA_PE_MONO_EUR_KWH in free,
        False,
    )
    check("free market: no PCV", C.TUTELA_PCV_EUR_POD_YEAR in free, False)
    check("no DispBT unless billed", C.DISP_BT_EUR_POD_YEAR in free, False)
    check("resident: no fixed ASOS", C.ASOS_NON_RESIDENT_EUR_POD_YEAR in free, False)
    check(
        "network and taxes always",
        {C.ASOS_EUR_KWH, C.EXCISE_EUR_KWH, C.VAT_RATE} <= free,
        True,
    )
    other = needed_components(regulated=False, disp_bt=True, resident=False)
    check("DispBT when billed", C.DISP_BT_EUR_POD_YEAR in other, True)
    check("non-resident: fixed ASOS", C.ASOS_NON_RESIDENT_EUR_POD_YEAR in other, True)
    tutela = needed_components(regulated=True, disp_bt=False, resident=True)
    check("regulated service: its prices", C.TUTELA_PD_EUR_KWH in tutela, True)
    check("regulated service: DispBT", C.DISP_BT_EUR_POD_YEAR in tutela, True)
    with_pd = needed_components(regulated=False, disp_bt=False, resident=True, pd=True)
    check(
        "free market with the PD: that price alone",
        with_pd - free,
        frozenset({C.TUTELA_PD_EUR_KWH}),
    )
    check(
        "every component when all apply",
        needed_components(regulated=True, disp_bt=True, resident=False),
        frozenset(Component),
    )


def test_extended() -> None:
    """Past the last known value, the last value stands in, and says from when."""
    free = needed_components(regulated=False, disp_bt=False, resident=True)
    same, since = extended(RATES, date(2026, 12, 31), free)
    check("nothing to extend", same, RATES)
    check("nothing to extend: no estimate", since, None)

    with_pd = needed_components(regulated=False, disp_bt=False, resident=True, pd=True)
    longer, since = extended(RATES, date(2027, 1, 31), with_pd)
    check(
        "the last PD stands in for the next quarter",
        rate(C.TUTELA_PD_EUR_KWH, date(2027, 1, 15), longer),
        D("0.01773"),
    )
    check("the PD is estimated from", since, date(2027, 1, 1))

    longer, since = extended(RATES, date(2027, 1, 31), free)
    check("a sound table", table_problems(longer), [])
    check("estimated from", since, date(2027, 1, 1))
    check(
        "the last value stands in",
        rate(C.ASOS_EUR_KWH, date(2027, 1, 31), longer),
        D("0.031515"),
    )
    check(
        "and says so",
        next(
            item.source
            for item in longer
            if item.component is C.ASOS_EUR_KWH and item.valid_from == date(2027, 1, 1)
        ).startswith("Estimated"),
        True,
    )
    raises(
        "a value not needed is not extended",
        LookupError,
        rate,
        C.TUTELA_PD_EUR_KWH,
        date(2027, 1, 15),
        longer,
    )

    table = combined(with_q1_2027(), RATES)
    _, since = extended(table, date(2027, 1, 31), free)
    check("published values: no estimate", since, None)
    tutela = needed_components(regulated=True, disp_bt=False, resident=True)
    _, since = extended(table, date(2027, 1, 31), tutela)
    check(
        "regulated service prices are not published: estimate", since, date(2027, 1, 1)
    )


def main() -> int:
    """Run every case and report."""
    for test in (
        test_quarters,
        test_first_read,
        test_same_file_again,
        test_change_within_quarter,
        test_late_update,
        test_previous_quarter,
        test_rates,
        test_arera_quarter,
        test_portale_does_not_replace_arera,
        test_arera_replaces_portale,
        test_arera_again,
        test_arera_rates,
        test_round_trip,
        test_bad_files,
        test_combined,
        test_needed_components,
        test_extended,
    ):
        test()
    if _failures:
        print(f"\n{len(_failures)} check(s) failed")
        return 1
    print("\nAll checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
