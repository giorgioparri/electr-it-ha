#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Update the offers/ folder from the open data of the Portale Offerte.

Run by a scheduled workflow, not by Home Assistant. Every day the Portale
Offerte (ARERA, Acquirente Unico) publishes the electricity offers of the free
market as one XML file, kept in a folder per month. This reads the file of the
day, converts every offer for households with engine/offers.py, and merges
the result into the offers/ folder, laid out as engine/catalogue.py reads it:
index.json, plus one file per first two hex digits of the hash of the code.

- an offer keeps the date it was first seen; while it is on sale its
  "last_seen" is null, and once it leaves the Portale it records the last day
  it was there. Withdrawn offers stay, for the bills that still carry their
  code;
- the content of an offer is the one of the most recent day it was seen.

The daily update works one file of the folder at a time, so that its memory
stays low on a small machine, and writes only the files that changed, the
index last. A run stopped half way leaves the index of the day before, and
running the same day again completes it.

With --backfill, the daily files of a range of days are read in order, to
fill the archive once; days with no file, or with a file that cannot be read
(the Portale serves some past days as an empty file), are listed and skipped.
A backfill keeps in memory only the dates and a fingerprint of the content of
every offer: each day it rewrites only the files of the folder where an offer
changes, in a temporary folder, and the folder itself is written once all the
days are read, the index last. Its memory stays close to the daily update's,
so it can run on the same small machine; the temporary folder takes at most
the size of the folder on disk. A run stopped half way writes nothing.

Every run also writes the list of the offers by supplier, in the suppliers/
subfolder, for the configuration screens that let a user pick a supplier,
then an offer:

- suppliers/index.json: one line per supplier, by VAT number, with the label
  to show, its cessation if known, how many offers it has, how many are on
  sale, and the last day one of them was seen;
- suppliers/<VAT number>.json: one line per offer of that supplier, with what
  tells two offers apart (name, dates, residence, kind of price, time bands,
  sold with gas or not), not the contract.

The label is the domain of the site of the supplier's most recent offer that
states one; failing that, the name kept by hand in tools/supplier_names.json,
which also records the suppliers known to have ceased. Unsupported offers are
left out: they have no contract to set up. The list is rebuilt from the whole
archive at every run, so a run that changes no offer still writes it when it
is missing or out of date.

A missing index.json stops both, unless --init says to start a new archive:
an index lost by mistake must not turn the archive into the offers of one day.

With --convert, the offers.json of schema 1 (one file for every offer) is
split into a new folder once.

Exit status: 0 when the folder is up to date (written or unchanged); 1 when
nothing could be read, or what was read cannot be trusted: nothing is written.

Usage:
    python3 tools/update_offers.py [--output DIR] [--names FILE]
        [--today YYYY-MM-DD] [--init]
    python3 tools/update_offers.py [--output DIR] [--names FILE]
        --backfill FROM:TO [--init]
    python3 tools/update_offers.py [--output DIR] [--names FILE]
        --convert offers.json

Standard library only.
"""

import argparse
import hashlib
import io
import json
import os
import re
import sys
import tempfile
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from collections import defaultdict
from collections.abc import Callable
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

REPOSITORY = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPOSITORY / "custom_components" / "electr_it_ha"))

from engine.catalogue import (  # noqa: E402
    HASH,
    INDEX_FILE,
    SCHEMA_VERSION,
    CatalogueIndex,
    shard_key,
)
from engine.offers import Conversion, OfferInfo, convert, parse_offers  # noqa: E402

OUTPUT = Path("offers")
# Hex digits of the hash that name a file: 256 files of about 300 KB each.
DIGITS = 2
# The schema of the single offers.json that --convert reads.
OLD_SCHEMA_VERSION = 1
# Bump when engine/offers.py converts differently: the archive records, for
# each offer, the converter that produced it. 2: a component stated at zero no
# longer makes an offer partial.
CONVERTER = 2
SOURCE = "Portale Offerte (ARERA / Acquirente Unico), open data"
PORTALE = (
    "https://www.ilportaleofferte.it/portaleOfferte/resources/opendata/csv/offerteML"
)
# The list of the offers by supplier: a subfolder of the folder, with a schema
# of its own.
LISTING = "suppliers"
LISTING_SCHEMA_VERSION = 1
# The names of the suppliers whose offers state no site, kept by hand.
NAMES = REPOSITORY / "tools" / "supplier_names.json"
NAMES_SCHEMA_VERSION = 1
USER_AGENT = "electrITHA offers (+https://github.com/giorgioparri/electr-it-ha)"
TIMEOUT_SECONDS = 120

# Days before today to look back to when today's file is not out yet.
LOOK_BACK_DAYS = 3
# A file holding less than this share of the offers on sale is not trusted.
MIN_SHARE = Decimal("0.5")

type Fetch = Callable[[str], bytes]
type Entry = dict[str, Any]


class UpdateError(Exception):
    """A file cannot be read, or what it says cannot be trusted."""


class NotFoundError(UpdateError):
    """The Portale has no file at that address."""


def fetch(url: str) -> bytes:
    """Download `url`; NotFoundError on 404, UpdateError on any other failure."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            return response.read()
    except urllib.error.HTTPError as err:
        if err.code == 404:
            raise NotFoundError(f"no file at {url}") from err
        raise UpdateError(f"cannot download {url}: {err}") from err
    except (urllib.error.URLError, TimeoutError) as err:
        raise UpdateError(f"cannot download {url}: {err}") from err


def file_name(day: date) -> str:
    """The name of the daily file of `day`."""
    return f"PO_Offerte_E_MLIBERO_{day:%Y%m%d}.xml"


def file_url(day: date) -> str:
    """The address of the daily file of `day`.

    The folder of a month does not pad it (2026_3), the file name does
    (20260305): a padded folder answers 404.
    """
    return f"{PORTALE}/{day.year}_{day.month}/{file_name(day)}"


# --- Conversion -----------------------------------------------------------------


def _plain(value: Any) -> Any:
    """Turn the values of an OfferInfo into JSON ones."""
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, tuple):
        return list(value)
    return value


def info_dict(info: OfferInfo) -> dict[str, Any]:
    """The offer information, as stored."""
    return {
        name: _plain(getattr(info, name)) for name in info.__slots__ if name != "code"
    }


def entry(conversion: Conversion) -> Entry:
    """What is stored for one offer, apart from the dates it was seen."""
    contract = conversion.contract
    return {
        "converter": CONVERTER,
        "info": info_dict(conversion.info),
        "status": conversion.status.value,
        "problems": list(conversion.problems),
        "warnings": list(conversion.warnings),
        "contract": None if contract is None else contract.to_dict(),
    }


def read_day(data: bytes) -> dict[str, Entry]:
    """Convert the household offers of one daily file, by code."""
    offers: dict[str, Entry] = {}
    try:
        for offer in parse_offers(io.BytesIO(data)):
            if offer.info.domestic and offer.info.code:
                offers[offer.info.code] = entry(convert(offer))
    except ET.ParseError as err:
        raise UpdateError(f"the file is not valid XML: {err}") from err
    if not offers:
        raise UpdateError("the file holds no offer for households")
    return offers


# --- Merging -------------------------------------------------------------------


def on_sale(data: dict[str, Any] | None) -> set[str]:
    """The codes on sale on the day `data` was updated."""
    if data is None:
        return set()
    return {code for code, item in data["offers"].items() if item["last_seen"] is None}


def merged(
    old: dict[str, Any] | None, day: date, fresh: dict[str, Entry]
) -> dict[str, Any]:
    """Merge the offers of `day` into the file; `old` is not modified."""
    offers: dict[str, Entry] = {
        code: dict(item) for code, item in (old["offers"] if old else {}).items()
    }
    updated = date.fromisoformat(old["updated"]) if old else None
    forward = updated is None or day >= updated
    iso = day.isoformat()

    for code, content in fresh.items():
        item = offers.get(code)
        if item is None:
            offers[code] = {
                "first_seen": iso,
                "last_seen": None if forward else iso,
                **content,
            }
            continue
        item["first_seen"] = min(item["first_seen"], iso)
        if forward:
            item["last_seen"] = None
            item.update(content)
        elif item["last_seen"] is not None and iso >= item["last_seen"]:
            item["last_seen"] = iso
            item.update(content)

    if forward and updated is not None and day > updated:
        for code in on_sale(old) - fresh.keys():
            offers[code]["last_seen"] = updated.isoformat()

    return {
        "schema_version": SCHEMA_VERSION,
        "source": SOURCE,
        "updated": iso if forward else old["updated"],
        "file": file_name(day) if forward else old["file"],
        "offers": dict(sorted(offers.items())),
    }


def changes(old: dict[str, Any] | None, new: dict[str, Any]) -> list[str]:
    """Describe what changed, one line per offer."""
    before = old["offers"] if old else {}
    lines: list[str] = []
    for code, item in new["offers"].items():
        name = item["info"]["name"]
        previous = before.get(code)
        if previous is None:
            lines.append(f"added {code} {name}")
        elif previous["last_seen"] is None and item["last_seen"] is not None:
            lines.append(f"withdrawn {code} {name}")
        elif previous != item:
            lines.append(f"changed {code} {name}")
    return lines


def check_share(on_sale_before: int, fresh: dict[str, Entry]) -> None:
    """Refuse a file that lost too many of the offers on sale."""
    if on_sale_before and len(fresh) < MIN_SHARE * on_sale_before:
        raise UpdateError(
            f"the file holds {len(fresh)} of {on_sale_before} offers on sale: "
            "probably truncated"
        )


# --- The folder ---------------------------------------------------------------


def shard_name(code: str) -> str:
    """The file of the folder that holds `code`."""
    return f"{shard_key(code, DIGITS)}.json"


def dumps_shard(offers: dict[str, Entry]) -> str:
    """Write one file of offers, one offer per line, so a commit shows what changed."""
    body = [
        f"    {json.dumps(code)}: "
        f"{json.dumps(item, ensure_ascii=False, separators=(',', ':'))}"
        for code, item in sorted(offers.items())
    ]
    head = ["{", f'  "schema_version": {SCHEMA_VERSION},', '  "offers": {']
    return "\n".join([*head, ",\n".join(body), "  }", "}"]) + "\n"


def dumps_index(updated: str, file: str, offers: int, on_sale: int) -> str:
    """Write index.json."""
    index = {
        "schema_version": SCHEMA_VERSION,
        "source": SOURCE,
        "updated": updated,
        "file": file,
        "shards": {"hash": HASH, "digits": DIGITS},
        "offers": offers,
        "on_sale": on_sale,
    }
    return json.dumps(index, indent=2, ensure_ascii=False) + "\n"


def files(data: dict[str, Any]) -> dict[str, str]:
    """The text of every file of the folder holding `data`, by name."""
    shards: dict[str, dict[str, Entry]] = defaultdict(dict)
    for code, item in data["offers"].items():
        shards[shard_name(code)][code] = item
    texts = {name: dumps_shard(offers) for name, offers in sorted(shards.items())}
    texts[INDEX_FILE] = dumps_index(
        data["updated"], data["file"], len(data["offers"]), len(on_sale(data))
    )
    return texts


def read_index(folder: Path, init: bool) -> dict[str, Any] | None:
    """index.json of the folder; None when it is missing and --init allows it."""
    path = folder / INDEX_FILE
    if not path.exists():
        if init:
            return None
        raise UpdateError(f"{path} not found: use --init to start a new archive")
    data = json.loads(path.read_text(encoding="utf-8"))
    index = CatalogueIndex.from_dict(data)
    if index.digits != DIGITS:
        raise UpdateError(f"{path}: {index.digits} digits, this writes {DIGITS}")
    return data


def read_shard(path: Path) -> dict[str, Entry]:
    """The offers of one file of the folder."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("schema_version") != SCHEMA_VERSION:
        raise UpdateError(f"{path}: unsupported schema {data.get('schema_version')!r}")
    return data["offers"]


def shard_names(folder: Path) -> set[str]:
    """The files of offers already in the folder."""
    if not folder.exists():
        return set()
    return {path.name for path in folder.glob("*.json") if path.name != INDEX_FILE}


def write(folder: Path, name: str, text: str) -> bool:
    """Write one file unless it already holds `text`; True when written.

    Through a temporary file, so a stopped run never leaves half a file.
    """
    path = folder / name
    if path.exists() and path.read_text(encoding="utf-8") == text:
        return False
    folder.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{name}.tmp")
    temporary.write_text(text, encoding="utf-8")
    os.replace(temporary, path)
    return True


def write_all(folder: Path, texts: dict[str, str]) -> bool:
    """Write the files that changed, the index last; True when any was written."""
    names = [*sorted(name for name in texts if name != INDEX_FILE), INDEX_FILE]
    results = [write(folder, name, texts[name]) for name in names]
    return any(results)


# --- The list by supplier ------------------------------------------------------

# Any run of schemes at the start: the Portale has sites typed as
# "https://https://www.miogas.it/".
_SCHEME = re.compile(r"^(?:https?:/*)+", re.IGNORECASE)
_DOMAIN = re.compile(r"[a-z0-9-]+(?:\.[a-z0-9-]+)+")
_VAT_NUMBER = re.compile(r"\d{11}")
# What a VAT number must look like to name a file.
_FILE_NAME = re.compile(r"[0-9A-Za-z]+")
_NAME_KEYS = {"name", "ceased"}


def domain(url: str | None) -> str:
    """The domain of a site as the Portale spells it, without www; '' if none."""
    if not url:
        return ""
    host = _SCHEME.sub("", url.strip())
    host = re.split(r"[/?#:]", host, maxsplit=1)[0].lower().rstrip(".")
    # An e-mail address in place of the site: its domain.
    host = host.rpartition("@")[2]
    host = host.removeprefix("www.")
    return host if _DOMAIN.fullmatch(host) else ""


def read_names(path: Path) -> dict[str, dict[str, str | None]]:
    """The names kept by hand, by VAT number; UpdateError if the file is wrong."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as err:
        raise UpdateError(f"{path}: {err}") from err
    if not isinstance(data, dict) or data.get("schema_version") != NAMES_SCHEMA_VERSION:
        raise UpdateError(f"{path}: unsupported schema")
    suppliers = data.get("suppliers")
    if not isinstance(suppliers, dict):
        raise UpdateError(f"{path}: suppliers is not an object")
    names: dict[str, dict[str, str | None]] = {}
    for vat, item in suppliers.items():
        if not _VAT_NUMBER.fullmatch(vat):
            raise UpdateError(f"{path}: {vat!r} is not a VAT number")
        if not isinstance(item, dict) or set(item) - _NAME_KEYS:
            raise UpdateError(f"{path}: {vat}: only {sorted(_NAME_KEYS)}, not {item!r}")
        name = item.get("name")
        if not isinstance(name, str) or not name.strip():
            raise UpdateError(f"{path}: {vat}: no name")
        ceased = item.get("ceased")
        if ceased is not None:
            try:
                date.fromisoformat(ceased)
            except (TypeError, ValueError) as err:
                raise UpdateError(f"{path}: {vat}: ceased {ceased!r}: {err}") from err
        names[vat] = {"name": name.strip(), "ceased": ceased}
    return names


def slim(item: Entry) -> Entry:
    """The fields of an offer the list needs: what a daily run keeps in memory."""
    info = item["info"]
    contract = item["contract"]
    return {
        "first_seen": item["first_seen"],
        "last_seen": item["last_seen"],
        "status": item["status"],
        "info": {
            name: info[name]
            for name in ("vat_number", "supplier_url", "name", "residence", "single")
        },
        "contract": None
        if contract is None
        else {name: contract[name] for name in ("price_type", "time_bands")},
    }


def listing_row(item: Entry) -> Entry:
    """One offer, as its supplier file lists it."""
    info = item["info"]
    return {
        "name": info["name"],
        "first_seen": item["first_seen"],
        "last_seen": item["last_seen"],
        "status": item["status"],
        "residence": info["residence"],
        "price_type": item["contract"]["price_type"],
        "time_bands": item["contract"]["time_bands"],
        "dual": not info["single"],
    }


def _recency(item: Entry) -> tuple[str, str]:
    """Sort key: on sale first, then seen last, then first seen last."""
    return item["last_seen"] or "9999-12-31", item["first_seen"]


def _lines(head: list[str], key: str, items: dict[str, Entry]) -> str:
    """A JSON object with `items` under `key`, one per line, sorted."""
    body = [
        f"    {json.dumps(name)}: "
        f"{json.dumps(item, ensure_ascii=False, separators=(',', ':'))}"
        for name, item in sorted(items.items())
    ]
    return "\n".join([*head, f'  "{key}": {{', ",\n".join(body), "  }", "}"]) + "\n"


def listing(
    data: dict[str, Any], names: dict[str, dict[str, str | None]]
) -> dict[str, str]:
    """The text of every file of the suppliers/ subfolder, by name."""
    by_vat: dict[str, dict[str, Entry]] = defaultdict(dict)
    for code, item in data["offers"].items():
        vat = item["info"]["vat_number"]
        if item["status"] != "unsupported" and _FILE_NAME.fullmatch(vat):
            by_vat[vat][code] = item

    suppliers: dict[str, Entry] = {}
    texts: dict[str, str] = {}
    for vat, offers in by_vat.items():
        sites = [
            (_recency(item), site)
            for item in offers.values()
            if (site := domain(item["info"]["supplier_url"]))
        ]
        known = names.get(vat, {})
        seen = [item["last_seen"] for item in offers.values()]
        on_sale = seen.count(None)
        suppliers[vat] = {
            "label": max(sites)[1] if sites else known.get("name") or "",
            "ceased": known.get("ceased"),
            "offers": len(offers),
            "on_sale": on_sale,
            "last_seen": None if on_sale else max(seen),
        }
        head = [
            "{",
            f'  "schema_version": {LISTING_SCHEMA_VERSION},',
            f'  "vat_number": {json.dumps(vat)},',
        ]
        rows = {code: listing_row(item) for code, item in offers.items()}
        texts[f"{vat}.json"] = _lines(head, "offers", rows)

    head = [
        "{",
        f'  "schema_version": {LISTING_SCHEMA_VERSION},',
        f'  "source": {json.dumps(SOURCE)},',
        f'  "updated": {json.dumps(data["updated"])},',
    ]
    texts[INDEX_FILE] = _lines(head, "suppliers", suppliers)
    return texts


def write_listing(folder: Path, texts: dict[str, str]) -> bool:
    """Write the list, the index last, and remove the files of suppliers gone.

    Return True when anything was written or removed.
    """
    changed = write_all(folder, texts)
    for path in sorted(folder.glob("*.json")):
        if path.name not in texts:
            path.unlink()
            changed = True
    return changed


# --- Command line -------------------------------------------------------------


def by_code(lines: list[str]) -> list[str]:
    """Sort the lines of changes() by code, whichever file they came from."""
    return sorted(lines, key=lambda line: line.split(" ", 2)[1])


def latest(get: Fetch, today: date) -> tuple[date, bytes]:
    """The most recent daily file, looking back a few days."""
    for back in range(LOOK_BACK_DAYS + 1):
        day = today - timedelta(days=back)
        try:
            return day, get(file_url(day))
        except NotFoundError:
            continue
    raise UpdateError(
        f"no daily file from {today - timedelta(days=LOOK_BACK_DAYS)} to {today}"
    )


def daily(
    get: Fetch,
    folder: Path,
    today: date,
    init: bool,
    names: dict[str, dict[str, str | None]],
) -> tuple[bool, list[str]]:
    """Merge the most recent daily file, one file of the folder at a time.

    Everything that can refuse the day is checked before the first write.
    Only the fields the list needs are kept of every offer, so that the list
    is written from the whole archive without holding it in memory.
    Return whether anything was written, and the changes.
    """
    index = read_index(folder, init)
    day, data = latest(get, today)
    try:
        fresh = read_day(data)
    except UpdateError as err:
        raise UpdateError(f"{file_name(day)}: {err}") from err
    check_share(index["on_sale"] if index else 0, fresh)

    groups: dict[str, dict[str, Entry]] = defaultdict(dict)
    for code, content in fresh.items():
        groups[shard_name(code)][code] = content

    lines: list[str] = []
    written = False
    total = selling = 0
    kept: dict[str, Entry] = {}
    updated = file = ""
    for name in sorted(shard_names(folder) | groups.keys()):
        path = folder / name
        old = None
        if index is not None:
            old = {
                "updated": index["updated"],
                "file": index["file"],
                "offers": read_shard(path) if path.exists() else {},
            }
        new = merged(old, day, groups.get(name, {}))
        lines += changes(old, new)
        written |= write(folder, name, dumps_shard(new["offers"]))
        kept.update((code, slim(item)) for code, item in new["offers"].items())
        total += len(new["offers"])
        selling += len(on_sale(new))
        updated, file = new["updated"], new["file"]
    written |= write(folder, INDEX_FILE, dumps_index(updated, file, total, selling))
    texts = listing({"updated": updated, "offers": kept}, names)
    written |= write_listing(folder / LISTING, texts)
    return written, by_code(lines)


type State = tuple[str, str | None, bytes]

_DATES = ("first_seen", "last_seen")


def fingerprint(content: Entry) -> bytes:
    """A digest of an offer's content as a file of the folder writes it.

    Taken on the text, not on the values: the same values with the keys in
    another order make another file.
    """
    text = json.dumps(content, ensure_ascii=False, separators=(",", ":"))
    return hashlib.blake2b(text.encode("utf-8"), digest_size=16).digest()


def state(item: Entry) -> State:
    """What a backfill keeps in memory of one offer of the folder."""
    content = {key: value for key, value in item.items() if key not in _DATES}
    return item["first_seen"], item["last_seen"], fingerprint(content)


def moves(before: State | None, day: date, forward: bool, content: Entry) -> bool:
    """Whether merging `content` on `day` changes an offer, as merged() does it."""
    if before is None:
        return True
    first, last, digest = before
    iso = day.isoformat()
    if iso < first:
        return True
    if forward:
        return last is not None or fingerprint(content) != digest
    return (
        last is not None
        and iso >= last
        and (iso > last or fingerprint(content) != digest)
    )


class Backfill:
    """Merge daily files into the folder, one file of the folder at a time.

    The merged files are kept in a temporary folder until write() copies the
    whole result into the folder: until then the folder is only read.
    """

    def __init__(self, folder: Path, index: dict[str, Any] | None, work: Path) -> None:
        """Read the dates and fingerprints of the offers of `folder`."""
        self.folder = folder
        self.work = work
        self.updated: str | None = index["updated"] if index else None
        self.file: str | None = index["file"] if index else None
        self.states: dict[str, State] = {}
        self.selling: set[str] = set()
        self.touched: set[str] = set()
        if index is not None:
            for name in sorted(shard_names(folder)):
                self._remember(read_shard(folder / name))

    def _remember(self, offers: dict[str, Entry]) -> None:
        """Keep the state of `offers`, as written."""
        for code, item in offers.items():
            self.states[code] = state(item)
            if item["last_seen"] is None:
                self.selling.add(code)
            else:
                self.selling.discard(code)

    def _shard(self, name: str) -> dict[str, Entry]:
        """The offers of one file of the folder, as merged so far."""
        for path in (self.work / name, self.folder / name):
            if path.exists():
                return read_shard(path)
        return {}

    def merge(self, day: date, fresh: dict[str, Entry]) -> None:
        """Merge the offers of `day`, rewriting only the files that change."""
        updated = None if self.updated is None else date.fromisoformat(self.updated)
        forward = updated is None or day >= updated
        names = {
            shard_name(code)
            for code, content in fresh.items()
            if moves(self.states.get(code), day, forward, content)
        }
        if forward and updated is not None and day > updated:
            names |= {shard_name(code) for code in self.selling - fresh.keys()}

        groups: dict[str, dict[str, Entry]] = defaultdict(dict)
        for code, content in fresh.items():
            groups[shard_name(code)][code] = content
        for name in sorted(names):
            old = None
            if self.updated is not None:
                old = {
                    "updated": self.updated,
                    "file": self.file,
                    "offers": self._shard(name),
                }
            new = merged(old, day, groups.get(name, {}))
            write(self.work, name, dumps_shard(new["offers"]))
            self._remember(new["offers"])
            self.touched.add(name)
        if forward:
            self.updated, self.file = day.isoformat(), file_name(day)

    def write(self, names: dict[str, dict[str, str | None]]) -> tuple[bool, list[str]]:
        """Write the folder, the index last, then the list by supplier.

        Every file of offers is written again from what it holds, as a run
        holding the whole archive would. Return whether anything was written,
        and the changes.
        """
        if self.updated is None or self.file is None:
            raise UpdateError("nothing to write")
        lines: list[str] = []
        written = False
        total = selling = 0
        kept: dict[str, Entry] = {}
        for name in sorted(shard_names(self.folder) | self.touched):
            offers = self._shard(name)
            if name in self.touched:
                before = self.folder / name
                old = {"offers": read_shard(before) if before.exists() else {}}
                lines += changes(old, {"offers": offers})
            if not offers:
                continue
            written |= write(self.folder, name, dumps_shard(offers))
            kept.update((code, slim(item)) for code, item in offers.items())
            total += len(offers)
            selling += sum(item["last_seen"] is None for item in offers.values())
        written |= write(
            self.folder,
            INDEX_FILE,
            dumps_index(self.updated, self.file, total, selling),
        )
        texts = listing({"updated": self.updated, "offers": kept}, names)
        written |= write_listing(self.folder / LISTING, texts)
        return written, by_code(lines)


def backfill(
    get: Fetch,
    folder: Path,
    init: bool,
    first: date,
    last: date,
    names: dict[str, dict[str, str | None]],
) -> tuple[bool, list[str]]:
    """Merge every daily file from `first` to `last`, in order.

    Return whether anything was written, and the changes.
    """
    index = read_index(folder, init)
    missing: list[str] = []
    unreadable: list[str] = []
    with tempfile.TemporaryDirectory(prefix="electr-it-ha-backfill-") as work:
        run = Backfill(folder, index, Path(work))
        day = first
        while day <= last:
            try:
                raw = get(file_url(day))
            except NotFoundError:
                missing.append(day.isoformat())
            else:
                try:
                    fresh = read_day(raw)
                except UpdateError as err:
                    unreadable.append(f"{day} ({err})")
                else:
                    run.merge(day, fresh)
            day += timedelta(days=1)
        if missing:
            print(f"Missing: {', '.join(missing)}", file=sys.stderr)
        if unreadable:
            print(f"Unreadable: {', '.join(unreadable)}", file=sys.stderr)
        if run.updated is None:
            raise UpdateError(f"no daily file from {first} to {last}")
        return run.write(names)


def convert_old(
    path: Path, folder: Path, names: dict[str, dict[str, str | None]]
) -> tuple[int, int]:
    """Split the offers.json of schema 1 into a new folder.

    Return the number of offers and of files written.
    """
    if (folder / INDEX_FILE).exists():
        raise UpdateError(f"{folder / INDEX_FILE} exists: convert into a new folder")
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("schema_version") != OLD_SCHEMA_VERSION:
        raise UpdateError(
            f"{path}: unsupported schema {data.get('schema_version')!r} "
            f"(expected {OLD_SCHEMA_VERSION})"
        )
    texts = files(data)
    write_all(folder, texts)
    write_listing(folder / LISTING, listing(data, names))
    return len(data["offers"]), len(texts)


def date_range(text: str) -> tuple[date, date]:
    """Read FROM:TO."""
    first, _, last = text.partition(":")
    start, end = date.fromisoformat(first), date.fromisoformat(last or first)
    if end < start:
        raise argparse.ArgumentTypeError(f"{text}: the range ends before it starts")
    return start, end


def main(argv: list[str] | None = None, get: Fetch = fetch) -> int:
    """Update the folder; see the module docstring for the exit status."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--output", type=Path, default=OUTPUT)
    parser.add_argument(
        "--names", type=Path, default=NAMES, help="the names kept by hand"
    )
    parser.add_argument("--today", type=date.fromisoformat, default=date.today())
    parser.add_argument(
        "--init", action="store_true", help="start a new archive if none exists"
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--backfill", type=date_range, metavar="FROM:TO")
    mode.add_argument("--convert", type=Path, metavar="OFFERS_JSON")
    args = parser.parse_args(argv)
    folder: Path = args.output

    try:
        # Read first: a broken file of names must stop the run before a write.
        names = read_names(args.names)
        if args.convert:
            offers, count = convert_old(args.convert, folder, names)
            print(f"Converted {offers} offers into {count} files.")
            return 0
        if args.backfill:
            written, lines = backfill(get, folder, args.init, *args.backfill, names)
        else:
            written, lines = daily(get, folder, args.today, args.init, names)
    except (UpdateError, ValueError) as err:
        print(f"Not updated: {err}", file=sys.stderr)
        return 1

    if not written:
        print("No change.")
    else:
        print("\n".join(lines) if lines else "Updated.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
