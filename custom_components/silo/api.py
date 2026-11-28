from __future__ import annotations

from typing import Any

from aiohttp import ClientSession


class SiloApiError(Exception):
    pass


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

    @property
    def base_url(self) -> str:
        return self._base_url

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
            async with self._session.request(
                method,
                f"{self._base_url}{path}",
                headers=headers,
                params=params,
                json=json,
                timeout=15,
            ) as response:
                if response.status in (401, 403):
                    raise SiloAuthError(f"Authentication rejected: HTTP {response.status}")
                if response.status >= 400:
                    text = await response.text()
                    raise SiloApiError(f"Silo API HTTP {response.status}: {text[:500]}")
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
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"limit": limit}
        if media_type is not None:
            params["type"] = media_type
        if library_id is not None:
            params["library_id"] = library_id
        if sort is not None:
            params["sort"] = sort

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
