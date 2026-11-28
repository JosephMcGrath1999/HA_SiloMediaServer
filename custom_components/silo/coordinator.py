from __future__ import annotations

from datetime import timedelta
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import SiloApiClient, SiloApiError, SiloAuthError
from .const import DOMAIN


class SiloDataUpdateCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    def __init__(
        self,
        hass: HomeAssistant,
        api: SiloApiClient,
        update_interval: timedelta,
    ) -> None:
        super().__init__(
            hass,
            logger=hass.data[DOMAIN].get("logger"),
            name=DOMAIN,
            update_interval=update_interval,
        )
        self.api = api

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            account = await self.api.request("GET", "/api/v2/account/me")
            libraries = await self.api.get_libraries()
            catalog_counts = {
                "movie": await self.api.get_catalog_count("movie"),
                "series": await self.api.get_catalog_count("series"),
            }
            sessions = await self.api.get_sessions()
        except SiloAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except SiloApiError as err:
            raise UpdateFailed(str(err)) from err

        try:
            devices = await self.api.get_devices()
        except SiloApiError:
            devices = {"items": [], "authorized": False}

        return {
            "account": account,
            "libraries": libraries,
            "catalog_counts": catalog_counts,
            "sessions": sessions,
            "devices": devices,
        }
