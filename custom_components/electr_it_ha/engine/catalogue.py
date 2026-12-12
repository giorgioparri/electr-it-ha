# SPDX-License-Identifier: GPL-3.0-or-later
"""The offers of the Portale Offerte, as the offers/ folder keeps them.

A workflow of the repository converts the daily file of the Portale and keeps
the result in the offers/ folder of the market-data branch
(tools/update_offers.py). The offers are split into files by the hash of
their code, so that a lookup downloads one small file and a daily commit
touches only the files that changed:

- offers/index.json: when the folder was updated, from which daily file, and
  how a code maps to its file;
- offers/<hh>.json: the offers whose code, as typed from a bill, has an
  SHA-256 starting with the hex digits <hh>.

This reads them and finds an offer by the code printed on a bill.

The same workflow keeps the list of the offers by supplier, for a user who
picks the offer instead of typing its code, in the suppliers/ subfolder:

- suppliers/index.json: the suppliers, by VAT number, with the label to show;
- suppliers/<VAT number>.json: the offers of one supplier, without contracts.

This reads them too, and groups the offers of a supplier by name: the
Portale lists the versions of an offer under codes of their own.

Pure Python: no Home Assistant imports are allowed in this package.
"""

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from typing import Any, Self

from .offers import Status

SCHEMA_VERSION = 2
INDEX_FILE = "index.json"
HASH = "sha256"
# How many hex digits of the hash name a file: 2 gives 256 files.
MAX_DIGITS = 4
# The list by supplier: a subfolder with a schema of its own.
LISTING_INDEX_FILE = "suppliers/index.json"
LISTING_SCHEMA_VERSION = 1
# A VAT number names a file, and a part of an address: nothing else allowed.
_FILE_NAME = re.compile(r"[0-9A-Za-z]+")
# Who can take an offer, as engine.offers writes it in "info".
RESIDENT = "resident"
NON_RESIDENT = "non_resident"
ALL = "all"


class CatalogueError(ValueError):
    """The file is not the one the workflow writes."""


def normalize_code(text: str) -> str:
    """The code as typed from a bill: no spaces, upper case."""
    return "".join(text.split()).upper()


def shard_key(text: str, digits: int) -> str:
    """The first `digits` hex digits of the hash of the code typed as `text`.

    The hash is taken on the normalized code, so the spellings of a code that
    differ in spaces or letter case land in the same file.
    """
    return hashlib.sha256(normalize_code(text).encode("utf-8")).hexdigest()[:digits]


@dataclass(frozen=True, slots=True)
class CatalogueOffer:
    """One offer of the file."""

    code: str
    name: str
    supplier: str
    status: Status
    problems: tuple[str, ...]
    first_seen: date
    last_seen: date | None
    contract: Mapping[str, Any] | None
    # "resident", "non_resident" or "all", as the Portale states it.
    residence: str = ALL

    def allows(self, *, resident: bool) -> bool:
        """True when a supply of that kind can take the offer."""
        if self.residence == RESIDENT:
            return resident
        if self.residence == NON_RESIDENT:
            return not resident
        return True

    @property
    def on_sale(self) -> bool:
        """True while the offer is on the Portale."""
        return self.last_seen is None

    def seen_until(self, catalogue: Catalogue) -> date:
        """The last day the offer was on the Portale, as far as the file knows."""
        return catalogue.updated if self.last_seen is None else self.last_seen

    def contract_json(self) -> str | None:
        """The contract as the contract screen shows it, or None."""
        if self.contract is None:
            return None
        return json.dumps(self.contract, indent=2, ensure_ascii=False)


def _date(value: Any, what: str) -> date:
    """Read an ISO date."""
    if not isinstance(value, str):
        raise CatalogueError(f"{what}: not a date")
    try:
        return date.fromisoformat(value)
    except ValueError as err:
        raise CatalogueError(f"{what}: not a date: {value!r}") from err


def _residence(value: Any) -> str:
    """Read who can take an offer; anything else, or nothing, means all."""
    return value if value in (RESIDENT, NON_RESIDENT) else ALL


def _offer(code: str, item: Any) -> CatalogueOffer:
    """Read one offer."""
    if not isinstance(item, dict):
        raise CatalogueError(f"{code}: not an object")
    try:
        status = Status(item["status"])
        info = item["info"]
        contract = item["contract"]
        problems = tuple(str(problem) for problem in item["problems"])
        first_seen = _date(item["first_seen"], f"{code}.first_seen")
        raw_last = item["last_seen"]
    except KeyError as err:
        raise CatalogueError(f"{code}: missing {err}") from err
    except (ValueError, TypeError) as err:
        raise CatalogueError(f"{code}: {err}") from err
    if not isinstance(info, dict):
        raise CatalogueError(f"{code}.info: not an object")
    if (contract is None) != (status is Status.UNSUPPORTED):
        raise CatalogueError(
            f"{code}: a contract goes with every status but unsupported"
        )
    if contract is not None and not isinstance(contract, dict):
        raise CatalogueError(f"{code}.contract: not an object")
    return CatalogueOffer(
        code=code,
        name=str(info.get("name") or ""),
        supplier=str(info.get("supplier") or ""),
        status=status,
        problems=problems,
        first_seen=first_seen,
        last_seen=None if raw_last is None else _date(raw_last, f"{code}.last_seen"),
        contract=contract,
        residence=_residence(info.get("residence")),
    )


def _schema(data: Any, what: str) -> dict[str, Any]:
    """Check that `data` is an object of the current schema."""
    if not isinstance(data, dict):
        raise CatalogueError(f"{what}: not a JSON object")
    if data.get("schema_version") != SCHEMA_VERSION:
        raise CatalogueError(
            f"{what}: unsupported schema {data.get('schema_version')!r} "
            f"(expected {SCHEMA_VERSION})"
        )
    return data


def _count(data: dict[str, Any], key: str, what: str = INDEX_FILE) -> int:
    """Read a count of an index."""
    value = data.get(key)
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise CatalogueError(f"{what}: missing or bad {key}")
    return value


@dataclass(frozen=True, slots=True)
class CatalogueIndex:
    """index.json: the state of the folder, and the file that holds a code."""

    updated: date
    file: str
    digits: int
    offers: int
    on_sale: int

    @classmethod
    def from_dict(cls, data: Any) -> Self:
        """Read the content of index.json, or raise CatalogueError."""
        data = _schema(data, INDEX_FILE)
        try:
            updated = _date(data["updated"], "updated")
            file = data["file"]
            shards = data["shards"]
        except KeyError as err:
            raise CatalogueError(f"{INDEX_FILE}: missing {err}") from err
        if not isinstance(file, str):
            raise CatalogueError(f"{INDEX_FILE}: file is not a name")
        if not isinstance(shards, dict) or shards.get("hash") != HASH:
            raise CatalogueError(f"{INDEX_FILE}: shards are not split by {HASH}")
        digits = shards.get("digits")
        if (
            isinstance(digits, bool)
            or not isinstance(digits, int)
            or not 1 <= digits <= MAX_DIGITS
        ):
            raise CatalogueError(f"{INDEX_FILE}: bad digits {digits!r}")
        return cls(
            updated=updated,
            file=file,
            digits=digits,
            offers=_count(data, "offers"),
            on_sale=_count(data, "on_sale"),
        )

    def shard_file(self, text: str) -> str | None:
        """The name of the file holding the code typed as `text`; None if empty."""
        if not normalize_code(text):
            return None
        return f"{shard_key(text, self.digits)}.json"


@dataclass(frozen=True, slots=True)
class Catalogue:
    """The offers of one file of the folder, by code."""

    updated: date
    offers: Mapping[str, CatalogueOffer]

    @classmethod
    def from_shard(cls, index: CatalogueIndex, name: str, data: Any) -> Self:
        """Read the file `name` of the folder, or raise CatalogueError.

        Every offer must belong to that file: an index and a file written
        with different layouts are refused rather than half read.
        """
        data = _schema(data, name)
        offers = data.get("offers")
        if not isinstance(offers, dict):
            raise CatalogueError(f"{name}: missing offers")
        for code in offers:
            if index.shard_file(code) != name:
                raise CatalogueError(f"{name}: {code} belongs to another file")
        return cls(
            index.updated, {code: _offer(code, item) for code, item in offers.items()}
        )

    def __len__(self) -> int:
        """The number of offers, on sale or not."""
        return len(self.offers)

    def find(self, text: str) -> CatalogueOffer | None:
        """The offer with the code `text`, typed from a bill; None if unknown.

        The Portale has republished offers with the letter case of their code
        changed, so a code can match more than one offer. The code as typed
        wins; failing that, the offer on sale; failing that, the one seen last.
        """
        typed = "".join(text.split())
        if not typed:
            return None
        if (exact := self.offers.get(typed)) is not None:
            return exact
        code = typed.upper()
        matches = [
            offer
            for candidate, offer in self.offers.items()
            if candidate.upper() == code
        ]
        if not matches:
            return None
        return max(
            matches, key=lambda offer: (offer.on_sale, offer.last_seen or date.min)
        )


# --- The list by supplier ---------------------------------------------------------


def supplier_file(vat_number: str) -> str:
    """The file of the list that holds the offers of a supplier."""
    return f"suppliers/{vat_number}.json"


def group_key(name: str) -> str:
    """What two versions of an offer share: the name, case and spaces aside."""
    return " ".join(name.casefold().split())


def _listing_schema(data: Any, what: str) -> dict[str, Any]:
    """Check that `data` is an object of the schema of the list."""
    if not isinstance(data, dict):
        raise CatalogueError(f"{what}: not a JSON object")
    if data.get("schema_version") != LISTING_SCHEMA_VERSION:
        raise CatalogueError(
            f"{what}: unsupported schema {data.get('schema_version')!r} "
            f"(expected {LISTING_SCHEMA_VERSION})"
        )
    return data


def _last(value: Any, what: str) -> date | None:
    """Read a last day seen: None while on sale."""
    return None if value is None else _date(value, what)


@dataclass(frozen=True, slots=True)
class ListedSupplier:
    """One supplier of the list."""

    vat_number: str
    # The domain of its site, or its name, or "" when neither is known.
    label: str
    ceased: date | None
    offers: int
    on_sale: int
    last_seen: date | None


def _supplier(vat: str, item: Any) -> ListedSupplier:
    """Read one supplier of the list."""
    what = f"{LISTING_INDEX_FILE}: {vat}"
    if not _FILE_NAME.fullmatch(vat):
        raise CatalogueError(f"{what}: not a VAT number")
    if not isinstance(item, dict):
        raise CatalogueError(f"{what}: not an object")
    try:
        label, ceased = item["label"], item["ceased"]
        last_seen = _last(item["last_seen"], f"{what}.last_seen")
    except KeyError as err:
        raise CatalogueError(f"{what}: missing {err}") from err
    if not isinstance(label, str):
        raise CatalogueError(f"{what}: label is not text")
    return ListedSupplier(
        vat_number=vat,
        label=label,
        ceased=None if ceased is None else _date(ceased, f"{what}.ceased"),
        offers=_count(item, "offers", what),
        on_sale=_count(item, "on_sale", what),
        last_seen=last_seen,
    )


@dataclass(frozen=True, slots=True)
class SupplierList:
    """suppliers/index.json: every supplier with an offer to pick."""

    updated: date
    suppliers: Mapping[str, ListedSupplier]

    @classmethod
    def from_dict(cls, data: Any) -> Self:
        """Read the content of suppliers/index.json, or raise CatalogueError."""
        data = _listing_schema(data, LISTING_INDEX_FILE)
        suppliers = data.get("suppliers")
        if not isinstance(suppliers, dict):
            raise CatalogueError(f"{LISTING_INDEX_FILE}: missing suppliers")
        return cls(
            updated=_date(data.get("updated"), f"{LISTING_INDEX_FILE}: updated"),
            suppliers={vat: _supplier(vat, item) for vat, item in suppliers.items()},
        )

    def sorted(self, on_sale_only: bool = False) -> list[ListedSupplier]:
        """The suppliers as a menu shows them: by label, those with none last.

        `on_sale_only` keeps the suppliers with an offer on sale, for a new
        contract.
        """
        return sorted(
            (
                item
                for item in self.suppliers.values()
                if not on_sale_only or item.on_sale > 0
            ),
            key=lambda item: (not item.label, item.label.casefold(), item.vat_number),
        )

    def with_label(self, label: str) -> list[str]:
        """The VAT numbers of the suppliers with that label, in any case.

        A contract taken from the Portale names its supplier as the list
        labels it. More than one supplier can share a label, as companies of
        one group sharing a site do.
        """
        if not label:
            return []
        return sorted(
            item.vat_number
            for item in self.suppliers.values()
            if item.label.casefold() == label.casefold()
        )

    def by_label(self, label: str) -> str | None:
        """The VAT number of the one supplier with that label, in any case.

        Any other name, or a label two suppliers share, gives None.
        """
        found = self.with_label(label)
        return found[0] if len(found) == 1 else None

    def ambiguous(self, vat_number: str) -> bool:
        """True when the label alone does not tell the supplier apart."""
        label = self.suppliers[vat_number].label
        if not label:
            return True
        return any(
            item.label == label and item.vat_number != vat_number
            for item in self.suppliers.values()
        )


@dataclass(frozen=True, slots=True)
class ListedOffer:
    """One offer of a supplier, as the list describes it: no contract."""

    code: str
    name: str
    first_seen: date
    last_seen: date | None
    status: Status
    residence: str
    price_type: str
    time_bands: str
    dual: bool

    @property
    def on_sale(self) -> bool:
        """True while the offer is on the Portale."""
        return self.last_seen is None


def _recency(offer: ListedOffer) -> tuple[bool, date, date, str]:
    """Sort key, newest last: on sale, then seen last, then first seen last."""
    return (
        offer.on_sale,
        offer.last_seen or date.max,
        offer.first_seen,
        offer.code,
    )


def _listed_offer(what: str, code: str, item: Any) -> ListedOffer:
    """Read one offer of a supplier file."""
    where = f"{what}: {code}"
    if not isinstance(item, dict):
        raise CatalogueError(f"{where}: not an object")
    try:
        status = Status(item["status"])
        offer = ListedOffer(
            code=code,
            name=str(item["name"]),
            first_seen=_date(item["first_seen"], f"{where}.first_seen"),
            last_seen=_last(item["last_seen"], f"{where}.last_seen"),
            status=status,
            residence=_residence(item["residence"]),
            price_type=str(item["price_type"]),
            time_bands=str(item["time_bands"]),
            dual=bool(item["dual"]),
        )
    except KeyError as err:
        raise CatalogueError(f"{where}: missing {err}") from err
    except ValueError as err:
        raise CatalogueError(f"{where}: {err}") from err
    if status is Status.UNSUPPORTED:
        raise CatalogueError(f"{where}: an unsupported offer is never listed")
    return offer


@dataclass(frozen=True, slots=True)
class OfferGroup:
    """The versions of one offer: the codes of a supplier sharing a name."""

    key: str
    versions: tuple[ListedOffer, ...]

    @property
    def name(self) -> str:
        """The name as the newest version spells it."""
        return self.versions[0].name

    @property
    def on_sale(self) -> bool:
        """True when a version is on sale."""
        return self.versions[0].on_sale

    @property
    def last_seen(self) -> date | None:
        """The last day a version was seen; None while one is on sale."""
        return self.versions[0].last_seen


@dataclass(frozen=True, slots=True)
class SupplierOffers:
    """suppliers/<VAT number>.json: the offers of one supplier."""

    vat_number: str
    offers: Mapping[str, ListedOffer]

    @classmethod
    def from_file(cls, vat_number: str, data: Any) -> Self:
        """Read the file of `vat_number`, or raise CatalogueError."""
        what = supplier_file(vat_number)
        data = _listing_schema(data, what)
        if data.get("vat_number") != vat_number:
            raise CatalogueError(f"{what}: holds {data.get('vat_number')!r}")
        offers = data.get("offers")
        if not isinstance(offers, dict):
            raise CatalogueError(f"{what}: missing offers")
        return cls(
            vat_number,
            {code: _listed_offer(what, code, item) for code, item in offers.items()},
        )

    def groups(self, on_sale_only: bool = False) -> list[OfferGroup]:
        """The offers by name: on sale first, by name; then the last seen first.

        `on_sale_only` keeps the versions on sale, and the groups that have one.
        """
        versions: dict[str, list[ListedOffer]] = {}
        for offer in self.offers.values():
            if on_sale_only and not offer.on_sale:
                continue
            versions.setdefault(group_key(offer.name), []).append(offer)
        groups = [
            OfferGroup(key, tuple(sorted(items, key=_recency, reverse=True)))
            for key, items in versions.items()
        ]
        on_sale = sorted(
            (group for group in groups if group.on_sale),
            key=lambda group: (group.key, group.name),
        )
        withdrawn = sorted(
            (group for group in groups if not group.on_sale),
            key=lambda group: (-(group.last_seen or date.max).toordinal(), group.key),
        )
        return [*on_sale, *withdrawn]

    def group(self, key: str, on_sale_only: bool = False) -> OfferGroup | None:
        """The group with that key, or None."""
        return next(
            (group for group in self.groups(on_sale_only) if group.key == key), None
        )

    def group_of(self, code: str) -> OfferGroup | None:
        """The group with the version of that code, or None."""
        return next(
            (
                group
                for group in self.groups()
                if any(offer.code == code for offer in group.versions)
            ),
            None,
        )
