# SPDX-License-Identifier: GPL-3.0-or-later
"""The updater of the offers/ folder. Run as a script:

    python3 tests/test_update_offers.py

Nothing is downloaded: the daily files of the Portale are built here from the
real offers in tests/fixtures/portale_offerte_20261121.xml, and served by a
fake download keyed by URL.

The runs read the names of the suppliers shipped in tools/supplier_names.json;
none of them is a supplier of the fixture, so they change no label there.
"""

import contextlib
import copy
import io
import json
import os
import re
import shutil
import sys
import tempfile
import tracemalloc
from datetime import date, timedelta
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parents[1] / "tools"))

import update_offers as u

from engine.catalogue import INDEX_FILE, shard_key
from engine.contract import Contract

FIXTURE = Path(__file__).parent / "fixtures" / "portale_offerte_20261121.xml"
NAMESPACE = "http://www.acquirenteunico.it/schemas/SII_AU/OffertaRetail/01"
SOURCE = "Portale Offerte (ARERA / Acquirente Unico), open data"
_failures: list[str] = []


def check(what: str, actual: object, expected: object) -> None:
    """Compare a value with the expected one."""
    ok = actual == expected
    print(f"{'PASS' if ok else 'FAIL'}  {what}: {actual!r}, expected {expected!r}")
    if not ok:
        _failures.append(what)


# --- Daily files ----------------------------------------------------------------

BLOCKS: dict[str, str] = dict(
    re.findall(
        r"<!-- (\w+) -->\s*(<offerta>.*?</offerta>)",
        FIXTURE.read_text(encoding="utf-8"),
        re.S,
    )
)
AJO = "030205ESVFL10XXXLEGGERXULTRA1026"
TIERS = "000208ESFML04XX000IEDOSTPN261130"
NEW = "020536ESFML01XXOTT2026FSEPAD1226"
BUSINESS = "020536ESFML01XXOTT2026FSEPAD9999"
OLD = "020536ESFML01XXOTT2026FSEPAD0926"


def renamed(case: str, code: str) -> str:
    """The offer of `case` under another code."""
    return re.sub(r"<COD_OFFERTA>.*?<", f"<COD_OFFERTA>{code}<", BLOCKS[case], count=1)


def daily(*offers: str) -> bytes:
    """A daily file of the Portale holding the given offers."""
    body = "\n".join(offers)
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        f'<ListaOfferteMercatoLibero xmlns="{NAMESPACE}">\n{body}\n'
        "</ListaOfferteMercatoLibero>\n"
    ).encode()


DAY_1 = daily(*BLOCKS.values())
# The next day: the tiered offer is withdrawn, Ajo raises its spread, a new
# offer appears, and an offer for other uses is ignored.
DAY_2 = daily(
    *(
        block.replace("<PREZZO>0.050</PREZZO>", "<PREZZO>0.060</PREZZO>")
        for case, block in BLOCKS.items()
        if case != "tiers"
    ),
    renamed("fixed_mono", NEW),
    renamed("fixed_mono", BUSINESS).replace("<TIPO_CLIENTE>01<", "<TIPO_CLIENTE>02<"),
)
# An older day: the tiered offer at another price, and an offer gone since.
DAY_0 = daily(
    BLOCKS["tiers"].replace("0.179300", "0.169300"),
    renamed("fixed_mono", OLD),
)
TRUNCATED = daily(BLOCKS["fixed_mono"], BLOCKS["green"])


class Portale:
    """A fake download: the files it holds, by URL; 404 for the others."""

    def __init__(self, files: dict[date, bytes]) -> None:
        """Serve `files`, one per day."""
        self.files = {u.file_url(day): data for day, data in files.items()}
        self.asked: list[str] = []

    def __call__(self, url: str) -> bytes:
        """Return the file at `url`, or raise as a 404 does."""
        self.asked.append(url)
        if url not in self.files:
            raise u.NotFoundError(f"404 for {url}")
        return self.files[url]


def run(output: Path, portale: Portale, *args: str) -> tuple[int, str, str]:
    """Run the updater; return the exit status, stdout and stderr."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        status = u.main(["--output", str(output), *args], get=portale)
    return status, out.getvalue(), err.getvalue()


# --- The folder -------------------------------------------------------------------


def index(folder: Path) -> dict[str, Any]:
    """Read index.json."""
    return json.loads((folder / INDEX_FILE).read_text(encoding="utf-8"))


def offers(folder: Path) -> dict[str, Any]:
    """Every offer of the folder, by code, read file by file."""
    found: dict[str, Any] = {}
    for path in sorted(folder.glob("*.json")):
        if path.name != INDEX_FILE:
            found.update(json.loads(path.read_text(encoding="utf-8"))["offers"])
    return found


def shard(code: str) -> str:
    """The name of the file that holds `code`."""
    return f"{shard_key(code, 2)}.json"


def every_file(folder: Path) -> list[Path]:
    """Every file of the folder and of its subfolders."""
    return sorted(path for path in folder.rglob("*") if path.is_file())


def contents(folder: Path) -> dict[str, bytes]:
    """Every file of the folder and of its subfolders, by path within it."""
    return {
        path.relative_to(folder).as_posix(): path.read_bytes()
        for path in every_file(folder)
    }


def top(files: dict[str, Any]) -> dict[str, Any]:
    """The entries of `files` at the top of the folder: the offers and the index."""
    return {name: value for name, value in files.items() if "/" not in name}


def age(folder: Path) -> None:
    """Set every file of the folder to the epoch, to tell later which are written."""
    for path in every_file(folder):
        os.utime(path, ns=(0, 0))


def written(folder: Path) -> set[str]:
    """The files written since age(), by path within the folder."""
    return {
        path.relative_to(folder).as_posix()
        for path in every_file(folder)
        if path.stat().st_mtime_ns != 0
    }


# The list of offers by supplier, in the suppliers/ subfolder.
LISTING = "suppliers"
LISTING_INDEX = f"{LISTING}/index.json"
AJO_VAT = "03839870924"
IREN_VAT = "01178580997"
ENERMED_VAT = "03111940924"
NOVA_VAT = "02616630022"


def listed(folder: Path, name: str) -> dict[str, Any]:
    """Read one file of the suppliers/ subfolder."""
    return json.loads((folder / LISTING / name).read_text(encoding="utf-8"))


# --- The backfill that held the whole archive ---------------------------------------
#
# The backfill before it worked one file at a time, kept as the reference the
# current one must match byte for byte.


def reference_folder(folder: Path, init: bool) -> dict[str, Any] | None:
    """The whole archive in memory."""
    head = u.read_index(folder, init)
    if head is None:
        return None
    found: dict[str, Any] = {}
    for name in sorted(u.shard_names(folder)):
        found.update(u.read_shard(folder / name))
    return {
        "schema_version": 2,
        "source": SOURCE,
        "updated": head["updated"],
        "file": head["file"],
        "offers": found,
    }


def reference(output: Path, portale: Portale, *args: str) -> tuple[int, str, str]:
    """Run --backfill FROM:TO [--init] as the backfill holding the archive did."""
    first, last = u.date_range(args[0])
    init = "--init" in args
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            names = u.read_names(u.NAMES)
            old = reference_folder(output, init)
            data = old
            missing: list[str] = []
            unreadable: list[str] = []
            day = first
            while day <= last:
                try:
                    raw = portale(u.file_url(day))
                except u.NotFoundError:
                    missing.append(day.isoformat())
                else:
                    try:
                        data = u.merged(data, day, u.read_day(raw))
                    except u.UpdateError as error:
                        unreadable.append(f"{day} ({error})")
                day += timedelta(days=1)
            if missing:
                print(f"Missing: {', '.join(missing)}", file=sys.stderr)
            if unreadable:
                print(f"Unreadable: {', '.join(unreadable)}", file=sys.stderr)
            if data is None:
                raise u.UpdateError(f"no daily file from {first} to {last}")
            lines = u.changes(old, data)
            done = u.write_all(output, u.files(data))
            done |= u.write_listing(output / LISTING, u.listing(data, names))
        except (u.UpdateError, ValueError) as error:
            print(f"Not updated: {error}", file=sys.stderr)
            return 1, out.getvalue(), err.getvalue()
        if not done:
            print("No change.")
        else:
            print("\n".join(lines) if lines else "Updated.")
    return 0, out.getvalue(), err.getvalue()


def shuffled(folder: Path) -> None:
    """Rewrite one file of the folder with its keys in another order and indented.

    A run holding the whole archive rewrote every file as it writes them; the
    backfill must too.
    """
    path = folder / shard(AJO)
    data = json.loads(path.read_text(encoding="utf-8"))
    for item in data["offers"].values():
        item["contract"] = dict(reversed(item["contract"].items()))
    path.write_text(json.dumps(data, indent=4), encoding="utf-8")


# --- Tests ------------------------------------------------------------------------


def test_url() -> None:
    """The daily files live in one folder per month, its month not padded."""
    check(
        "URL of a daily file",
        u.file_url(date(2026, 11, 21)),
        "https://www.ilportaleofferte.it/portaleOfferte/resources/opendata/csv/"
        "offerteML/2026_11/PO_Offerte_E_MLIBERO_20261121.xml",
    )
    # The folder of March is 2026_3, while the file name pads the month:
    # 2026_03 answers 404 (checked on the Portale on 22 November 2026).
    check(
        "URL of a daily file in a month before October",
        u.file_url(date(2026, 3, 5)),
        "https://www.ilportaleofferte.it/portaleOfferte/resources/opendata/csv/"
        "offerteML/2026_3/PO_Offerte_E_MLIBERO_20260305.xml",
    )


def test_daily(root: Path) -> None:
    """Day after day: added, changed and withdrawn offers."""
    folder = root / "offers"
    portale = Portale({date(2026, 11, 21): DAY_1, date(2026, 11, 22): DAY_2})

    # A daily run never starts an archive on its own: with the index lost it
    # would keep the offers of one day only.
    status, out, err = run(folder, portale, "--today", "2026-11-21")
    check("no archive: status", status, 1)
    check("no archive: said", INDEX_FILE in err and "--init" in err, True)
    check("no archive: nothing created", folder.exists(), False)

    status, out, err = run(folder, portale, "--today", "2026-11-21", "--init")
    check("first day: status", status, 0)
    check(
        "first day: index",
        index(folder),
        {
            "schema_version": 2,
            "source": SOURCE,
            "updated": "2026-11-21",
            "file": "PO_Offerte_E_MLIBERO_20261121.xml",
            "shards": {"hash": "sha256", "digits": 2},
            "offers": 18,
            "on_sale": 18,
        },
    )
    data = offers(folder)
    check("first day: domestic offers", len(data), 18)
    check("first day: one line per offer", out.count("added "), 18)
    check(
        "first day: one file per hash, only where there are offers",
        set(top(contents(folder))) - {INDEX_FILE},
        {shard(code) for code in data},
    )
    suppliers = listed(folder, "index.json")
    check("first day: list of suppliers, schema", suppliers["schema_version"], 1)
    check("first day: list of suppliers, source", suppliers["source"], SOURCE)
    check("first day: list of suppliers, updated", suppliers["updated"], "2026-11-21")
    check(
        "first day: one supplier per VAT number",
        set(suppliers["suppliers"]),
        {item["info"]["vat_number"] for item in data.values()},
    )
    check(
        "first day: a supplier in the list",
        suppliers["suppliers"][AJO_VAT],
        {
            "label": "ajoenergia.it",
            "ceased": None,
            "offers": 1,
            "on_sale": 1,
            "last_seen": None,
        },
    )
    check(
        "first day: a supplier with two offers",
        suppliers["suppliers"][NOVA_VAT]["offers"],
        2,
    )
    check(
        "first day: one file per supplier",
        {name for name in contents(folder) if name.startswith(f"{LISTING}/")},
        {LISTING_INDEX} | {f"{LISTING}/{vat}.json" for vat in suppliers["suppliers"]},
    )
    nova = listed(folder, f"{NOVA_VAT}.json")
    check("first day: supplier file, schema", nova["schema_version"], 1)
    check("first day: supplier file, VAT number", nova["vat_number"], NOVA_VAT)
    check(
        "first day: supplier file, an offer",
        nova["offers"]["025434ESFFL15XX00000001054940126"],
        {
            "name": "ENERWEB ENERGIA SENZA SORPRESE - bioraria",
            "first_seen": "2026-11-21",
            "last_seen": None,
            "status": "complete",
            "residence": "all",
            "price_type": "fixed",
            "time_bands": "f1_f23",
            "dual": False,
        },
    )
    check("first day: supplier file, both offers", len(nova["offers"]), 2)
    entry = data[AJO]
    check("first day: first seen", entry["first_seen"], "2026-11-21")
    check("first day: on sale", entry["last_seen"], None)
    check("first day: converter", entry["converter"], u.CONVERTER)
    check("first day: status of the offer", entry["status"], "complete")
    check("first day: supplier", entry["info"]["supplier"], "ajoenergia.it")
    check("first day: power limit", entry["info"]["power_max_kw"], 6.0)
    check("first day: valid to", entry["info"]["valid_to"], "2026-11-22T23:59:59")
    check("first day: spread", entry["contract"]["energy_price"]["f1"], 0.05)

    age(folder)
    status, out, err = run(folder, portale, "--today", "2026-11-22")
    check("second day: status", status, 0)
    head = index(folder)
    check("second day: updated", head["updated"], "2026-11-22")
    check("second day: file", head["file"], "PO_Offerte_E_MLIBERO_20261122.xml")
    check("second day: offers counted", head["offers"], 19)
    check("second day: on sale counted", head["on_sale"], 18)
    data = offers(folder)
    check("second day: offers kept", len(data), 19)
    check("second day: other uses left out", BUSINESS in data, False)
    # Ajo changed its spread only: nothing of its line in the list changed.
    check(
        "second day: only the indexes and the files that changed are written",
        written(folder),
        {
            INDEX_FILE,
            shard(AJO),
            shard(TIERS),
            shard(NEW),
            LISTING_INDEX,
            f"{LISTING}/{IREN_VAT}.json",
            f"{LISTING}/{ENERMED_VAT}.json",
        },
    )
    suppliers = listed(folder, "index.json")["suppliers"]
    check(
        "second day: list updated",
        listed(folder, "index.json")["updated"],
        "2026-11-22",
    )
    check(
        "second day: a supplier with its only offer withdrawn",
        suppliers[IREN_VAT],
        {
            "label": "irenlucegas.it",
            "ceased": None,
            "offers": 1,
            "on_sale": 0,
            "last_seen": "2026-11-21",
        },
    )
    check(
        "second day: a supplier with a new offer", suppliers[ENERMED_VAT]["offers"], 2
    )
    check(
        "second day: the withdrawn offer in its supplier file",
        listed(folder, f"{IREN_VAT}.json")["offers"][TIERS],
        {
            "name": "IREN SOTTOCASA LUCE NEW",
            "first_seen": "2026-11-21",
            "last_seen": "2026-11-21",
            "status": "partial",
            "residence": "all",
            "price_type": "fixed",
            "time_bands": "mono",
            "dual": False,
        },
    )
    check("withdrawn: last seen", data[TIERS]["last_seen"], "2026-11-21")
    check("withdrawn: kept as it was", data[TIERS]["status"], "partial")
    check("changed: new spread", data[AJO]["contract"]["energy_price"]["f1"], 0.06)
    check("changed: first seen kept", data[AJO]["first_seen"], "2026-11-21")
    check("added: first seen", data[NEW]["first_seen"], "2026-11-22")
    check(
        "reported",
        sorted(out.split("\n")[:-1]),
        sorted(
            [
                f"added {NEW} FISSA SMART",
                f"changed {AJO} AJO LEGGERISSIMA ULTRA",
                f"withdrawn {TIERS} IREN SOTTOCASA LUCE NEW",
            ]
        ),
    )

    age(folder)
    status, out, err = run(folder, portale, "--today", "2026-11-22")
    check("same day again: status", status, 0)
    check("same day again: no change", out, "No change.\n")
    check("same day again: nothing on stderr", err, "")
    check("same day again: nothing written", written(folder), set())

    status, out, _ = run(folder, portale, "--today", "2026-11-24")
    check("no file today: the latest of the days before", status, 0)
    check("no file today: no change", out, "No change.\n")
    check(
        "no file today: days tried, newest first",
        portale.asked[-3:],
        [u.file_url(date(2026, 11, day)) for day in (24, 23, 22)],
    )

    for item in data.values():
        if item["contract"] is not None:
            Contract.from_dict(item["contract"])
    print(f"PASS  every stored contract validates ({len(data)})")


def test_format(root: Path) -> None:
    """One line per offer, so a daily commit touches only what changed."""
    folder = root / "offers"
    run(folder, Portale({date(2026, 11, 21): DAY_1}), "--today", "2026-11-21", "--init")
    text = (folder / shard(AJO)).read_text(encoding="utf-8")
    lines = text.split("\n")
    data = json.loads(text)
    check("shard: header", lines[:2], ["{", '  "schema_version": 2,'])
    check(
        "shard: 3 of header, one per offer, 2 closing, final newline",
        len(lines),
        3 + len(data["offers"]) + 2 + 1,
    )
    codes = [line.split('"')[1] for line in lines if line.startswith('    "')]
    check("shard: offers sorted by code", codes, sorted(data["offers"]))
    check("shard: ends with a newline", text.endswith("}\n"), True)
    for name, raw in contents(folder).items():
        check(f"{name}: UTF-8, not escaped", b"\\u" in raw, False)
    head = (folder / INDEX_FILE).read_text(encoding="utf-8")
    check("index: ends with a newline", head.endswith("}\n"), True)
    check("index: one key per line", head.count("\n") > 7, True)

    model = u.merged(None, date(2026, 11, 21), u.read_day(DAY_1))
    check(
        "the folder is what files() returns",
        {name: raw.decode() for name, raw in top(contents(folder)).items()},
        u.files(model),
    )
    check(
        "the suppliers folder is what listing() returns",
        {
            name.removeprefix(f"{LISTING}/"): raw.decode()
            for name, raw in contents(folder).items()
            if name.startswith(f"{LISTING}/")
        },
        u.listing(model, u.read_names(u.NAMES)),
    )

    # The list, like the offers: one line per supplier and per offer.
    text = (folder / LISTING_INDEX).read_text(encoding="utf-8")
    lines = text.split("\n")
    data = json.loads(text)
    check(
        "list of suppliers: header",
        lines[:5],
        [
            "{",
            '  "schema_version": 1,',
            f'  "source": "{SOURCE}",',
            '  "updated": "2026-11-21",',
            '  "suppliers": {',
        ],
    )
    check(
        "list of suppliers: 5 of header, one per supplier, 2 closing, final newline",
        len(lines),
        5 + len(data["suppliers"]) + 2 + 1,
    )
    vats = [line.split('"')[1] for line in lines if line.startswith('    "')]
    check("list of suppliers: sorted by VAT number", vats, sorted(data["suppliers"]))
    text = (folder / LISTING / f"{NOVA_VAT}.json").read_text(encoding="utf-8")
    lines = text.split("\n")
    data = json.loads(text)
    check(
        "supplier file: header",
        lines[:4],
        [
            "{",
            '  "schema_version": 1,',
            f'  "vat_number": "{NOVA_VAT}",',
            '  "offers": {',
        ],
    )
    check(
        "supplier file: 4 of header, one per offer, 2 closing, final newline",
        len(lines),
        4 + len(data["offers"]) + 2 + 1,
    )
    codes = [line.split('"')[1] for line in lines if line.startswith('    "')]
    check("supplier file: sorted by code", codes, sorted(data["offers"]))


def test_refusals(root: Path) -> None:
    """Nothing is written when the file is missing, broken or too short."""
    folder = root / "offers"
    run(folder, Portale({date(2026, 11, 21): DAY_1}), "--today", "2026-11-21", "--init")
    before = contents(folder)

    def untouched(what: str) -> None:
        check(f"{what}: untouched", contents(folder), before)

    status, out, err = run(folder, Portale({}), "--today", "2026-11-23")
    check("no file in 4 days: status", status, 1)
    check("no file in 4 days: said", "Not updated" in err, True)
    untouched("no file in 4 days")

    broken = Portale({date(2026, 11, 22): b"<html>Service unavailable</html"})
    status, out, err = run(folder, broken, "--today", "2026-11-22")
    check("broken XML: status", status, 1)
    check("broken XML: said", "not valid XML" in err, True)
    check(
        "broken XML: the file named",
        "PO_Offerte_E_MLIBERO_20261122.xml" in err,
        True,
    )
    check("broken XML: nothing on stdout", out, "")
    untouched("broken XML")

    short = Portale({date(2026, 11, 22): TRUNCATED})
    status, _, err = run(folder, short, "--today", "2026-11-22")
    check("half the offers gone: status", status, 1)
    check("half the offers gone: said", "2 of 18" in err, True)
    untouched("half the offers gone")

    head = index(folder)
    head["schema_version"] = 1
    (folder / INDEX_FILE).write_text(json.dumps(head), encoding="utf-8")
    before = contents(folder)
    status, _, err = run(
        folder, Portale({date(2026, 11, 22): DAY_2}), "--today", "2026-11-22"
    )
    check("another schema: status", status, 1)
    check("another schema: said", "unsupported schema" in err, True)
    untouched("another schema")


def test_backfill(root: Path) -> None:
    """Past days fill the archive; the newest content wins."""
    folder = root / "offers"
    portale = Portale(
        {
            date(2026, 11, 19): DAY_0,
            date(2026, 11, 21): DAY_1,
            date(2026, 11, 22): DAY_2,
        }
    )
    status, out, err = run(
        folder, portale, "--backfill", "2026-11-20:2026-11-22", "--init"
    )
    check("backfill: status", status, 0)
    check("backfill: missing days listed", "Missing: 2026-11-20" in err, True)
    check("backfill: updated to the last day", index(folder)["updated"], "2026-11-22")
    check(
        "backfill: list of suppliers written",
        listed(folder, "index.json")["suppliers"][IREN_VAT]["last_seen"],
        "2026-11-21",
    )
    data = offers(folder)
    check("backfill: withdrawn", data[TIERS]["last_seen"], "2026-11-21")
    check("backfill: changed", data[AJO]["contract"]["energy_price"]["f1"], 0.06)

    status, out, err = run(folder, portale, "--backfill", "2026-11-19:2026-11-19")
    check("older day: status", status, 0)
    check("older day: gone offer reported", f"added {OLD} FISSA SMART" in out, True)
    head = index(folder)
    check("older day: updated unchanged", head["updated"], "2026-11-22")
    check("older day: offers counted", head["offers"], 20)
    check("older day: on sale unchanged", head["on_sale"], 18)
    data = offers(folder)
    tiers = data[TIERS]
    check("older day: first seen moves back", tiers["first_seen"], "2026-11-19")
    check("older day: last seen unchanged", tiers["last_seen"], "2026-11-21")
    check(
        "older day: newer content kept", tiers["contract"]["energy_price"]["f0"], 0.1793
    )
    old = data[OLD]
    check(
        "older day: gone offer archived",
        (old["first_seen"], old["last_seen"]),
        ("2026-11-19", "2026-11-19"),
    )
    check("older day: Ajo untouched", data[AJO]["first_seen"], "2026-11-21")
    check(
        "older day: the gone offer listed under its supplier",
        listed(folder, f"{ENERMED_VAT}.json")["offers"][OLD]["last_seen"],
        "2026-11-19",
    )

    status, _, err = run(root / "fresh", portale, "--backfill", "2026-11-21:2026-11-22")
    check("backfill with no archive: status", status, 1)
    check("backfill with no archive: said", "--init" in err, True)
    check("backfill with no archive: nothing created", (root / "fresh").exists(), False)

    # The Portale serves some past days as an empty file: the day is
    # listed and skipped, the others are read.
    gaps = root / "gaps"
    portale = Portale(
        {
            date(2026, 11, 20): b"",
            date(2026, 11, 21): DAY_1,
            date(2026, 11, 22): DAY_2,
        }
    )
    status, out, err = run(
        gaps, portale, "--backfill", "2026-11-20:2026-11-22", "--init"
    )
    check("empty day: status", status, 0)
    check("empty day: listed", "Unreadable: 2026-11-20 (" in err, True)
    check("empty day: the other days read", index(gaps)["updated"], "2026-11-22")

    status, _, err = run(
        root / "empty",
        Portale({date(2026, 11, 20): b""}),
        "--backfill",
        "2026-11-20:2026-11-20",
        "--init",
    )
    check("only empty days: status", status, 1)
    check("only empty days: nothing written", (root / "empty").exists(), False)

    status, _, _ = run(
        root / "none", Portale({}), "--backfill", "2026-11-01:2026-11-02", "--init"
    )
    check("backfill with no file at all: status", status, 1)
    check(
        "backfill with no file at all: nothing written", (root / "none").exists(), False
    )


def test_backfill_same(root: Path) -> None:
    """The backfill writes what the backfill holding the archive wrote."""
    # Ajo comes back at its first price after a day at another one, the tiered
    # offer leaves and comes back, a day is missing and one cannot be read.
    days = {
        date(2026, 11, 16): DAY_0,
        date(2026, 11, 17): DAY_1,
        date(2026, 11, 18): DAY_2,
        date(2026, 11, 20): b"",
        date(2026, 11, 21): DAY_1,
        date(2026, 11, 22): DAY_2,
        date(2026, 11, 23): DAY_2,
        date(2026, 11, 24): DAY_1,
    }
    portale = Portale(days)
    daily_run = Portale({date(2026, 11, 22): DAY_2})
    cases: list[tuple[str, list[tuple[str, ...]], tuple[str, ...]]] = [
        ("new archive", [], ("2026-11-15:2026-11-24", "--init")),
        ("one day", [], ("2026-11-21:2026-11-21", "--init")),
        (
            "older and newer days",
            [("--today", "2026-11-22", "--init")],
            ("2026-11-16:2026-11-24",),
        ),
        (
            "older days only",
            [("--today", "2026-11-22", "--init")],
            ("2026-11-16:2026-11-21",),
        ),
        (
            "same day again",
            [("--today", "2026-11-22", "--init")],
            ("2026-11-22:2026-11-22",),
        ),
        (
            "file rewritten in another order",
            [("--today", "2026-11-22", "--init"), ("shuffle",)],
            ("2026-11-23:2026-11-23",),
        ),
        ("no archive", [], ("2026-11-21:2026-11-22",)),
        ("only an empty day", [], ("2026-11-20:2026-11-20", "--init")),
    ]
    for what, before, args in cases:
        start = root / what / "start"
        for step in before:
            if step == ("shuffle",):
                shuffled(start)
            else:
                run(start, daily_run, *step)
        new, old = root / what / "new", root / what / "old"
        for folder in (new, old):
            if start.exists():
                shutil.copytree(start, folder)
        # The messages name the folder: the same name for both.
        got = [
            str(part).replace(str(new), "FOLDER")
            for part in run(new, portale, "--backfill", *args)
        ]
        expected = [
            str(part).replace(str(old), "FOLDER")
            for part in reference(old, portale, *args)
        ]
        check(f"same backfill, {what}: status and output", got == expected, True)
        mine = contents(new) if new.exists() else {}
        theirs = contents(old) if old.exists() else {}
        check(
            f"same backfill, {what}: files that differ",
            sorted(
                name
                for name in mine.keys() | theirs.keys()
                if mine.get(name) != theirs.get(name)
            ),
            [],
        )
        check(f"same backfill, {what}: files written", len(mine), len(theirs))


def test_backfill_memory(root: Path) -> None:
    """A backfill does not hold the archive: its memory is a share of it."""
    model = u.merged(None, date(2026, 11, 21), u.read_day(DAY_1))["offers"]
    archive: dict[str, Any] = {}
    for number in range(1000):
        for code, item in model.items():
            archive[f"{code[:-6]}{number:06d}"] = copy.deepcopy(item)
    folder = root / "offers"
    u.write_all(
        folder,
        u.files(
            {
                "updated": "2026-11-21",
                "file": u.file_name(date(2026, 11, 21)),
                "offers": archive,
            }
        ),
    )
    del archive

    tracemalloc.start()
    reference_folder(folder, False)
    whole = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()

    tracemalloc.start()
    status, _, _ = run(
        folder,
        Portale({date(2026, 11, 22): DAY_2}),
        "--backfill",
        "2026-11-22:2026-11-22",
    )
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    check("backfill memory: status", status, 0)
    print(
        f"      archive {whole // 2**20} MB in memory, backfill peak {peak // 2**20} MB"
    )
    check("backfill memory: under 60% of the archive", peak < whole * 0.6, True)


def test_convert(root: Path) -> None:
    """The offers.json of schema 1 becomes the folder a daily run would write."""
    model = u.merged(None, date(2026, 11, 21), u.read_day(DAY_1))
    model = u.merged(model, date(2026, 11, 22), u.read_day(DAY_2))
    old = root / "offers.json"
    old.write_text(
        json.dumps({**model, "schema_version": 1}, ensure_ascii=False),
        encoding="utf-8",
    )

    folder = root / "offers"
    status, out, err = run(folder, Portale({}), "--convert", str(old))
    check("convert: status", status, 0)
    check("convert: said", "19 offers" in out, True)
    check(
        "convert: same files as the daily runs",
        {name: raw.decode() for name, raw in contents(folder).items()},
        {
            **u.files(model),
            **{
                f"{LISTING}/{name}": text
                for name, text in u.listing(model, u.read_names(u.NAMES)).items()
            },
        },
    )

    before = contents(folder)
    status, _, err = run(folder, Portale({}), "--convert", str(old))
    check("convert over an archive: status", status, 1)
    check("convert over an archive: said", INDEX_FILE in err, True)
    check("convert over an archive: untouched", contents(folder), before)

    newer = root / "newer.json"
    newer.write_text(json.dumps({**model, "schema_version": 2}), encoding="utf-8")
    status, _, err = run(root / "other", Portale({}), "--convert", str(newer))
    check("convert another schema: status", status, 1)
    check("convert another schema: said", "unsupported schema" in err, True)
    check("convert another schema: nothing created", (root / "other").exists(), False)


def test_domain() -> None:
    """The site of a supplier, as the Portale spells it, becomes a domain."""
    for url, expected in (
        ("https://ajoenergia.it/", "ajoenergia.it"),
        ("www.enel.it", "enel.it"),
        ("HTTPS://WWW.Secondo.IT:443/offerte?x=1", "secondo.it"),
        # Seen on the Portale: the scheme typed twice, a trailing dot.
        ("https://https://www.miogas.it/", "miogas.it"),
        ("http://https://www.sija.it/", "sija.it"),
        ("tuasrl.com.", "tuasrl.com"),
        ("eurogas@eurogas.com", "eurogas.com"),
        # Not a site at all.
        ("https://None", ""),
        ("https://", ""),
        ("", ""),
        (None, ""),
    ):
        check(f"domain of {url!r}", u.domain(url), expected)


def model_offers() -> dict[str, Any]:
    """The offers of two days, as merged() keeps them."""
    model = u.merged(None, date(2026, 11, 21), u.read_day(DAY_1))
    return u.merged(model, date(2026, 11, 22), u.read_day(DAY_2))


def like(model: dict[str, Any], code: str, **changes: Any) -> dict[str, Any]:
    """A copy of the offer `code` of `model`, with the given fields changed.

    A field of the offer information goes by its own name; first_seen,
    last_seen and status are fields of the offer itself.
    """
    item = copy.deepcopy(model["offers"][code])
    for name, value in changes.items():
        if name in ("first_seen", "last_seen", "status"):
            item[name] = value
        else:
            item["info"][name] = value
    if item["status"] == "unsupported":
        item["contract"] = None
    return item


def test_listing() -> None:
    """Which offers are listed, and the label of each supplier."""
    model = model_offers()
    x, y, z = "11111111111", "22222222222", "33333333333"
    extra = {
        # Three sites over time: the most recent offer with a site names it.
        "X_OLD": like(
            model,
            AJO,
            vat_number=x,
            supplier_url="https://https://www.vecchio.it/",
            first_seen="2026-01-01",
            last_seen="2026-06-30",
        ),
        "X_ON_SALE": like(
            model,
            AJO,
            vat_number=x,
            supplier_url="www.primo.it",
            first_seen="2026-02-01",
        ),
        "X_NEWEST": like(
            model,
            AJO,
            vat_number=x,
            supplier_url="HTTPS://WWW.Secondo.IT:443/offerte",
            first_seen="2026-07-01",
        ),
        "X_NO_SITE": like(
            model, AJO, vat_number=x, supplier_url=None, first_seen="2026-11-01"
        ),
        # No site in any offer: the name of the file, or nothing.
        "Y_1": like(
            model,
            AJO,
            vat_number=y,
            supplier_url="https://None",
            first_seen="2025-01-01",
            last_seen="2025-12-31",
        ),
        "Z_1": like(
            model,
            AJO,
            vat_number=z,
            supplier_url=None,
            first_seen="2024-01-01",
            last_seen="2024-03-31",
        ),
        # Left out: unsupported, or a VAT number that cannot name a file.
        "W_1": like(model, AJO, vat_number="44444444444", status="unsupported"),
        "X_UNSUPPORTED": like(model, AJO, vat_number=x, status="unsupported"),
        "NO_VAT": like(model, AJO, vat_number=""),
        "BAD_VAT": like(model, AJO, vat_number="IT/123"),
    }
    data = {**model, "offers": {**model["offers"], **extra}}
    names = {
        y: {"name": "SOCIETA Y S.R.L.", "ceased": "2025-12-31"},
        # A name never replaces a site; a cessation is shown all the same.
        AJO_VAT: {"name": "AJO SOCIETA", "ceased": None},
        "06655971007": {"name": "ENEL SOCIETA", "ceased": "2026-01-31"},
    }
    texts = u.listing(data, names)
    suppliers = json.loads(texts["index.json"])["suppliers"]

    check(
        "list: updated as the offers",
        json.loads(texts["index.json"])["updated"],
        "2026-11-22",
    )
    check(
        "list: label from the newest offer with a site",
        suppliers[x],
        {
            "label": "secondo.it",
            "ceased": None,
            "offers": 4,
            "on_sale": 3,
            "last_seen": None,
        },
    )
    check(
        "list: no site, the name of the file",
        suppliers[y],
        {
            "label": "SOCIETA Y S.R.L.",
            "ceased": "2025-12-31",
            "offers": 1,
            "on_sale": 0,
            "last_seen": "2025-12-31",
        },
    )
    check("list: no site and no name, no label", suppliers[z]["label"], "")
    check("list: a site wins over a name", suppliers[AJO_VAT]["label"], "ajoenergia.it")
    check(
        "list: ceased even with a site",
        (suppliers["06655971007"]["label"], suppliers["06655971007"]["ceased"]),
        ("enel.it", "2026-01-31"),
    )
    check(
        "list: a supplier of unsupported offers only, left out",
        "44444444444" in suppliers,
        False,
    )
    check("list: no VAT number, left out", "" in suppliers, False)
    check(
        "list: a VAT number that is not a file name, left out",
        "IT/123" in suppliers,
        False,
    )
    check(
        "list: one file per supplier listed",
        set(texts),
        {"index.json"} | {f"{vat}.json" for vat in suppliers},
    )
    x_offers = json.loads(texts[f"{x}.json"])["offers"]
    check(
        "list: unsupported offers left out of the supplier file",
        sorted(x_offers),
        ["X_NEWEST", "X_NO_SITE", "X_OLD", "X_ON_SALE"],
    )
    check(
        "list: partial offers kept",
        json.loads(texts[f"{IREN_VAT}.json"])["offers"][TIERS]["status"],
        "partial",
    )
    check(
        "list: a dual offer",
        json.loads(texts[f"{x}.json"])["offers"]["X_OLD"]["dual"],
        False,
    )
    dual = {
        **data,
        "offers": {
            **data["offers"],
            "X_DUAL": like(model, AJO, vat_number=x, single=False),
        },
    }
    check(
        "list: an offer sold with gas is dual",
        json.loads(u.listing(dual, names)[f"{x}.json"])["offers"]["X_DUAL"]["dual"],
        True,
    )


def refused(root: Path, text: str) -> str:
    """The error read_names() gives for a file holding `text`; '' if none."""
    path = root / "names.json"
    path.write_text(text, encoding="utf-8")
    try:
        u.read_names(path)
    except u.UpdateError as err:
        return str(err)
    return ""


def test_names(root: Path) -> None:
    """The names of the suppliers with no site, kept by hand."""
    good = {
        "schema_version": 1,
        "source": "a source",
        "suppliers": {
            "01708930431": {"name": "CAST ENERGIE S.R.L.", "ceased": "2022-06-30"},
            "12121910017": {"name": "ENERGY PROSUMER"},
        },
    }
    path = root / "good.json"
    path.write_text(json.dumps(good), encoding="utf-8")
    check(
        "names: read, a missing cessation is None",
        u.read_names(path),
        {
            "01708930431": {"name": "CAST ENERGIE S.R.L.", "ceased": "2022-06-30"},
            "12121910017": {"name": "ENERGY PROSUMER", "ceased": None},
        },
    )

    def bad(what: str, change: dict[str, Any], said: str) -> None:
        data = copy.deepcopy(good)
        data.update(change)
        error = refused(root, json.dumps(data))
        check(f"names refused: {what}", said in error and "names.json" in error, True)

    bad("another schema", {"schema_version": 2}, "schema")
    bad("no suppliers", {"suppliers": []}, "suppliers")
    bad(
        "a VAT number of 10 digits",
        {"suppliers": {"0170893043": {"name": "X"}}},
        "0170893043",
    )
    bad("an empty name", {"suppliers": {"01708930431": {"name": " "}}}, "01708930431")
    bad(
        "a cessation not ISO",
        {"suppliers": {"01708930431": {"name": "X", "ceased": "30/06/2022"}}},
        "30/06/2022",
    )
    bad(
        "a key misspelled",
        {"suppliers": {"01708930431": {"nmae": "X"}}},
        "nmae",
    )
    error = refused(root, "{ not JSON")
    check("names refused: not JSON", "names.json" in error, True)
    try:
        u.read_names(root / "missing.json")
    except u.UpdateError as err:
        check("names refused: missing file", "missing.json" in str(err), True)
    else:
        check("names refused: missing file", "accepted", "refused")

    shipped = u.read_names(u.NAMES)
    check("shipped names: the suppliers with no site", len(shipped), 11)
    check(
        "shipped names: the one that ceased",
        shipped["01708930431"],
        {"name": "CAST ENERGIE S.R.L.", "ceased": "2022-06-30"},
    )
    check(
        "shipped names: every other one active",
        [vat for vat, item in shipped.items() if item["ceased"] is not None],
        ["01708930431"],
    )


def test_listing_runs(root: Path) -> None:
    """The list follows the archive, whatever happened to the subfolder."""
    folder = root / "offers"
    portale = Portale({date(2026, 11, 21): DAY_1})
    run(folder, portale, "--today", "2026-11-21", "--init")
    before = contents(folder)

    # The first run after this change finds an archive with no list.
    for path in every_file(folder / LISTING):
        path.unlink()
    (folder / LISTING).rmdir()
    status, out, err = run(folder, portale, "--today", "2026-11-21")
    check("no list yet: status", status, 0)
    check("no list yet: written, with no offer changed", out, "Updated.\n")
    check("no list yet: the same as a full run", contents(folder), before)

    stale = folder / LISTING / "99999999999.json"
    stale.write_text("{}\n", encoding="utf-8")
    status, out, err = run(folder, portale, "--today", "2026-11-21")
    check("a supplier no longer in the archive: status", status, 0)
    check(
        "a supplier no longer in the archive: its file removed", stale.exists(), False
    )
    check(
        "a supplier no longer in the archive: the rest as before",
        contents(folder),
        before,
    )

    broken = root / "names.json"
    broken.write_text('{"schema_version": 2}', encoding="utf-8")
    status, out, err = run(
        folder,
        Portale({date(2026, 11, 22): DAY_2}),
        "--today",
        "2026-11-22",
        "--names",
        str(broken),
    )
    check("broken names: status", status, 1)
    check("broken names: said", "names.json" in err, True)
    check("broken names: nothing written", contents(folder), before)


def main() -> int:
    """Run every test and report."""
    for plain in (test_url, test_domain, test_listing):
        try:
            plain()
        except Exception as err:  # a crash is a failed test, not the end of the run
            print(f"FAIL  {plain.__name__}: {type(err).__name__}: {err}")
            _failures.append(plain.__name__)
    # The tests that write files take a folder of their own.
    for test in (
        test_daily,
        test_format,
        test_refusals,
        test_backfill,
        test_backfill_same,
        test_backfill_memory,
        test_convert,
        test_names,
        test_listing_runs,
    ):
        with tempfile.TemporaryDirectory() as folder:
            try:
                test(Path(folder))
            except Exception as err:  # a crash is a failed test, not the end of the run
                print(f"FAIL  {test.__name__}: {type(err).__name__}: {err}")
                _failures.append(test.__name__)
    if _failures:
        print(f"\n{len(_failures)} check(s) failed")
        return 1
    print("\nAll checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
