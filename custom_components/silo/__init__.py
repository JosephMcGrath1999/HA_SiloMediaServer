from __future__ import annotations

from datetime import timedelta
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import SiloApiClient, SiloApiError, SiloAuthError
from .const import (
    CONF_API_KEY,
    CONF_PROFILE_ID,
    CONF_URL,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    OPTION_ENABLE_CALENDAR,
    OPTION_SCAN_INTERVAL,
)
from .coordinator import SiloDataUpdateCoordinator

PLATFORMS = ["sensor", "binary_sensor", "event"]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    if not entry.data.get(CONF_PROFILE_ID):
        raise ConfigEntryAuthFailed(
            "A Silo profile must be selected before the integration can connect."
        )

    hass.data.setdefault(DOMAIN, {})
    hass.data[DOMAIN]["logger"] = logging.getLogger(__package__)

    api = SiloApiClient(
        async_get_clientsession(hass),
        entry.data[CONF_URL],
        entry.data[CONF_API_KEY],
        entry.data.get(CONF_PROFILE_ID),
    )
    interval = entry.options.get(OPTION_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
    coordinator = SiloDataUpdateCoordinator(
        hass,
        api,
        timedelta(seconds=interval),
        entry.options.get(OPTION_ENABLE_CALENDAR, True),
    )
    try:
        await coordinator.async_config_entry_first_refresh()
    except SiloAuthError as err:
        raise ConfigEntryAuthFailed(str(err)) from err
    except SiloApiError:
        raise

    hass.data[DOMAIN][entry.entry_id] = {"api": api, "coordinator": coordinator}
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(async_reload_entry))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        hass.data[DOMAIN].pop(entry.entry_id)
    return unload_ok


async def async_reload_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)
