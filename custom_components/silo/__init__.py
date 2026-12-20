from __future__ import annotations

from datetime import timedelta
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers.aiohttp_client import async_get_clientsession
import homeassistant.helpers.config_validation as cv
from homeassistant.helpers.typing import ConfigType
import voluptuous as vol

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
from .tv_notifications import async_send_tv_notification

PLATFORMS = ["sensor", "binary_sensor", "event"]

TV_NOTIFICATION_SERVICE = "send_tv_notification"
TV_NOTIFICATION_SCHEMA = vol.Schema(
    {
        vol.Required("entity_id"): cv.entities_domain("notify"),
        vol.Required("title"): cv.string,
        vol.Required("message"): cv.string,
        vol.Optional("poster_url", default=""): cv.string,
        vol.Optional("attach_poster", default=False): cv.boolean,
        vol.Required("background_color"): cv.string,
        vol.Required("fontsize"): cv.string,
        vol.Required("transparency"): vol.All(
            vol.Coerce(int), vol.Range(min=0, max=100)
        ),
        vol.Optional("position", default="bottom-right"): vol.In(
            ["bottom-right", "bottom-left", "top-right", "top-left", "center"]
        ),
    }
)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register actions used by the event notification blueprint."""

    async def async_handle_tv_notification(call: ServiceCall) -> None:
        await async_send_tv_notification(hass, call)

    hass.services.async_register(
        DOMAIN,
        TV_NOTIFICATION_SERVICE,
        async_handle_tv_notification,
        schema=TV_NOTIFICATION_SCHEMA,
    )
    return True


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
