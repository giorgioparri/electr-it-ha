# SPDX-License-Identifier: GPL-3.0-or-later
"""Files of official values kept on the market-data branch, shared by every supply.

Two files, read the same way:

- market_values.json: dispatching, capacity market and CDispD published by
  Terna and ARERA (tools/update_market_values.py, engine.published);
- regulated_values.json: the regulated values of the parameters of the
  Portale Offerte (tools/update_portale_parameters.py,
  engine.published_rates).

The regulated values also keep the built-in table (engine.regulated), read
once from the integration's own folder; it wins where it has a value.

Each is downloaded once a day and the last good copy is saved to disk; the
integration also ships a copy of its own. Of the copies that can be read, the
one updated most recently is used, so a download that fails changes nothing.

When no download of a file has worked for PUBLISHED_STALE_DAYS, a repair
issue says so; it goes away by itself at the first download that works.

Whoever shows the values (the official values devices) can ask to be told
when the copy in use changes; the supplies need not, since they recompute
every minute anyway.
"""

import asyncio
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import aiohttp
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
from homeassistant.util.hass_dict import HassKey

from .const import (
    DOMAIN,
    ISSUE_PUBLISHED_DOWNLOAD,
    ISSUE_REGULATED_DOWNLOAD,
    PUBLISHED_FILE,
    PUBLISHED_REFRESH_HOURS,
    PUBLISHED_RETRY_MINUTES,
    PUBLISHED_STALE_DAYS,
    PUBLISHED_STORAGE_KEY,
    PUBLISHED_TIMEOUT_SECONDS,
    PUBLISHED_URL,
    REGULATED_FILE,
    REGULATED_STORAGE_KEY,
    REGULATED_URL,
    STORAGE_VERSION,
)
from .engine.published import Published, PublishedValue
from .engine.published_rates import PublishedRates, combined
from .engine.regulated import Rate, read_builtin

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class _Source:
    """Where a file comes from, how it is read, and what it is called."""

    url: str
    shipped: str
    storage_key: str
    issue: str
    # Read the content; raises ValueError when it is not sound.
    parse: Callable[[Any], Any]
    what: str


_MARKET = _Source(
    PUBLISHED_URL,
    PUBLISHED_FILE,
    PUBLISHED_STORAGE_KEY,
    ISSUE_PUBLISHED_DOWNLOAD,
    Published.from_dict,
    "market values",
)
_REGULATED = _Source(
    REGULATED_URL,
    REGULATED_FILE,
    REGULATED_STORAGE_KEY,
    ISSUE_REGULATED_DOWNLOAD,
    PublishedRates.from_dict,
    "regulated values",
)

_KEY: HassKey[PublishedValues] = HassKey(f"{DOMAIN}_published")
_REGULATED_KEY: HassKey[RegulatedValues] = HassKey(f"{DOMAIN}_regulated")
_LOCK: HassKey[asyncio.Lock] = HassKey(f"{DOMAIN}_published_lock")


async def async_get_published(hass: HomeAssistant) -> PublishedValues:
    """Return the shared market values, setting them up on first use."""
    lock = hass.data.setdefault(_LOCK, asyncio.Lock())
    async with lock:
        if _KEY not in hass.data:
            published = PublishedValues(hass)
            await published.async_setup()
            hass.data[_KEY] = published
    return hass.data[_KEY]


async def async_get_regulated(hass: HomeAssistant) -> RegulatedValues:
    """Return the shared regulated values, setting them up on first use."""
    lock = hass.data.setdefault(_LOCK, asyncio.Lock())
    async with lock:
        if _REGULATED_KEY not in hass.data:
            regulated = RegulatedValues(hass)
            await regulated.async_setup()
            hass.data[_REGULATED_KEY] = regulated
    return hass.data[_REGULATED_KEY]


def _read_shipped(name: str) -> Any:
    """Read a copy shipped with the integration (runs in the executor)."""
    path = Path(__file__).parent / name
    return json.loads(path.read_text(encoding="utf-8"))


def _moment(text: Any) -> datetime | None:
    """Read a saved time; None when there is none."""
    return dt_util.parse_datetime(text) if isinstance(text, str) else None


class _PublishedFile:
    """Download, keep and choose the copy of one file."""

    def __init__(self, hass: HomeAssistant, source: _Source) -> None:
        """Nothing is read or downloaded yet."""
        self.hass = hass
        self._source = source
        self._store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, source.storage_key
        )
        self._shipped: Any = None
        self._saved: dict[str, Any] | None = None
        self.current: Any = None
        self._downloaded_at: datetime | None = None
        self._failing_since: datetime | None = None
        self._refreshing = asyncio.Lock()
        self._listeners: list[Callable[[], None]] = []

    def _parse(self, data: Any, copy: str) -> Any:
        """Read a copy of the file; None, with a warning, when it is not sound."""
        if data is None:
            return None
        try:
            return self._source.parse(data)
        except ValueError as err:
            _LOGGER.warning(
                "Ignoring the %s of the %s: %s", copy, self._source.what, err
            )
            return None

    def _newest(self, *copies: Any) -> Any:
        """Return the copy updated most recently; on a tie, the first one given."""
        best = None
        for copy in copies:
            if copy is not None and (best is None or copy.updated > best.updated):
                best = copy
        return best

    async def async_setup(self) -> None:
        """Read the shipped and the saved copies, then refresh in the background."""
        try:
            shipped = await self.hass.async_add_executor_job(
                _read_shipped, self._source.shipped
            )
        except (OSError, ValueError) as err:
            _LOGGER.warning("Cannot read the shipped %s: %s", self._source.what, err)
            shipped = None
        self._shipped = self._parse(shipped, "shipped copy")
        saved = await self._store.async_load() or {}
        self._saved = saved.get("content")
        self._downloaded_at = _moment(saved.get("downloaded_at"))
        self._failing_since = _moment(saved.get("failing_since"))
        self.current = self._newest(
            self._parse(self._saved, "saved copy"), self._shipped
        )

        stop_timer = async_track_time_interval(
            self.hass, self._tick, timedelta(minutes=PUBLISHED_RETRY_MINUTES)
        )

        @callback
        def _stop(_event: Event) -> None:
            stop_timer()

        self.hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, _stop)
        self.hass.async_create_background_task(
            self.async_refresh_if_due(), f"{DOMAIN} {self._source.what}"
        )

    @callback
    def async_add_listener(self, update: Callable[[], None]) -> Callable[[], None]:
        """Call `update` whenever the copy in use changes; return the remover."""
        self._listeners.append(update)

        @callback
        def remove() -> None:
            if update in self._listeners:
                self._listeners.remove(update)

        return remove

    @callback
    def _tick(self, _now: datetime) -> None:
        self.hass.async_create_background_task(
            self.async_refresh_if_due(), f"{DOMAIN} {self._source.what}"
        )

    def _due(self, now: datetime) -> bool:
        """True when the last good download is older than a day, or missing."""
        last = self._downloaded_at
        return last is None or now - last >= timedelta(hours=PUBLISHED_REFRESH_HOURS)

    async def async_refresh_if_due(self) -> None:
        """Download the file when it is due; retried every hour until it works."""
        if self._refreshing.locked() or not self._due(dt_util.utcnow()):
            return
        async with self._refreshing:
            await self.async_refresh()

    async def async_refresh(self) -> None:
        """Download the file now and keep it when it is sound."""
        now = dt_util.utcnow()
        try:
            data = await self._download()
            downloaded = self._source.parse(data)
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            # The parse errors are ValueErrors, and so is a broken JSON.
            await self._failed(now, err)
            return
        if self._failing_since is not None:
            _LOGGER.info("Downloading the %s works again", self._source.what)
        self._saved = data
        self._downloaded_at = now
        self._failing_since = None
        before = self.current
        self.current = self._newest(downloaded, self._shipped)
        ir.async_delete_issue(self.hass, DOMAIN, self._source.issue)
        await self._store.async_save(self._to_save())
        if self.current != before:
            for update in list(self._listeners):
                update()

    async def _download(self) -> Any:
        session = async_get_clientsession(self.hass)
        async with session.get(
            self._source.url,
            timeout=aiohttp.ClientTimeout(total=PUBLISHED_TIMEOUT_SECONDS),
        ) as response:
            response.raise_for_status()
            # GitHub serves raw files as text/plain: decode the text ourselves.
            return json.loads(await response.text())

    async def _failed(self, now: datetime, err: Exception) -> None:
        """Remember since when downloads fail, and raise the issue in time."""
        what = self._source.what
        if self._failing_since is None:
            _LOGGER.warning("Cannot download the %s: %s", what, err)
            self._failing_since = now
            await self._store.async_save(self._to_save())
        else:
            _LOGGER.debug("Cannot download the %s: %s", what, err)
        since = self._downloaded_at or self._failing_since
        if now - since >= timedelta(days=PUBLISHED_STALE_DAYS):
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                self._source.issue,
                is_fixable=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key=self._source.issue,
                translation_placeholders={
                    "url": self._source.url,
                    "since": dt_util.as_local(since).date().isoformat(),
                    "updated": (
                        "-"
                        if self.current is None
                        else self.current.updated.isoformat()
                    ),
                },
            )

    def _to_save(self) -> dict[str, Any]:
        return {
            "content": self._saved,
            "downloaded_at": (
                None if self._downloaded_at is None else self._downloaded_at.isoformat()
            ),
            "failing_since": (
                None if self._failing_since is None else self._failing_since.isoformat()
            ),
        }


class PublishedValues(_PublishedFile):
    """Dispatching, capacity market and CDispD published by Terna and ARERA."""

    current: Published | None

    def __init__(self, hass: HomeAssistant) -> None:
        """Nothing is read or downloaded yet."""
        super().__init__(hass, _MARKET)

    def month_value(self, name: str, month: date) -> PublishedValue | None:
        """Return the value of `name` for the whole of `month`, if published."""
        if self.current is None:
            return None
        return self.current.for_month(name, month.year, month.month)

    def latest_value(self, name: str, day: date) -> PublishedValue | None:
        """Return the last value of `name` published for `day` or before it."""
        if self.current is None:
            return None
        return self.current.latest(name, day)


class RegulatedValues(_PublishedFile):
    """Regulated values: the built-in table, then the published ones."""

    current: PublishedRates | None

    def __init__(self, hass: HomeAssistant) -> None:
        """Nothing is read or downloaded yet."""
        super().__init__(hass, _REGULATED)
        self.builtin: tuple[Rate, ...] = ()

    async def async_setup(self) -> None:
        """Read the built-in table, then the published values as the others.

        The table ships with the integration and its tests check it, so a
        table that cannot be read is a broken install: setup fails.
        """
        self.builtin = await self.hass.async_add_executor_job(read_builtin)
        await super().async_setup()

    def table(self) -> tuple[Rate, ...]:
        """Return the built-in table, with the published values it leaves out."""
        return combined(self.current, self.builtin)
