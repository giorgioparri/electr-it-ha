#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Update regulated_values.json from ARERA's tables of the maggior tutela.

Run by a scheduled workflow, not by Home Assistant. ARERA publishes the
economic conditions of the Servizio di maggior tutela in a workbook linked
from its page "Prezzi e tariffe" ("clienti vulnerabili"): one sheet per
quarter ("gen-mar 2027"), newest first, with every quarter since July 2024.
A sheet holds the regulated service prices (PE, PD, PCV, DISPbt, PPE), the
network tariffs (sigma1-3, UC3, UC6) and the system charges (ASOS, ARIM), for
residents and for the others; no taxes. Those values go to the archive kept
by engine.published_rates, where they win over the Portale's.

The workbook changes name from one year to the next, and not when its data
does: the quarter of January 2026 came out on 31 December 2025 in
E2025-3_smt.xlsx. So the workbooks linked from the page come first, then the
last address that worked and the usual names. A quarter is taken from the
first workbook that has it.

A sheet is read by its labels, not by fixed cells, and its quarter comes from
the sheet's name and title: the header of a block has been seen naming the
quarter before. Every value is checked before anything is written: ARERA's
own totals, the residents against the others, plausible bounds, and the
built-in table where it covers the quarter. Each workbook whose content
changes is kept as it is, in a folder of its own, since ARERA removes the old
ones.

Exit status:

- 0: the archive is up to date (written or unchanged);
- 1: no workbook could be read, or a value cannot be trusted: nothing is
  written;
- 3: the archive was written, but the sheet of the running quarter is still
  missing from its third day.

Usage: python3 tools/update_arera_regulated.py [--output PATH]
       [--archive FOLDER] [--today YYYY-MM-DD]

Standard library only.
"""

import argparse
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPOSITORY / "custom_components" / "electr_it_ha"))

from update_portale_parameters import write  # noqa: E402
from xlsx import Row, WorkbookError, column_number, sheets  # noqa: E402

from engine.published_rates import (  # noqa: E402
    ARERA_SOURCE_PREFIX,
    PublishedRates,
    PublishedRatesError,
    quarter_bounds,
)
from engine.regulated import Component, Rate, read_builtin  # noqa: E402

OUTPUT = Path("regulated_values.json")
ARCHIVE = Path("arera-smt")
ARERA = "https://www.arera.it"
PAGE = f"{ARERA}/area-operatori/prezzi-e-tariffe"
FOLDER = f"{ARERA}/fileadmin/area_operatori/prezzi_e_tariffe/"
USUAL_NAMES = ("E{year}-smt.xlsx", "E{year}_smt.xlsx")
USER_AGENT = (
    "electrITHA regulated values (+https://github.com/giorgioparri/electr-it-ha)"
)
TIMEOUT_SECONDS = 60

# From this day of a quarter (the first is 1), its sheet should be out.
OVERDUE_FROM_DAY = 3

_C = Component

_ENERGY, _FIXED, _POWER = "quota energia", "quota fissa", "quota potenza"
_ROWS = (_ENERGY, _FIXED, _POWER)
_BANDS = ("fascia unica", "fascia f1", "fascia f23")
# The headers of the columns read, upper case as the comparison makes them.
_PRICES = ("PE", "PD", "PCV", "DISPBT", "PPE")
_NETWORK = ("Σ1", "Σ2", "Σ3", "UC3", "UC6")
_SYSTEM = ("ASOS", "ARIM")
_SALE_TOTAL = "MATERIA ENERGIA"
_NETWORK_TOTAL = "TRASPORTO E GESTIONE DEL CONTATORE"
_SYSTEM_TOTAL = "ONERI DI SISTEMA"

_SHEET = re.compile(r"\s*(gen-mar|apr-giu|lug-set|ott-dic)\s+(\d{4})\s*")
_SHEET_QUARTERS = {"gen-mar": 1, "apr-giu": 2, "lug-set": 3, "ott-dic": 4}
_TITLE = re.compile(r"([a-z]+)\s*-\s*([a-z]+)\s+(\d{4})")
_TITLE_QUARTERS = {
    ("gennaio", "marzo"): 1,
    ("aprile", "giugno"): 2,
    ("luglio", "settembre"): 3,
    ("ottobre", "dicembre"): 4,
}

# (row, header) in the residents' block -> component. PE is split by band
# and read apart; the others' fixed ASOS quota is read from their block.
CELLS: dict[tuple[str, str], Component] = {
    (_ENERGY, "PD"): _C.TUTELA_PD_EUR_KWH,
    (_ENERGY, "PPE"): _C.TUTELA_PPE_EUR_KWH,
    (_FIXED, "PCV"): _C.TUTELA_PCV_EUR_POD_YEAR,
    (_FIXED, "DISPBT"): _C.DISP_BT_EUR_POD_YEAR,
    (_FIXED, "Σ1"): _C.NETWORK_FIXED_EUR_POD_YEAR,
    (_POWER, "Σ2"): _C.NETWORK_POWER_EUR_KW_YEAR,
    (_ENERGY, "Σ3"): _C.NETWORK_ENERGY_EUR_KWH,
    (_ENERGY, "UC3"): _C.UC3_EUR_KWH,
    (_ENERGY, "UC6"): _C.UC6_EUR_KWH,
    (_POWER, "UC6"): _C.UC6_POWER_EUR_KW_YEAR,
    (_ENERGY, "ASOS"): _C.ASOS_EUR_KWH,
    (_ENERGY, "ARIM"): _C.ARIM_EUR_KWH,
}
PE_BANDS = (
    _C.TUTELA_PE_MONO_EUR_KWH,
    _C.TUTELA_PE_F1_EUR_KWH,
    _C.TUTELA_PE_F23_EUR_KWH,
)
COMPONENTS = frozenset((*CELLS.values(), *PE_BANDS, _C.ASOS_NON_RESIDENT_EUR_POD_YEAR))

# Values outside these bounds are reading errors, not tariffs.
BOUNDS: dict[Component, tuple[Decimal, Decimal]] = {
    _C.TUTELA_PE_MONO_EUR_KWH: (Decimal(0), Decimal(1)),
    _C.TUTELA_PE_F1_EUR_KWH: (Decimal(0), Decimal(1)),
    _C.TUTELA_PE_F23_EUR_KWH: (Decimal(0), Decimal(1)),
    _C.TUTELA_PD_EUR_KWH: (Decimal("-0.05"), Decimal("0.2")),
    _C.TUTELA_PPE_EUR_KWH: (Decimal("-0.1"), Decimal("0.1")),
    _C.TUTELA_PCV_EUR_POD_YEAR: (Decimal(0), Decimal(200)),
    _C.DISP_BT_EUR_POD_YEAR: (Decimal(-50), Decimal(50)),
    _C.NETWORK_FIXED_EUR_POD_YEAR: (Decimal(0), Decimal(100)),
    _C.NETWORK_POWER_EUR_KW_YEAR: (Decimal(0), Decimal(100)),
    _C.NETWORK_ENERGY_EUR_KWH: (Decimal(0), Decimal("0.1")),
    _C.UC3_EUR_KWH: (Decimal(0), Decimal("0.05")),
    _C.UC6_EUR_KWH: (Decimal(0), Decimal("0.01")),
    _C.UC6_POWER_EUR_KW_YEAR: (Decimal(0), Decimal(10)),
    _C.ASOS_EUR_KWH: (Decimal(0), Decimal("0.2")),
    _C.ARIM_EUR_KWH: (Decimal(0), Decimal("0.05")),
    _C.ASOS_NON_RESIDENT_EUR_POD_YEAR: (Decimal(0), Decimal(500)),
}

type Fetch = Callable[[str], bytes]


class UpdateError(Exception):
    """A workbook cannot be read, or what it says cannot be trusted."""


class NotFoundError(UpdateError):
    """ARERA has no file at that address."""


def fetch(url: str) -> bytes:
    """Download `url`; NotFoundError on 404, UpdateError on any other failure."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            return response.read()
    except urllib.error.HTTPError as err:
        if err.code == 404:
            raise NotFoundError(f"{url}: not published") from err
        raise UpdateError(f"cannot download {url}: {err}") from err
    except (urllib.error.URLError, TimeoutError) as err:
        raise UpdateError(f"cannot download {url}: {err}") from err


# --- Reading a sheet -----------------------------------------------------------


def number(text: str, places: int = 6) -> Decimal | None:
    """Read a cell: None for "-" or empty, else the value to `places` decimals.

    Excel keeps numbers as binary floats ("0.0027600000000000003"): the noise
    is cut, but a value that really has more decimals is refused.
    """
    cleaned = text.strip()
    if cleaned in ("", "-"):
        return None
    try:
        value = Decimal(cleaned)
    except InvalidOperation:
        raise UpdateError(f"'{text}' is not a number") from None
    if not value.is_finite():
        raise UpdateError(f"'{text}' is not a number")
    rounded = value.quantize(Decimal(1).scaleb(-places))
    if abs(value - rounded) > Decimal("1e-12"):
        raise UpdateError(f"'{text}' has more than {places} decimals")
    normal = rounded.normalize()
    if normal.as_tuple().exponent > 0:
        return normal.quantize(Decimal(1))
    return normal


def _label(text: str) -> str:
    return " ".join(text.split()).lower()


@dataclass(frozen=True, slots=True)
class Block:
    """The block of a sheet for residents, or for the others."""

    rows: dict[str, Row]  # _ENERGY, _FIXED, _POWER -> the row
    columns: dict[str, str]  # header, upper case -> column letters
    bands: dict[str, tuple[str, str, str]]  # "PE", _SALE_TOTAL -> by band

    def cell(self, row: str, header: str) -> str:
        """Return the text of a cell, by its row and the header of its column."""
        return self.rows[row].get(self.columns[header], "")

    def band(self, header: str, position: int) -> str:
        """Return the text of the energy cell of one band of `header`."""
        return self.rows[_ENERGY].get(self.bands[header][position], "")


def read_block(rows: list[Row], what: str) -> Block:
    """Find the header, the bands under it and the three rows of a block."""
    needed = {*_PRICES, *_NETWORK, *_SYSTEM, _SALE_TOTAL}
    position = next(
        (
            n
            for n, row in enumerate(rows)
            if needed <= {text.strip().upper() for text in row.values()}
        ),
        None,
    )
    if position is None:
        raise UpdateError(f"{what}: no header with {', '.join(sorted(needed))}")
    header = rows[position]
    columns = {text.strip().upper(): column for column, text in header.items()}
    if len(columns) != len(header):
        raise UpdateError(f"{what}: a header repeats")
    subheader = next(
        (
            row
            for row in rows[position + 1 :]
            if sum(_label(text) in _BANDS for text in row.values()) >= len(_BANDS)
        ),
        None,
    )
    if subheader is None:
        raise UpdateError(f"{what}: no fascia unica, F1 and F23 under the header")
    starts = sorted(column_number(column) for column in header)
    bands: dict[str, tuple[str, str, str]] = {}
    for name in ("PE", _SALE_TOTAL):
        first = column_number(columns[name])
        end = next((start for start in starts if start > first), 10**6)
        found = {
            _label(text): column
            for column, text in subheader.items()
            if first <= column_number(column) < end
        }
        if not set(_BANDS) <= set(found):
            raise UpdateError(f"{what}: '{name}' is not split by band")
        bands[name] = (found[_BANDS[0]], found[_BANDS[1]], found[_BANDS[2]])
    labelled: dict[str, Row] = {}
    for row in rows[position + 1 :]:
        first_text = _label(next(iter(row.values()), ""))
        for label in _ROWS:
            if first_text.startswith(label):
                if label in labelled:
                    raise UpdateError(f"{what}: two '{label}' rows")
                labelled[label] = row
    missing = [label for label in _ROWS if label not in labelled]
    if missing:
        raise UpdateError(f"{what}: no '{', '.join(missing)}' row")
    return Block(labelled, columns, bands)


def totals(block: Block, what: str) -> list[str]:
    """Check ARERA's own totals of a block against the values they add up.

    A total that is off means a column was read in the wrong place.
    """
    found: list[str] = []

    def zero(text: str) -> Decimal:
        return number(text) or Decimal(0)

    def compare(name: str, total: str, parts: Iterable[str]) -> None:
        added = sum((zero(part) for part in parts), Decimal(0))
        if abs(zero(total) - added) > Decimal("0.000001"):
            found.append(
                f"{what}: {name} is {zero(total)}, its parts add up to {added}"
            )

    for position, band in enumerate(_BANDS):
        compare(
            f"{_SALE_TOTAL.lower()}, {band}",
            block.band(_SALE_TOTAL, position),
            (
                block.band("PE", position),
                block.cell(_ENERGY, "PD"),
                block.cell(_ENERGY, "PPE"),
            ),
        )
    compare(
        f"{_SALE_TOTAL.lower()}, {_FIXED}",
        block.cell(_FIXED, _SALE_TOTAL),
        (block.cell(_FIXED, "PCV"), block.cell(_FIXED, "DISPBT")),
    )
    for total, headers in ((_NETWORK_TOTAL, _NETWORK), (_SYSTEM_TOTAL, _SYSTEM)):
        if total not in block.columns:
            found.append(f"{what}: no '{total.lower()}' column")
            continue
        for row in _ROWS:
            compare(
                f"{total.lower()}, {row}",
                block.cell(row, total),
                (block.cell(row, header) for header in headers),
            )
    return found


def quarter_of(name: str, rows: list[Row]) -> date | None:
    """Return the first day of a sheet's quarter, or None for another sheet.

    The name ("ott-dic 2026") must agree with the title of the sheet
    ("Ottobre - Dicembre 2026").
    """
    match = _SHEET.fullmatch(name.lower())
    if match is None:
        return None
    quarter, year = _SHEET_QUARTERS[match.group(1)], int(match.group(2))
    titles: set[tuple[int | None, int]] = set()
    for row in rows[:12]:
        for text in row.values():
            title = _TITLE.fullmatch(_label(text))
            if title is not None:
                key = (title.group(1), title.group(2))
                titles.add((_TITLE_QUARTERS.get(key), int(title.group(3))))
    if titles != {(quarter, year)}:
        raise UpdateError(f"sheet '{name}': its title does not name its quarter")
    return date(year, 3 * quarter - 2, 1)


def sheet_values(name: str, rows: list[Row]) -> dict[Component, Decimal]:
    """Read the values of a quarter's sheet; UpdateError when one is doubtful."""
    what = f"sheet '{name}'"

    def starts(test: Callable[[str], bool]) -> int | None:
        return next(
            (
                n
                for n, row in enumerate(rows)
                if any(test(_label(text)) for text in row.values())
            ),
            None,
        )

    others = starts(lambda text: "diverse dalla residenza" in text)
    residents = starts(
        lambda text: "residenza anagrafica" in text and "diverse" not in text
    )
    if residents is None or others is None or residents > others:
        raise UpdateError(f"{what}: no block for residents followed by the others")
    first = read_block(rows[residents:others], f"{what}, residents")
    second = read_block(rows[others:], f"{what}, others")

    def value(text: str, places: int) -> Decimal:
        read = number(text, places)
        if read is None:
            raise UpdateError(f"{what}: a value is missing")
        return read

    values: dict[Component, Decimal] = {}
    for position, component in enumerate(PE_BANDS):
        values[component] = value(first.band("PE", position), 6)
    for (row, header), component in CELLS.items():
        places = 6 if component.value.endswith("_eur_kwh") else 4
        values[component] = value(first.cell(row, header), places)
    values[_C.ASOS_NON_RESIDENT_EUR_POD_YEAR] = value(second.cell(_FIXED, "ASOS"), 4)

    found = totals(first, f"{what}, residents") + totals(second, f"{what}, others")
    if number(first.cell(_FIXED, "ASOS")):
        found.append(f"{what}: residents with a fixed ASOS quota")
    for block, who in ((first, "residents"), (second, "others")):
        if number(block.cell(_FIXED, "ARIM")):
            found.append(f"{what}: {who} with a fixed ARIM quota")
    for position, band in enumerate(_BANDS):
        a, b = number(first.band("PE", position)), number(second.band("PE", position))
        if a != b:
            found.append(f"{what}: PE {band}, residents {a}, others {b}")
    for row in _ROWS:
        for header in (*_PRICES[1:], *_NETWORK, *_SYSTEM):
            if row == _FIXED and header in _SYSTEM:
                continue
            a, b = number(first.cell(row, header)), number(second.cell(row, header))
            if a != b:
                found.append(f"{what}: {header}, {row}: residents {a}, others {b}")
    if found:
        raise UpdateError("; ".join(found))
    return values


@dataclass(frozen=True, slots=True)
class Quarter:
    """The values of one quarter, and where they were read."""

    start: date
    values: dict[Component, Decimal]
    sheet: str
    url: str

    @property
    def source(self) -> str:
        """The source the archive keeps for these values."""
        return f"{ARERA_SOURCE_PREFIX}sheet '{self.sheet}' of {self.url}"


def workbook_quarters(data: bytes, url: str) -> list[Quarter]:
    """Read every quarter of a workbook."""
    try:
        found = sheets(data)
    except WorkbookError as err:
        raise UpdateError(f"{url}: {err}") from err
    quarters: list[Quarter] = []
    for name, rows in found:
        start = quarter_of(name, rows)
        if start is not None:
            quarters.append(Quarter(start, sheet_values(name, rows), name.strip(), url))
    if not quarters:
        raise UpdateError(f"{url}: no sheet of a quarter")
    return quarters


# --- Checks -------------------------------------------------------------------


def problems(quarters: Iterable[Quarter], builtin: tuple[Rate, ...]) -> list[str]:
    """Return what makes the values untrustworthy (empty when they are sound).

    Besides plausible bounds, the single-rate PE lies between F1 and F23, of
    which it is an average, and where the built-in table, checked by hand,
    covers a quarter, ARERA's workbook must say the same.
    """
    found: list[str] = []
    for quarter in quarters:
        what = f"sheet '{quarter.sheet}'"
        values = quarter.values
        for component, value in sorted(values.items()):
            low, high = BOUNDS[component]
            if not low <= value <= high:
                found.append(f"{what}: {component} {value} is outside {low}..{high}")
            known = next(
                (
                    rate.value
                    for rate in builtin
                    if rate.component is component
                    and rate.valid_from <= quarter.start <= rate.valid_to
                ),
                None,
            )
            if known is not None and known != value:
                found.append(
                    f"{what}: {component} {value}, the built-in table says {known}"
                )
        mono, f1, f23 = (values[component] for component in PE_BANDS)
        if not min(f1, f23) <= mono <= max(f1, f23):
            found.append(f"{what}: PE {mono} is not between F1 {f1} and F23 {f23}")
    return found


def overdue(published: PublishedRates, today: date) -> list[str]:
    """Return what of the running quarter should be out by `today` but is not."""
    start, _ = quarter_bounds(today)
    if (today - start).days + 1 < OVERDUE_FROM_DAY:
        return []
    have = {
        item.component
        for item in published.entries
        if item.valid_from == start and item.from_arera
    }
    missing = sorted(component.value for component in COMPONENTS - have)
    if missing:
        quarter = f"{start:%Y}-Q{(start.month - 1) // 3 + 1}"
        return [f"no sheet of ARERA for {quarter}: {', '.join(missing)}"]
    return []


# --- Downloading --------------------------------------------------------------


def _tidy(url: str) -> str:
    """Collapse repeated slashes in the path, as ARERA's links have them."""
    parts = urllib.parse.urlsplit(url)
    return parts._replace(path=re.sub(r"/{2,}", "/", parts.path)).geturl()


def workbook_urls(page: bytes, today: date, published: PublishedRates) -> list[str]:
    """Return the workbooks to read, in order: linked, last read, usual names."""
    linked = re.findall(
        rb"""href=["']([^"']*smt[^"']*\.xlsx)["']""", page, flags=re.IGNORECASE
    )
    urls = [urllib.parse.urljoin(PAGE, link.decode()) for link in linked]
    last = max(
        (item for item in published.entries if item.from_arera),
        key=lambda item: (item.valid_from, item.first_seen),
        default=None,
    )
    if last is not None and " of " in last.source:
        urls.append(last.source.rsplit(" of ", 1)[1])
    urls += [
        f"{FOLDER}{name.format(year=year)}"
        for year in (today.year + 1, today.year, today.year - 1)
        for name in USUAL_NAMES
    ]
    return list(dict.fromkeys(_tidy(url) for url in urls))


def read_workbooks(get: Fetch, urls: Iterable[str]) -> list[tuple[str, bytes]]:
    """Download the workbooks that exist; UpdateError on any other failure."""
    found: list[tuple[str, bytes]] = []
    for url in urls:
        try:
            found.append((url, get(url)))
        except NotFoundError:
            continue
    if not found:
        raise UpdateError("no ARERA workbook could be downloaded")
    return found


def collect(workbooks: Iterable[tuple[str, bytes]]) -> list[Quarter]:
    """Read the workbooks; a quarter comes from the first one that has it."""
    by_start: dict[date, Quarter] = {}
    for url, data in workbooks:
        for quarter in workbook_quarters(data, url):
            by_start.setdefault(quarter.start, quarter)
    return [by_start[start] for start in sorted(by_start)]


def archive(folder: Path, day: date, url: str, data: bytes) -> Path | None:
    """Keep a workbook when it differs from the last copy kept of it."""
    name = urllib.parse.urlsplit(url).path.rsplit("/", 1)[-1]
    kept = sorted(folder.glob(f"*_{name}")) if folder.is_dir() else []
    if kept and kept[-1].read_bytes() == data:
        return None
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{day:%Y%m%d}_{name}"
    path.write_bytes(data)
    return path


# --- Command line -------------------------------------------------------------


def changes(old: PublishedRates, new: PublishedRates) -> list[str]:
    """Describe the difference between two archives, one line per value."""
    before = {(item.component, item.valid_from): item for item in old.entries}
    lines = []
    for item in new.entries:
        previous = before.get((item.component, item.valid_from))
        if previous == item:
            continue
        period = f"{item.valid_from}..{item.valid_to}"
        if previous is None:
            lines.append(f"added {item.component} {period}: {item.value}")
        elif previous.value == item.value:
            lines.append(f"confirmed {item.component} {period}: {item.value}")
        else:
            lines.append(
                f"changed {item.component} {period}: {previous.value} -> {item.value}"
            )
    return lines


def update(
    old: PublishedRates, quarters: Iterable[Quarter], day: date
) -> PublishedRates:
    """Give every quarter read its values in the archive."""
    new = old
    for quarter in quarters:
        new = new.observe_arera(day, quarter.start, quarter.values, quarter.source)
    return new


def main(argv: list[str] | None = None, get: Fetch = fetch) -> int:
    """Update the archive; see the module docstring for the exit status."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--output", type=Path, default=OUTPUT)
    parser.add_argument("--archive", type=Path, default=ARCHIVE)
    parser.add_argument("--today", type=date.fromisoformat, default=date.today())
    args = parser.parse_args(argv)

    try:
        old = PublishedRates.empty()
        if args.output.exists():
            old = PublishedRates.from_dict(json.loads(args.output.read_text("utf-8")))
        try:
            page = get(PAGE)
        except UpdateError as err:
            print(f"The page could not be read, trying the usual names: {err}")
            page = b""
        workbooks = read_workbooks(get, workbook_urls(page, args.today, old))
        quarters = collect(workbooks)
        found = problems(quarters, read_builtin())
        if found:
            raise UpdateError("; ".join(found))
        new = update(old, quarters, args.today)
    except (UpdateError, PublishedRatesError, ValueError) as err:
        print(f"Not updated: {err}", file=sys.stderr)
        return 1

    for url, data in workbooks:
        print(f"Read {url}.")
        kept = archive(args.archive, args.today, url, data)
        if kept is not None:
            print(f"Kept {kept.name}.")
    if new is old:
        print("No change.")
    else:
        write(args.output, new)
        print("\n".join(changes(old, new)))
    missing = overdue(new, args.today)
    if missing:
        print(f"Overdue: {'; '.join(missing)}", file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
