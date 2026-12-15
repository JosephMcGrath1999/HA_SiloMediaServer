from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from time import monotonic
from typing import Any
from urllib.parse import quote

from aiohttp import ClientSession

_MAX_CONCURRENT_REQUESTS = 3
_RATE_LIMIT_RETRIES = 1
_DEFAULT_RETRY_AFTER = 1.0


class SiloApiError(Exception):
    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class SiloAuthError(SiloApiError):
    pass


class SiloConnectionError(SiloApiError):
    pass


class SiloApiClient:
    def __init__(
        self,
        session: ClientSession,
        base_url: str,
        api_key: str,
        profile_id: str | None = None,
    ) -> None:
        self._session = session
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._profile_id = profile_id
        self._request_semaphore = asyncio.Semaphore(_MAX_CONCURRENT_REQUESTS)
        self._rate_limit_lock = asyncio.Lock()
        self._rate_limit_until = 0.0

    @staticmethod
    def _retry_after_seconds(value: str | None) -> float:
        if value is None:
            return _DEFAULT_RETRY_AFTER
        try:
            return max(0.0, float(value))
        except ValueError:
            try:
                retry_at = parsedate_to_datetime(value)
            except (TypeError, ValueError, OverflowError):
                return _DEFAULT_RETRY_AFTER
            if retry_at.tzinfo is None:
                retry_at = retry_at.replace(tzinfo=timezone.utc)
            return max(0.0, (retry_at - datetime.now(timezone.utc)).total_seconds())

    async def _wait_for_rate_limit(self) -> None:
        while True:
            async with self._rate_limit_lock:
                delay = self._rate_limit_until - monotonic()
            if delay <= 0:
                return
            await asyncio.sleep(delay)

    async def _set_rate_limit(self, delay: float) -> None:
        async with self._rate_limit_lock:
            self._rate_limit_until = max(
                self._rate_limit_until,
                monotonic() + delay,
            )

    @staticmethod
    def _next_cursor(report: dict[str, Any], label: str) -> str | None:
        page = report.get("page")
        if not isinstance(page, dict) or type(page.get("has_more")) is not bool:
            raise SiloApiError(f"Silo {label} response has an invalid page")
        if not page["has_more"]:
            return None
        cursor = page.get("next_cursor")
        if not isinstance(cursor, str) or not cursor:
            raise SiloApiError(f"Silo {label} response has no next cursor")
        return cursor

    @property
    def base_url(self) -> str:
        return self._base_url

    @property
    def profile_id(self) -> str | None:
        return self._profile_id

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json: dict[str, Any] | None = None,
        include_profile: bool = True,
    ) -> Any:
        headers = {"Authorization": f"Bearer {self._api_key}"}
        if include_profile and self._profile_id is not None:
            headers["X-Profile-Id"] = self._profile_id
        try:
            for attempt in range(_RATE_LIMIT_RETRIES + 1):
                await self._wait_for_rate_limit()
                async with self._request_semaphore:
                    await self._wait_for_rate_limit()
                    async with self._session.request(
                        method,
                        f"{self._base_url}{path}",
                        headers=headers,
                        params=params,
                        json=json,
                        timeout=15,
                    ) as response:
                        if response.status == 429:
                            await self._set_rate_limit(
                                self._retry_after_seconds(
                                    response.headers.get("Retry-After")
                                )
                            )
                            if attempt < _RATE_LIMIT_RETRIES:
                                continue
                        if response.status in (401, 403):
                            raise SiloAuthError(
                                f"Authentication rejected: HTTP {response.status}"
                            )
                        if response.status >= 400:
                            text = await response.text()
                            raise SiloApiError(
                                f"Silo API HTTP {response.status}: {text[:500]}",
                                status_code=response.status,
                            )
                        if response.status == 204:
                            return None
                        return await response.json()
        except SiloApiError:
            raise
        except Exception as err:
            raise SiloConnectionError(str(err)) from err

    async def validate_connection(self) -> dict[str, Any]:
        return await self.request("GET", "/api/v2/account/me")

    async def get_profiles(self) -> dict[str, Any]:
        response = await self.request(
            "GET",
            "/api/v2/profiles",
            include_profile=False,
        )
        if not isinstance(response, dict):
            raise SiloApiError("Silo profiles response is not an object")
        return response

    async def get_events_capabilities(self) -> dict[str, Any]:
        response = await self.request(
            "GET",
            "/api/v2/events/capabilities",
        )
        if not isinstance(response, dict):
            raise SiloApiError("Silo events capabilities response is not an object")
        return response

    async def get_admin_capabilities(self) -> dict[str, Any]:
        try:
            return await self.request("GET", "/api/v2/admin/sessions/capabilities")
        except SiloAuthError:
            return {"available": False, "authorized": False}

    async def get_libraries(self) -> dict[str, Any]:
        try:
            return await self.request("GET", "/api/v2/libraries")
        except SiloAuthError:
            return {"items": [], "authorized": False}

    async def get_catalog_count(self, media_type: str) -> int:
        response = await self.get_catalog_page(media_type=media_type)
        total = response.get("total")
        if not isinstance(total, int) or isinstance(total, bool) or total < 0:
            raise SiloApiError("Silo catalog response has an invalid total")
        return total

    async def get_catalog_page(
        self,
        *,
        media_type: str | None = None,
        library_id: str | None = None,
        limit: int = 1,
        sort: str | None = None,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"limit": limit}
        if media_type is not None:
            params["type"] = media_type
        if library_id is not None:
            params["library_id"] = library_id
        if sort is not None:
            params["sort"] = sort
        if cursor is not None:
            params["cursor"] = cursor

        response = await self.request("GET", "/api/v2/catalog", params=params)
        if not isinstance(response, dict):
            raise SiloApiError("Silo catalog response is not an object")
        total = response.get("total")
        if not isinstance(total, int) or isinstance(total, bool) or total < 0:
            raise SiloApiError("Silo catalog response has an invalid total")
        if not isinstance(response.get("items"), list):
            raise SiloApiError("Silo catalog response has no items list")
        return response

    async def get_personal_list_count(self, source: str) -> int:
        if source not in ("favorites", "watchlist"):
            raise ValueError("Unsupported personal catalog source")
        response = await self.request(
            "POST",
            "/api/v2/catalog/query",
            json={"source": source, "limit": 1},
        )
        if not isinstance(response, dict):
            raise SiloApiError("Silo catalog query response is not an object")
        total = response.get("total")
        if not isinstance(total, int) or isinstance(total, bool) or total < 0:
            raise SiloApiError("Silo catalog query response has an invalid total")
        return total

    async def get_calendar(
        self,
        start: str,
        end: str,
        timezone: str,
    ) -> dict[str, Any]:
        response = await self.request(
            "GET",
            "/api/v2/calendar",
            params={"start": start, "end": end, "timezone": timezone},
        )
        if not isinstance(response, dict) or not isinstance(
            response.get("events"), list
        ):
            raise SiloApiError("Silo calendar response has no events list")
        return response

    async def get_catalog_filters(self) -> dict[str, Any]:
        response = await self.request("GET", "/api/v2/catalog/filters")
        if not isinstance(response, dict):
            raise SiloApiError("Silo catalog filters response is not an object")
        return response

    async def get_library_realtime_monitoring(self) -> dict[str, Any]:
        try:
            response = await self.request(
                "GET",
                "/api/v2/libraries/realtime-monitoring",
            )
        except SiloAuthError:
            return {"libraries": [], "authorized": False}
        if (
            not isinstance(response, dict)
            or type(response.get("server_enabled")) is not bool
            or not isinstance(response.get("libraries"), list)
            or any(
                not isinstance(library, dict)
                or not isinstance(library.get("library_id"), (str, int))
                or isinstance(library.get("library_id"), bool)
                or not isinstance(library.get("state"), str)
                for library in response["libraries"]
            )
        ):
            raise SiloApiError(
                "Silo realtime monitoring response has invalid server or library status"
            )
        return {**response, "authorized": True}

    async def get_sessions(self) -> dict[str, Any]:
        try:
            return await self.request("GET", "/api/v2/admin/sessions")
        except SiloAuthError:
            return {"items": [], "authorized": False}

    async def get_devices(self) -> dict[str, Any]:
        try:
            return await self.request("GET", "/api/v2/admin/devices")
        except SiloAuthError:
            return {"items": [], "authorized": False}

    async def get_admin_report(
        self,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        list_fields: tuple[str, ...] = (),
        object_fields: tuple[str, ...] = (),
        int_fields: tuple[str, ...] = (),
    ) -> dict[str, Any]:
        try:
            response = await self.request("GET", path, params=params)
        except SiloAuthError:
            return {"authorized": False}
        except SiloApiError as err:
            if err.status_code in (404, 501, 503):
                return {"authorized": False, "reason": "unavailable"}
            raise
        if not isinstance(response, dict):
            raise SiloApiError(f"Silo {path} response is not an object")
        if any(not isinstance(response.get(field), list) for field in list_fields):
            raise SiloApiError(f"Silo {path} response has an invalid list")
        if any(not isinstance(response.get(field), dict) for field in object_fields):
            raise SiloApiError(f"Silo {path} response has an invalid object")
        if any(
            not isinstance(response.get(field), int)
            or isinstance(response.get(field), bool)
            for field in int_fields
        ):
            raise SiloApiError(f"Silo {path} response has an invalid count")
        return {**response, "authorized": True}

    async def get_admin_dashboard_stats(self) -> dict[str, Any]:
        return await self.get_admin_report(
            "/api/v2/admin/stats",
            list_fields=("watch_providers",),
            int_fields=(
                "total_files",
                "total_movies",
                "total_movie_files",
                "total_shows",
                "total_show_files",
                "total_storage_bytes",
            ),
        )

    async def get_admin_server_status(self) -> dict[str, Any]:
        return await self.get_admin_report(
            "/api/v2/admin/server/status",
            object_fields=("health",),
        )

    async def get_admin_build_info(self) -> dict[str, Any]:
        report = await self.get_admin_report("/api/v2/admin/system/build")
        if report.get("authorized") and not isinstance(report.get("display"), str):
            raise SiloApiError("Silo build response has no display version")
        return report

    async def get_admin_insights_activity(self, timezone: str) -> dict[str, Any]:
        return await self.get_admin_report(
            "/api/v2/admin/insights/activity",
            params={"range": "all", "tz": timezone},
            object_fields=("summary",),
        )

    async def get_admin_insights_library(self, timezone: str) -> dict[str, Any]:
        return await self.get_admin_report(
            "/api/v2/admin/insights/library",
            params={"range": "all", "tz": timezone},
            object_fields=("summary",),
            list_fields=("libraries",),
        )

    async def get_admin_insights_people(self, timezone: str) -> dict[str, Any]:
        params = {
            "range": "all",
            "tz": timezone,
            "limit": 100,
            "offset": 0,
        }
        report = await self.get_admin_report(
            "/api/v2/admin/insights/people",
            params=params,
            list_fields=("accounts", "top_profiles"),
            int_fields=("total_accounts",),
        )
        if report.get("authorized") is not True:
            return report

        accounts = list(report["accounts"])
        total_accounts = report["total_accounts"]
        while len(accounts) < total_accounts and len(accounts) <= 10000:
            params["offset"] = len(accounts)
            page = await self.get_admin_report(
                "/api/v2/admin/insights/people",
                params=params,
                list_fields=("accounts", "top_profiles"),
                int_fields=("total_accounts",),
            )
            if page.get("authorized") is not True:
                return page
            page_accounts = page["accounts"]
            if not page_accounts:
                raise SiloApiError("Silo insights people response ended before all accounts")
            accounts.extend(page_accounts)
        return {
            **report,
            "accounts": accounts,
            "profiles_complete": len(accounts) >= total_accounts,
        }

    async def get_admin_download_stats(self) -> dict[str, Any]:
        return await self.get_admin_report(
            "/api/v2/admin/stats/downloads",
            params={"limit": 1},
        )

    async def get_admin_download_preparations(self) -> dict[str, Any]:
        report = await self.get_admin_report(
            "/api/v2/admin/downloads/preparations",
            params={"limit": 500},
            object_fields=("counts",),
            list_fields=("items",),
        )
        if report.get("authorized") is not True:
            return report
        counts = report["counts"]
        count_fields = ("running", "queued", "retrying", "paused", "failed_recent")
        if any(
            not isinstance(counts.get(field), int)
            or isinstance(counts.get(field), bool)
            or counts[field] < 0
            for field in count_fields
        ):
            raise SiloApiError("Silo download preparations response has invalid counts")
        if any(
            not isinstance(item, dict)
            or item.get("state")
            not in {"running", "queued", "retrying", "paused", "failed"}
            or item.get("format") not in {"remux", "transcode"}
            for item in report["items"]
        ):
            raise SiloApiError("Silo download preparations response has an invalid item")
        return report

    async def get_admin_autoscan_status(self) -> dict[str, Any]:
        return await self.get_admin_report(
            "/api/v2/admin/autoscan/status",
            list_fields=("sources", "running_polls"),
            int_fields=("active_scans", "accepted_scans", "running_scans"),
        )

    async def get_admin_autoscan_scans(
        self,
        *,
        status: str | None = None,
        limit: int = 200,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"limit": limit}
        if status is not None:
            params["status"] = status
        if cursor is not None:
            params["cursor"] = cursor
        return await self.get_admin_report(
            "/api/v2/admin/autoscan/scans",
            params=params,
            object_fields=("page",),
            list_fields=("items",),
        )

    async def get_all_admin_autoscan_scans(
        self,
        status: str,
    ) -> dict[str, Any]:
        items: list[dict[str, Any]] = []
        cursor: str | None = None
        seen_cursors: set[str] = set()
        while True:
            report = await self.get_admin_autoscan_scans(
                status=status,
                cursor=cursor,
            )
            if report.get("authorized") is not True:
                return report
            page_items = report["items"]
            if any(not isinstance(item, dict) for item in page_items):
                raise SiloApiError("Silo autoscan response has an invalid scan")
            items.extend(page_items)
            next_cursor = self._next_cursor(report, "autoscan")
            if next_cursor is None:
                return {**report, "items": items}
            if next_cursor in seen_cursors:
                raise SiloApiError("Silo autoscan response repeated a cursor")
            seen_cursors.add(next_cursor)
            cursor = next_cursor

    async def get_admin_jobs(
        self,
        *,
        limit: int = 200,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"limit": limit}
        if cursor is not None:
            params["cursor"] = cursor
        return await self.get_admin_report(
            "/api/v2/admin/jobs",
            params=params,
            object_fields=("page",),
            list_fields=("items",),
        )

    async def get_all_admin_jobs(self) -> dict[str, Any]:
        items: list[dict[str, Any]] = []
        cursor: str | None = None
        seen_cursors: set[str] = set()
        while True:
            report = await self.get_admin_jobs(cursor=cursor)
            if report.get("authorized") is not True:
                return report
            page_items = report["items"]
            if any(not isinstance(item, dict) for item in page_items):
                raise SiloApiError("Silo admin jobs response has an invalid job")
            items.extend(page_items)
            next_cursor = self._next_cursor(report, "admin jobs")
            if next_cursor is None:
                return {**report, "items": items}
            if next_cursor in seen_cursors:
                raise SiloApiError("Silo admin jobs response repeated a cursor")
            seen_cursors.add(next_cursor)
            cursor = next_cursor

    async def get_latest_history(self) -> dict[str, Any]:
        try:
            response = await self.request(
                "GET",
                "/api/v2/history",
                params={"limit": 1},
            )
        except SiloAuthError:
            return {"authorized": False, "items": []}
        except SiloApiError as err:
            if err.status_code in (404, 501, 503):
                return {"authorized": False, "reason": "unavailable", "items": []}
            raise
        if not isinstance(response, dict) or not isinstance(
            response.get("items"), list
        ):
            raise SiloApiError("Silo history response has no items list")
        return {**response, "authorized": True}

    async def get_progress_count(self, status: str) -> dict[str, Any]:
        if status not in ("in_progress", "completed"):
            raise ValueError("Unsupported progress status")
        cursor: str | None = None
        seen_cursors: set[str] = set()
        count = 0
        while True:
            params: dict[str, Any] = {"status": status, "limit": 200}
            if cursor is not None:
                params["cursor"] = cursor
            try:
                response = await self.request(
                    "GET", "/api/v2/progress", params=params
                )
            except SiloAuthError:
                return {"authorized": False}
            except SiloApiError as err:
                if err.status_code in (404, 501, 503):
                    return {"authorized": False, "reason": "unavailable"}
                raise
            if (
                not isinstance(response, dict)
                or not isinstance(response.get("items"), list)
                or not isinstance(response.get("page"), dict)
            ):
                raise SiloApiError("Silo progress response has an invalid page")
            count += len(response["items"])
            next_cursor = self._next_cursor(response, "progress")
            if next_cursor is None:
                return {"count": count, "authorized": True}
            if next_cursor in seen_cursors:
                raise SiloApiError("Silo progress response repeated a cursor")
            seen_cursors.add(next_cursor)
            cursor = next_cursor

    async def get_admin_user_download_counts(
        self,
        user_id: str,
        profile_id: str,
    ) -> dict[str, Any]:
        path = f"/api/v2/admin/users/{quote(user_id, safe='')}/downloads"
        cursor: str | None = None
        seen_cursors: set[str] = set()
        counts = {
            "preparing": 0,
            "ready": 0,
            "downloading": 0,
            "completed": 0,
            "failed": 0,
            "revoked": 0,
        }
        while True:
            params: dict[str, Any] = {"limit": 200, "profile_id": profile_id}
            if cursor is not None:
                params["cursor"] = cursor
            try:
                response = await self.request("GET", path, params=params)
            except SiloAuthError:
                return {"authorized": False}
            except SiloApiError as err:
                if err.status_code in (404, 501, 503):
                    return {"authorized": False, "reason": "unavailable"}
                raise
            if (
                not isinstance(response, dict)
                or not isinstance(response.get("items"), list)
                or not isinstance(response.get("page"), dict)
            ):
                raise SiloApiError("Silo user downloads response has an invalid page")
            for item in response["items"]:
                if not isinstance(item, dict) or not isinstance(item.get("status"), str):
                    raise SiloApiError("Silo user downloads response has an invalid item")
                state = item["status"]
                if state not in counts:
                    raise SiloApiError("Silo user downloads response has an unknown status")
                counts[state] += 1
            next_cursor = self._next_cursor(response, "user downloads")
            if next_cursor is None:
                return {**counts, "authorized": True}
            if next_cursor in seen_cursors:
                raise SiloApiError("Silo user downloads response repeated a cursor")
            seen_cursors.add(next_cursor)
            cursor = next_cursor
