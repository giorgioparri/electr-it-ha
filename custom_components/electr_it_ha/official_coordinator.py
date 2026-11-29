# SPDX-License-Identifier: GPL-3.0-or-later
"""Coordinator of the official values: what is in force today, for the devices.

It downloads nothing of its own: it reads the two files shared with the
supplies (published_values) and the built-in table, the same way the
calculator does. It recomputes at midnight, when a quarter or a month may
change the value in force with no new file, and whenever one of the files
changes.

What it shows never feeds a bill: every supply reads the same tables on its
own, whether these sensors exist, are enabled or not.
"""

import logging
from dataclasses import dataclass
from datetime import date, datetime

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .engine.bands import ITALY
from .engine.official import InForce, market_in_force, regulated_in_force
from .engine.published import NAMES as PUBLISHED_NAMES
from .engine.published_rates import combined
from .engine.regulated import Component
from .published_values import PublishedValues, RegulatedValues

_LOGGER = logging.getLogger(__name__)

type OfficialConfigEntry = ConfigEntry[OfficialCoordinator]


@dataclass(frozen=True, slots=True)
class OfficialData:
    """The values in force on `day`; None for a value not known at all."""

    day: date
    regulated: dict[Component, InForce | None]
    market: dict[str, InForce | None]


class OfficialCoordinator(DataUpdateCoordinator[OfficialData]):
    """Work out the official values in force today."""

    config_entry: OfficialConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: OfficialConfigEntry,
        regulated: RegulatedValues,
        published: PublishedValues,
    ) -> None:
        """Nothing is computed yet; no timer runs on its own."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} official values",
            update_interval=None,
        )
        self._regulated = regulated
        self._published = published

    async def async_setup(self) -> None:
        """Recompute at midnight and when a shared file changes."""
        entry = self.config_entry
        entry.async_on_unload(
            async_track_time_change(
                self.hass, self._scheduled_refresh, hour=0, minute=0, second=5
            )
        )
        for source in (self._regulated, self._published):
            entry.async_on_unload(source.async_add_listener(self._files_changed))

    @callback
    def _scheduled_refresh(self, _now: datetime) -> None:
        self.hass.async_create_task(self.async_request_refresh())

    @callback
    def _files_changed(self) -> None:
        self.hass.async_create_task(self.async_request_refresh())

    async def _async_update_data(self) -> OfficialData:
        """Read the values in force today, Italian time."""
        day = dt_util.now().astimezone(ITALY).date()
        table = combined(self._regulated.current)
        market = self._published.current
        return OfficialData(
            day=day,
            regulated={
                component: regulated_in_force(table, component, day)
                for component in Component
            },
            market={
                name: market_in_force(market, name, day) for name in PUBLISHED_NAMES
            },
        )
