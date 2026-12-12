# SPDX-License-Identifier: GPL-3.0-or-later
"""electrITHA: near-real-time cost of grid electricity under Italian contracts.

A config entry is a supply, the GME account, which downloads the PUN for
every supply that chooses its sensors, or the official values, which show the
regulated and market values in force today.

The get_bills action returns the months a supply keeps, and the running
month so far, as plain values (engine.billing.report).
"""

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME, Platform
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
)
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.typing import ConfigType

from .const import CONF_ENTRY_TYPE, DOMAIN, ENTRY_TYPE_GME, ENTRY_TYPE_OFFICIAL
from .coordinator import ElectrIthaCoordinator
from .engine.billing import report, select_months
from .gme_client import GmeClient
from .gme_coordinator import GmeCoordinator
from .official_coordinator import OfficialCoordinator
from .published_values import async_get_published, async_get_regulated

PLATFORMS: list[Platform] = [Platform.SENSOR]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

SERVICE_GET_BILLS = "get_bills"
ATTR_DEVICE_ID = "device_id"
ATTR_FROM = "from"
ATTR_TO = "to"
GET_BILLS_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_DEVICE_ID): cv.string,
        vol.Optional(ATTR_FROM): cv.date,
        vol.Optional(ATTR_TO): cv.date,
    }
)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the actions, once for every entry."""
    hass.services.async_register(
        DOMAIN,
        SERVICE_GET_BILLS,
        _async_get_bills,
        schema=GET_BILLS_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )
    return True


async def _async_get_bills(call: ServiceCall) -> ServiceResponse:
    """Return the months kept by the supply of a device, then the running one."""
    device = dr.async_get(call.hass).async_get(call.data[ATTR_DEVICE_ID])
    entry = next(
        (
            entry
            for entry in call.hass.config_entries.async_loaded_entries(DOMAIN)
            if device is not None
            and entry.entry_id in device.config_entries
            and isinstance(entry.runtime_data, ElectrIthaCoordinator)
        ),
        None,
    )
    if entry is None or entry.runtime_data.data is None:
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="not_a_supply"
        )
    bills = entry.runtime_data.data.bills
    running = bills[-1]
    chosen = select_months(bills, call.data.get(ATTR_FROM), call.data.get(ATTR_TO))
    return {
        "supply": entry.title,
        "bills": [report(bill, running=bill is running) for bill in chosen],
    }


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
