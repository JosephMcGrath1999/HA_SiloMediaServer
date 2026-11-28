from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from time import perf_counter
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import SiloApiClient, SiloApiError, SiloAuthError
from .const import DOMAIN


class SiloDataUpdateCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    def __init__(
        self,
        hass: HomeAssistant,
        api: SiloApiClient,
        update_interval: timedelta,
        enable_calendar: bool = True,
    ) -> None:
        super().__init__(
            hass,
            logger=hass.data[DOMAIN].get("logger"),
            name=DOMAIN,
            update_interval=update_interval,
        )
        self.api = api
        self.enable_calendar = enable_calendar

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            async def get_timed_account() -> tuple[Any, float]:
                started = perf_counter()
                response = await self.api.request("GET", "/api/v2/account/me")
                return response, round((perf_counter() - started) * 1000, 2)

            async def get_calendar() -> dict[str, Any] | None:
                if not self.enable_calendar:
                    return None
                today = dt_util.now().date()
                return await self.api.get_calendar(
                    today.isoformat(),
                    (today + timedelta(days=30)).isoformat(),
                    self.hass.config.time_zone or "UTC",
                )

            (
                (account, account_response_ms),
                libraries,
                sessions,
                realtime_monitoring,
                calendar,
            ) = await asyncio.gather(
                get_timed_account(),
                self.api.get_libraries(),
                self.api.get_sessions(),
                self.api.get_library_realtime_monitoring(),
                get_calendar(),
            )

            catalog_types = ("movie", "series", "episode", "season")
            catalog_pages = await asyncio.gather(
                *(
                    self.api.get_catalog_page(
                        media_type=media_type,
                        limit=1,
                        sort="-added_at",
                    )
                    for media_type in catalog_types
                )
            )
            catalog_counts = {
                media_type: page["total"]
                for media_type, page in zip(catalog_types, catalog_pages)
            }
            latest_by_type = {
                media_type: (page["items"][0] if page["items"] else None)
                for media_type, page in zip(catalog_types, catalog_pages)
            }
            (
                recent_page,
                favorites_count,
                watchlist_count,
                catalog_filters,
            ) = await asyncio.gather(
                self.api.get_catalog_page(limit=5, sort="-added_at"),
                self.api.get_personal_list_count("favorites"),
                self.api.get_personal_list_count("watchlist"),
                self.api.get_catalog_filters(),
            )
        except SiloAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except SiloApiError as err:
            raise UpdateFailed(str(err)) from err

        library_items = libraries.get("items", [])
        if not isinstance(library_items, list):
            library_items = []
        library_ids = [
            str(library["id"])
            for library in library_items
            if isinstance(library, dict) and library.get("id") is not None
        ]
        try:
            library_pages = await asyncio.gather(
                *(
                    self.api.get_catalog_page(library_id=library_id)
                    for library_id in library_ids
                )
            )
        except SiloAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except SiloApiError as err:
            raise UpdateFailed(str(err)) from err

        library_counts = {
            library_id: page["total"]
            for library_id, page in zip(library_ids, library_pages)
        }

        try:
            devices = await self.api.get_devices()
        except SiloApiError:
            devices = {"items": [], "authorized": False}

        return {
            "account": account,
            "libraries": libraries,
            "catalog_counts": catalog_counts,
            "library_counts": library_counts,
            "latest_by_type": latest_by_type,
            "recent_additions": recent_page["items"],
            "catalog_filters": catalog_filters,
            "personal_list_counts": {
                "favorites": favorites_count,
                "watchlist": watchlist_count,
            },
            "calendar": calendar,
            "sessions": sessions,
            "realtime_monitoring": realtime_monitoring,
            "devices": devices,
            "api_response_ms": round(account_response_ms, 2),
            "last_successful_update": datetime.now(timezone.utc).isoformat(),
        }
