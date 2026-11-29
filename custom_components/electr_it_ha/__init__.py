# SPDX-License-Identifier: GPL-3.0-or-later
"""electrITHA: near-real-time cost of grid electricity under Italian contracts.

A config entry is a supply, the GME account, which downloads the PUN for
every supply that chooses its sensors, or the official values, which show the
regulated and market values in force today.
"""

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import CONF_ENTRY_TYPE, ENTRY_TYPE_GME, ENTRY_TYPE_OFFICIAL
from .coordinator import ElectrIthaCoordinator
from .gme_client import GmeClient
from .gme_coordinator import GmeCoordinator
from .official_coordinator import OfficialCoordinator
from .published_values import async_get_published, async_get_regulated

PLATFORMS: list[Platform] = [Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up a supply, the GME account or the official values."""
    coordinator: ElectrIthaCoordinator | GmeCoordinator | OfficialCoordinator
    entry_type = entry.data.get(CONF_ENTRY_TYPE)
    if entry_type == ENTRY_TYPE_GME:
        client = GmeClient(
            async_get_clientsession(hass),
            entry.data[CONF_USERNAME],
            entry.data[CONF_PASSWORD],
        )
        coordinator = GmeCoordinator(hass, entry, client)
    elif entry_type == ENTRY_TYPE_OFFICIAL:
        coordinator = OfficialCoordinator(
            hass,
            entry,
            await async_get_regulated(hass),
            await async_get_published(hass),
        )
    else:
        coordinator = ElectrIthaCoordinator(
            hass,
            entry,
            await async_get_published(hass),
            await async_get_regulated(hass),
        )
    await coordinator.async_setup()
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload an entry; the coordinators save their data on shutdown."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
