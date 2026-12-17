# SPDX-License-Identifier: GPL-3.0-or-later
"""The updater of regulated_values.json from ARERA's tables. Run as a script:

    python3 tests/test_update_arera_regulated.py

Nothing is downloaded: ARERA's site is replaced by a dictionary of files. The
workbooks are built here with the layout, labels and cell positions of
E2026-smt.xlsx as ARERA published it on 30 September 2026, numbers written as
Excel stores them; the 2026 values are those of the built-in table, which
were transcribed from it.
"""

import io
import json
import sys
import tempfile
import zipfile
from collections.abc import Callable
from datetime import date
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "tools"))

import update_arera_regulated as a

from engine.published_rates import PublishedRates
from engine.regulated import Component, rate, read_builtin

D = Decimal
C = Component
RATES = read_builtin()
_failures: list[str] = []

CELL = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PACKAGE = "http://schemas.openxmlformats.org/package/2006/relationships"

FOLDER = "https://www.arera.it/fileadmin/area_operatori/prezzi_e_tariffe/"
LINKED = f"{FOLDER}E2026-smt.xlsx"

_TITLES = {
    1: ("Gennaio - Marzo", "gen-mar", "1 gennaio - 31 marzo"),
    2: ("Aprile - Giugno", "apr-giu", "1 aprile - 30 giugno"),
    3: ("Luglio - Settembre", "lug-set", "1 luglio - 30 settembre"),
    4: ("Ottobre - Dicembre", "ott-dic", "1 ottobre - 31 dicembre"),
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


def values_of(start: date) -> dict[Component, Decimal]:
    """The sixteen values of the built-in table for a quarter of 2026."""
    return {component: rate(component, start, RATES) for component in a.COMPONENTS}


# Made up: the first quarter of 2027 is not out yet.
Q1_2027 = {
    **values_of(date(2026, 10, 1)),
    C.TUTELA_PE_MONO_EUR_KWH: D("0.21"),
    C.TUTELA_PE_F1_EUR_KWH: D("0.2"),
    C.TUTELA_PE_F23_EUR_KWH: D("0.215"),
    C.TUTELA_PD_EUR_KWH: D("0.019"),
    C.ASOS_EUR_KWH: D("0.0325"),
}


def excel(value: Decimal | float) -> str:
    """A number as Excel stores it: a binary float, noise included."""
    return repr(float(value))


def quarter_sheet(
    quarter: int,
    year: int,
    values: dict[Component, Decimal],
    *,
    title: str | None = None,
    others_header: str | None = None,
    change: Callable[[dict[str, object]], None] | None = None,
) -> dict[str, object]:
    """A sheet of the tutela as ARERA lays it out: cell reference -> value."""
    v = {component: float(value) for component, value in values.items()}
    name, _, period = _TITLES[quarter]
    pe = (
        v[C.TUTELA_PE_MONO_EUR_KWH],
        v[C.TUTELA_PE_F1_EUR_KWH],
        v[C.TUTELA_PE_F23_EUR_KWH],
    )
    pd, ppe = v[C.TUTELA_PD_EUR_KWH], v[C.TUTELA_PPE_EUR_KWH]
    pcv, dispbt = v[C.TUTELA_PCV_EUR_POD_YEAR], v[C.DISP_BT_EUR_POD_YEAR]
    s1, s2, s3 = (
        v[C.NETWORK_FIXED_EUR_POD_YEAR],
        v[C.NETWORK_POWER_EUR_KW_YEAR],
        v[C.NETWORK_ENERGY_EUR_KWH],
    )
    uc3, uc6, uc6p = v[C.UC3_EUR_KWH], v[C.UC6_EUR_KWH], v[C.UC6_POWER_EUR_KW_YEAR]
    asos, arim = v[C.ASOS_EUR_KWH], v[C.ARIM_EUR_KWH]
    asos_nr = v[C.ASOS_NON_RESIDENT_EUR_POD_YEAR]
    cells: dict[str, object] = {
        "B1": " energia elettrica",
        "B2": "Condizioni economiche per i clienti del Servizio di maggior tutela",
        "B3": " Valori al netto delle imposte",
        "B6": title or f"{name} {year}",
        "B8": "CLIENTI VULNERABILI",
    }
    for top, label, resident in (
        (16, " Abitazioni di residenza anagrafica", True),
        (25, " Abitazioni diverse dalla residenza anagrafica", False),
    ):
        h, e, f, p = top + 1, top + 4, top + 5, top + 6
        heading = f"Servizio di maggior tutela\n{period} {year}"
        if not resident and others_header is not None:
            heading = others_header
        fixed_asos = "- " if resident else asos_nr
        fixed_arim = "- " if resident else 0
        fixed_system = "- " if resident else asos_nr
        cells |= {
            f"B{top}": label,
            f"B{h}": heading,
            f"C{h}": "PE",
            f"F{h}": "PD",
            f"G{h}": "PCV",
            f"H{h}": "DISPbt",
            f"I{h}": "PPE",
            f"J{h}": "Materia energia",
            f"M{h}": "\u03c31",
            f"N{h}": "\u03c32",
            f"O{h}": "\u03c33",
            f"P{h}": "UC3",
            f"Q{h}": "UC6",
            f"R{h}": "Trasporto e gestione del contatore",
            f"S{h}": "ASOS",
            f"T{h}": "ARIM",
            f"U{h}": "Oneri di sistema",
            f"V{h}": "TOTALE",
            f"C{h + 1}": "monorario",
            f"D{h + 1}": "biorario",
            f"J{h + 1}": "Monorario",
            f"K{h + 1}": "Biorario",
            f"C{h + 2}": "fascia unica",
            f"D{h + 2}": "fascia F1",
            f"E{h + 2}": "fascia F23",
            f"J{h + 2}": "fascia unica",
            f"K{h + 2}": "fascia F1",
            f"L{h + 2}": "fascia F23",
            f"B{e}": "Quota energia (euro/kWh)",
            f"C{e}": pe[0],
            f"D{e}": pe[1],
            f"E{e}": pe[2],
            f"F{e}": pd,
            f"G{e}": "- ",
            f"H{e}": "- ",
            f"I{e}": ppe,
            f"J{e}": pe[0] + pd + ppe,
            f"K{e}": pe[1] + pd + ppe,
            f"L{e}": pe[2] + pd + ppe,
            f"M{e}": "- ",
            f"N{e}": "- ",
            f"O{e}": s3,
            f"P{e}": uc3,
            f"Q{e}": uc6,
            f"R{e}": s3 + uc3 + uc6,
            f"S{e}": asos,
            f"T{e}": arim,
            f"U{e}": asos + arim,
            f"B{f}": "Quota fissa (euro/anno)",
            f"G{f}": pcv,
            f"H{f}": dispbt,
            f"I{f}": "- ",
            f"J{f}": pcv + dispbt,
            f"M{f}": s1,
            f"N{f}": "- ",
            f"R{f}": s1,
            f"S{f}": fixed_asos,
            f"T{f}": fixed_arim,
            f"U{f}": fixed_system,
            f"B{p}": "Quota potenza (euro/kW/anno)",
            f"N{p}": s2,
            f"Q{p}": uc6p,
            f"R{p}": s2 + uc6p,
            f"S{p}": "- ",
            f"U{p}": "- ",
        }
    if change is not None:
        change(cells)
    return cells


def workbook(sheets: dict[str, dict[str, object]]) -> bytes:
    """An .xlsx with one sheet per entry, text in the shared strings."""
    strings: list[str] = []

    def cell(reference: str, value: object) -> str:
        if isinstance(value, str):
            strings.append(value.replace("&", "&amp;").replace("<", "&lt;"))
            return f'<c r="{reference}" t="s"><v>{len(strings) - 1}</v></c>'
        return f'<c r="{reference}"><v>{excel(value)}</v></c>'

    def row_of(reference: str) -> int:
        return int("".join(ch for ch in reference if ch.isdigit()))

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        listed, relations = [], []
        for n, (name, cells) in enumerate(sheets.items(), start=1):
            rows: dict[int, list[str]] = {}
            for reference, value in sorted(
                cells.items(), key=lambda item: (row_of(item[0]), len(item[0]), item[0])
            ):
                rows.setdefault(row_of(reference), []).append(cell(reference, value))
            body = "".join(
                f'<row r="{number}">{"".join(items)}</row>'
                for number, items in sorted(rows.items())
            )
            archive.writestr(
                f"xl/worksheets/sheet{n}.xml",
                f'<worksheet xmlns="{CELL}"><sheetData>{body}</sheetData></worksheet>',
            )
            listed.append(f'<sheet name="{name}" sheetId="{n}" r:id="rId{n}"/>')
            relations.append(
                f'<Relationship Id="rId{n}" Type="worksheet" '
                f'Target="worksheets/sheet{n}.xml"/>'
            )
        archive.writestr(
            "xl/workbook.xml",
            f'<workbook xmlns="{CELL}" xmlns:r="{REL}"><sheets>'
            f"{''.join(listed)}</sheets></workbook>",
        )
        archive.writestr(
            "xl/_rels/workbook.xml.rels",
            f'<Relationships xmlns="{PACKAGE}">{"".join(relations)}</Relationships>',
        )
        items = "".join(f"<si><t>{text}</t></si>" for text in strings)
        archive.writestr("xl/sharedStrings.xml", f'<sst xmlns="{CELL}">{items}</sst>')
    return buffer.getvalue()


def sheet_2026(quarter: int, **options: object) -> dict[str, object]:
    """A sheet of 2026 with the values of the built-in table."""
    start = date(2026, 3 * quarter - 2, 1)
    return quarter_sheet(quarter, 2026, values_of(start), **options)  # type: ignore[arg-type]


# As published on 30 September 2026: newest first, the others' header of the
# fourth quarter still naming the third.
E2026 = workbook(
    {
        "ott-dic 2026": sheet_2026(
            4, others_header="Servizio di maggior tutela\n1 luglio - 30 settembre 2026"
        ),
        "lug-set 2026": sheet_2026(3),
        "apr-giu 2026": sheet_2026(2),
        "gen-mar 2026": sheet_2026(1),
    }
)
# As it could be on 31 December 2026, still under the name of 2026.
E2026_Q1 = workbook(
    {
        "gen-mar 2027": quarter_sheet(1, 2027, Q1_2027),
        "ott-dic 2026": sheet_2026(4),
    }
)

PAGE = (
    b'<a href="/fileadmin//area_operatori/prezzi_e_tariffe/E2026-smt.xlsx">'
    b"clienti vulnerabili</a> "
    b'<a href="/fileadmin//area_operatori/prezzi_e_tariffe/'
    b'E2026_stg_domesticiNonVulnerabili.xlsx">tutele graduali</a> '
    b'<a href="/fileadmin//area_operatori/prezzi_e_tariffe/G2026_stv.xlsx">gas</a>'
)


def site(files: dict[str, bytes]) -> Callable[[str], bytes]:
    """A fake ARERA serving some addresses; 404 for the others."""

    def get(url: str) -> bytes:
        if url not in files:
            raise a.NotFoundError(f"{url}: not published")
        return files[url]

    return get


def test_number() -> None:
    """Cells are read as Excel stores them, without the binary noise."""
    check("noise cut", a.number("0.26633000000000001"), D("0.26633"))
    check("exponent", a.number("7.0000000000000007E-5"), D("0.00007"))
    check("negative", a.number("-1.027E-2"), D("-0.01027"))
    check("four decimals", a.number("88.75200000000001", 4), D("88.752"))
    check("whole number", str(a.number("40")), "40")
    check("zero", a.number("0"), D(0))
    check("a dash", a.number("- "), None)
    check("empty", a.number(""), None)
    raises("more decimals than a tariff", a.UpdateError, a.number, "0.1234567")
    raises("text", a.UpdateError, a.number, "euro")


def test_sheet() -> None:
    """A sheet gives the sixteen values, from the cells where ARERA puts them."""
    quarters = a.workbook_quarters(E2026, LINKED)
    check(
        "four quarters",
        [quarter.start for quarter in quarters],
        [date(2026, 10, 1), date(2026, 7, 1), date(2026, 4, 1), date(2026, 1, 1)],
    )
    q4 = quarters[0]
    check("sheet name", q4.sheet, "ott-dic 2026")
    check(
        "source",
        q4.source,
        f"ARERA, sheet 'ott-dic 2026' of {LINKED}",
    )
    check("sixteen values", set(q4.values), set(a.COMPONENTS))
    check("as the built-in table", q4.values, values_of(date(2026, 10, 1)))
    check("PE F1", q4.values[C.TUTELA_PE_F1_EUR_KWH], D("0.26633"))
    check("PPE negative", q4.values[C.TUTELA_PPE_EUR_KWH], D("-0.01027"))
    check(
        "fixed ASOS of the others",
        q4.values[C.ASOS_NON_RESIDENT_EUR_POD_YEAR],
        D("95.0916"),
    )
    check(
        "a header naming the wrong quarter is ignored",
        quarters[0].start,
        date(2026, 10, 1),
    )
    other = workbook({"note": {"B2": "testo"}, "lug-set 2026": sheet_2026(3)})
    check(
        "sheets of no quarter skipped",
        [quarter.sheet for quarter in a.workbook_quarters(other, LINKED)],
        ["lug-set 2026"],
    )
    raises(
        "no sheet of a quarter",
        a.UpdateError,
        a.workbook_quarters,
        workbook({"note": {"B2": "testo"}}),
        LINKED,
    )
    raises("not a workbook", a.UpdateError, a.workbook_quarters, b"<html>", LINKED)


def test_bad_sheets() -> None:
    """A sheet whose values cannot be trusted stops the whole run."""

    def broken(**options: object) -> bytes:
        return workbook({"ott-dic 2026": sheet_2026(4, **options)})

    def edit(**cells: object) -> Callable[[dict[str, object]], None]:
        return lambda sheet: sheet.update(cells)

    cases = {
        "a title for another quarter": (
            broken(title="Luglio - Settembre 2026"),
            "its title does not name its quarter",
        ),
        "a total that does not add up": (
            broken(change=edit(J20=0.3)),
            "materia energia, fascia unica is 0.3",
        ),
        "a network total that does not add up": (
            broken(change=edit(R22=23.52)),
            "trasporto e gestione del contatore, quota potenza",
        ),
        "residents and others disagree": (
            broken(change=edit(F29=0.02, J29=0.27871, K29=0.27606, L29=0.28008)),
            "PD, quota energia: residents 0.01773, others 0.02",
        ),
        "PE of the others differs": (
            broken(change=edit(D29=0.3, K29=0.30746)),
            "PE fascia f1, residents 0.26633, others 0.3",
        ),
        "a fixed ARIM quota for the others": (
            broken(change=edit(T30=1, U30=96.0916)),
            "others with a fixed ARIM quota",
        ),
        "a fixed ASOS quota for residents": (
            broken(change=edit(S21=10, U21=10)),
            "residents with a fixed ASOS quota",
        ),
        "a value missing": (
            broken(change=edit(F20="- ", J20=0.25871, K20=0.25606, L20=0.26008)),
            "a value is missing",
        ),
        "a column moved": (
            broken(change=edit(C17="PD", F17="PE")),
            "'PE' is not split by band",
        ),
        "no block for the others": (
            broken(change=edit(B25="Altro")),
            "no block for residents followed by the others",
        ),
        "more decimals than a tariff": (
            broken(change=edit(O20=0.0119001, R20=0.0147301)),
            "'0.0119001' has more than 6 decimals",
        ),
    }
    for what, (data, reason) in cases.items():
        try:
            a.workbook_quarters(data, LINKED)
        except a.UpdateError as err:
            check(f"{what}: refused for that reason", reason in str(err), True)
        else:
            check(f"{what}: refused", False, True)


def test_problems() -> None:
    """Bounds, PE between its bands, and the built-in table."""
    check(
        "2026 as the built-in table",
        a.problems(a.workbook_quarters(E2026, LINKED), RATES),
        [],
    )
    check(
        "a quarter the table does not cover",
        a.problems(a.workbook_quarters(E2026_Q1, LINKED), RATES),
        [],
    )
    q4 = a.Quarter(
        date(2026, 10, 1), values_of(date(2026, 10, 1)), "ott-dic 2026", LINKED
    )
    wrong = a.Quarter(
        q4.start, {**q4.values, C.ASOS_EUR_KWH: D("0.03")}, q4.sheet, LINKED
    )
    found = a.problems([wrong], RATES)
    check("differs from the built-in table", len(found), 1)
    check("names the value", "asos_eur_kwh 0.03" in found[0], True)
    q1 = a.Quarter(date(2027, 1, 1), Q1_2027, "gen-mar 2027", LINKED)
    high = a.Quarter(q1.start, {**Q1_2027, C.UC3_EUR_KWH: D("0.5")}, q1.sheet, LINKED)
    check("out of bounds", len(a.problems([high], RATES)), 1)
    outside = a.Quarter(
        q1.start, {**Q1_2027, C.TUTELA_PE_MONO_EUR_KWH: D("0.25")}, q1.sheet, LINKED
    )
    check("PE outside its bands", len(a.problems([outside], RATES)), 1)


def test_urls() -> None:
    """Linked workbooks first, then the last one read, then the usual names."""
    old = PublishedRates.empty().observe_arera(
        date(2026, 10, 1),
        date(2026, 10, 1),
        {C.ASOS_EUR_KWH: D("0.031515")},
        f"ARERA, sheet 'ott-dic 2026' of {FOLDER}E2025-3_smt.xlsx",
    )
    urls = a.workbook_urls(PAGE, date(2026, 12, 3), old)
    check("the linked workbook first, slashes tidied", urls[0], LINKED)
    check("then the last one read", urls[1], f"{FOLDER}E2025-3_smt.xlsx")
    check(
        "then the usual names, next year first",
        urls[2:5],
        [
            f"{FOLDER}E2027-smt.xlsx",
            f"{FOLDER}E2027_smt.xlsx",
            f"{FOLDER}E2026_smt.xlsx",
        ],
    )
    check("no duplicates", len(urls), len(set(urls)))
    check(
        "not the other services",
        any("stg" in url or "stv" in url for url in urls),
        False,
    )
    check(
        "no page, no archive: the usual names",
        a.workbook_urls(b"", date(2026, 12, 3), PublishedRates.empty())[:2],
        [f"{FOLDER}E2027-smt.xlsx", f"{FOLDER}E2027_smt.xlsx"],
    )


def test_collect() -> None:
    """A quarter comes from the first workbook that has it."""
    stale = workbook({"ott-dic 2026": sheet_2026(4), "lug-set 2026": sheet_2026(3)})
    quarters = a.collect([(LINKED, E2026_Q1), (f"{FOLDER}E2027-smt.xlsx", stale)])
    check(
        "every quarter once, in order",
        [quarter.start for quarter in quarters],
        [date(2026, 7, 1), date(2026, 10, 1), date(2027, 1, 1)],
    )
    check("from the first workbook", quarters[1].url, LINKED)
    check("the rest from the next", quarters[0].url, f"{FOLDER}E2027-smt.xlsx")
    raises("nothing downloaded", a.UpdateError, a.read_workbooks, site({}), [LINKED])


def test_overdue() -> None:
    """From the third day of a quarter, its sheet must be out."""
    q4 = a.update(
        PublishedRates.empty(), a.workbook_quarters(E2026, LINKED), date(2026, 12, 3)
    )
    check("mid-quarter", a.overdue(q4, date(2026, 12, 20)), [])
    check("second day", a.overdue(q4, date(2027, 1, 2)), [])
    found = a.overdue(q4, date(2027, 1, 3))
    check("third day: missing", len(found), 1)
    check("names the quarter", "2027-Q1" in found[0], True)
    q1 = a.update(q4, a.workbook_quarters(E2026_Q1, LINKED), date(2026, 12, 31))
    check("out", a.overdue(q1, date(2027, 1, 3)), [])
    portale_only = PublishedRates.empty().observe(
        date(2027, 1, 2), values_of(date(2026, 10, 1)), "2 Jan.csv"
    )
    check(
        "the Portale's values do not count",
        len(a.overdue(portale_only, date(2027, 1, 3))),
        1,
    )


def test_archive() -> None:
    """A workbook is kept only when its content changes."""
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder) / "arera-smt"
        first = a.archive(root, date(2026, 12, 3), LINKED, E2026)
        check(
            "first kept",
            None if first is None else first.name,
            "20261203_E2026-smt.xlsx",
        )
        check("same content", a.archive(root, date(2026, 12, 4), LINKED, E2026), None)
        later = a.archive(root, date(2026, 12, 31), LINKED, E2026_Q1)
        check(
            "new content",
            None if later is None else later.name,
            "20261231_E2026-smt.xlsx",
        )
        other = a.archive(root, date(2026, 12, 31), f"{FOLDER}E2027-smt.xlsx", E2026)
        check("another name is kept apart", other is not None, True)
        check("files", len(list(root.iterdir())), 3)


def test_main() -> None:
    """The archive is written, its Portale values taken over; problems write nothing."""
    portale = PublishedRates.empty().observe(
        date(2026, 11, 27),
        {
            C.ASOS_EUR_KWH: D("0.031515"),
            C.EXCISE_EUR_KWH: D("0.0227"),
            C.VAT_RATE: D("0.1"),
        },
        "PO_Parametri_Mercato_Libero_E_20261127.csv",
    )
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        output = root / "regulated_values.json"
        raw = root / "arera-smt"
        argv = ["--output", str(output), "--archive", str(raw)]
        a.write(output, portale)
        december = site({a.PAGE: PAGE, LINKED: E2026})

        check("first run", a.main([*argv, "--today", "2026-12-03"], december), 0)
        written = output.read_text("utf-8")
        archive = PublishedRates.from_dict(json.loads(written))
        asos = next(
            item
            for item in archive.entries
            if item.component is C.ASOS_EUR_KWH and item.valid_from == date(2026, 10, 1)
        )
        check(
            "ARERA takes over the Portale's value",
            asos.source,
            f"ARERA, sheet 'ott-dic 2026' of {LINKED}",
        )
        check(
            "which keeps the day it was first seen", asos.first_seen, date(2026, 11, 27)
        )
        lines = a.changes(portale, archive)
        check(
            "the change says the value is confirmed",
            "confirmed asos_eur_kwh 2026-10-01..2026-12-31: 0.031515" in lines,
            True,
        )
        check(
            "and the rest is added",
            "added tutela_pd_eur_kwh 2026-10-01..2026-12-31: 0.01773" in lines,
            True,
        )
        excise = next(
            item for item in archive.entries if item.component is C.EXCISE_EUR_KWH
        )
        check("the Portale's excise stays", excise.from_arera, False)
        check(
            "four quarters of sixteen values, plus the Portale's two",
            len(archive.entries),
            4 * 16 + 2,
        )
        check(
            "workbook kept",
            [f.name for f in raw.iterdir()],
            ["20261203_E2026-smt.xlsx"],
        )

        check("next day", a.main([*argv, "--today", "2026-12-04"], december), 0)
        check("unchanged", output.read_text("utf-8") == written, True)

        broken = site(
            {
                a.PAGE: PAGE,
                LINKED: workbook(
                    {"ott-dic 2026": sheet_2026(4, change=lambda s: s.update(J20=0.3))}
                ),
            }
        )
        check(
            "a workbook that cannot be trusted",
            a.main([*argv, "--today", "2026-12-05"], broken),
            1,
        )
        check("nothing written", output.read_text("utf-8") == written, True)
        check("nothing kept", len(list(raw.iterdir())), 1)
        check("ARERA down", a.main([*argv, "--today", "2026-12-05"], site({})), 1)

        new_year = site({a.PAGE: PAGE, LINKED: E2026_Q1})
        check("the new quarter", a.main([*argv, "--today", "2026-12-31"], new_year), 0)
        archive = PublishedRates.from_dict(json.loads(output.read_text("utf-8")))
        q1 = [item for item in archive.entries if item.valid_from == date(2027, 1, 1)]
        check("sixteen values for 2027-Q1", len(q1), 16)
        check("all from ARERA", all(item.from_arera for item in q1), True)

    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        argv = ["--output", str(root / "out.json"), "--archive", str(root / "raw")]

        def no_page(url: str) -> bytes:
            if url == a.PAGE:
                raise a.UpdateError("HTTP Error 503")
            return site({f"{FOLDER}E2026-smt.xlsx": E2026})(url)

        check(
            "no page: the usual names, but 2027-Q1 is late",
            a.main([*argv, "--today", "2027-01-03"], no_page),
            3,
        )


def main() -> int:
    """Run every case and report."""
    for test in (
        test_number,
        test_sheet,
        test_bad_sheets,
        test_problems,
        test_urls,
        test_collect,
        test_overdue,
        test_archive,
        test_main,
    ):
        test()
    if _failures:
        print(f"\n{len(_failures)} check(s) failed")
        return 1
    print("\nAll checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
