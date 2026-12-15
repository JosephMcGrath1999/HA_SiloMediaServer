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
from .catalog_utils import merge_recent_catalog_pages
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
                admin_stats,
                server_status,
                build_info,
                insights_activity,
                insights_library,
                insights_people,
                download_stats,
                download_preparations,
                autoscan_status,
                autoscan_scans,
                accepted_scans,
                running_scans,
                admin_jobs,
                latest_history,
                in_progress_count,
            ) = await asyncio.gather(
                get_timed_account(),
                self.api.get_libraries(),
                self.api.get_sessions(),
                self.api.get_library_realtime_monitoring(),
                get_calendar(),
                self.api.get_admin_dashboard_stats(),
                self.api.get_admin_server_status(),
                self.api.get_admin_build_info(),
                self.api.get_admin_insights_activity(
                    self.hass.config.time_zone or "UTC"
                ),
                self.api.get_admin_insights_library(
                    self.hass.config.time_zone or "UTC"
                ),
                self.api.get_admin_insights_people(
                    self.hass.config.time_zone or "UTC"
                ),
                self.api.get_admin_download_stats(),
                self.api.get_admin_download_preparations(),
                self.api.get_admin_autoscan_status(),
                self.api.get_admin_autoscan_scans(),
                self.api.get_all_admin_autoscan_scans(status="accepted"),
                self.api.get_all_admin_autoscan_scans(status="running"),
                self.api.get_all_admin_jobs(),
                self.api.get_latest_history(),
                self.api.get_progress_count("in_progress"),
            )

            account_id = account.get("id") if isinstance(account, dict) else None

            async def get_download_counts() -> dict[str, Any]:
                if not isinstance(account_id, (str, int)) or isinstance(
                    account_id, bool
                ):
                    return {
                        "authorized": False,
                        "reason": "account_id_unavailable",
                    }
                return await self.api.get_admin_user_download_counts(
                    str(account_id),
                    self.api.profile_id or "",
                )

            catalog_types = ("movie", "series", "episode", "season")
            catalog_pages = await asyncio.gather(
                *(
                    self.api.get_catalog_page(
                        media_type=media_type,
                        limit=5,
                        sort="-added_at",
                    )
                    for media_type in catalog_types
                )
            )
            episode_items: list[dict[str, Any]] = []
            episode_cursor: str | None = None
            episode_total_pages = 0
            while True:
                episode_page = await self.api.get_catalog_page(
                    media_type="episode",
                    limit=200,
                    sort="-added_at",
                    cursor=episode_cursor,
                )
                episode_total_pages += 1
                items = episode_page.get("items")
                if isinstance(items, list):
                    episode_items.extend(
                        item for item in items if isinstance(item, dict)
                    )
                page = episode_page.get("page")
                next_cursor = (
                    page.get("next_cursor")
                    if isinstance(page, dict)
                    else episode_page.get("next_cursor")
                )
                if not isinstance(next_cursor, str) or not next_cursor:
                    break
                if next_cursor == episode_cursor:
                    raise SiloApiError(
                        "Silo catalog pagination returned a repeated episode cursor"
                    )
                episode_cursor = next_cursor
                if episode_total_pages >= 100:
                    raise SiloApiError(
                        "Silo catalog episode pagination exceeded 100 pages"
                    )
            self.logger.debug(
                "Silo catalog polling: episode pages=%d records=%d "
                "newest_page_returned=%d",
                episode_total_pages,
                len(episode_items),
                len(catalog_pages[-2]["items"]),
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
                favorites_count,
                watchlist_count,
                catalog_filters,
                download_counts,
            ) = await asyncio.gather(
                self.api.get_personal_list_count("favorites"),
                self.api.get_personal_list_count("watchlist"),
                self.api.get_catalog_filters(),
                get_download_counts(),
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
        except SiloApiError as err:
            if err.status_code == 429:
                raise UpdateFailed(str(err)) from err
            devices = {"items": [], "authorized": False}

        return {
            "account": account,
            "libraries": libraries,
            "catalog_counts": catalog_counts,
            "library_counts": library_counts,
            "latest_by_type": latest_by_type,
            "recent_additions": merge_recent_catalog_pages(
                catalog_pages,
                limit=5,
            ),
            "catalog_episode_items": episode_items,
            "catalog_filters": catalog_filters,
            "personal_list_counts": {
                "favorites": favorites_count,
                "watchlist": watchlist_count,
            },
            "calendar": calendar,
            "sessions": sessions,
            "realtime_monitoring": realtime_monitoring,
            "devices": devices,
            "admin_stats": admin_stats,
            "server_status": server_status,
            "build_info": build_info,
            "insights_activity": insights_activity,
            "insights_library": insights_library,
            "insights_people": insights_people,
            "download_stats": download_stats,
            "download_preparations": download_preparations,
            "download_counts": download_counts,
            "autoscan_status": autoscan_status,
            "autoscan_scans": autoscan_scans,
            "accepted_scans": accepted_scans,
            "running_scans": running_scans,
            "admin_jobs": admin_jobs,
            "latest_history": latest_history,
            "in_progress_count": in_progress_count,
            "api_response_ms": round(account_response_ms, 2),
            "last_successful_update": datetime.now(timezone.utc).isoformat(),
        }
