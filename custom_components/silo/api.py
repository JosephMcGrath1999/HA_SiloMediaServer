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
        response = await self.request(
            "GET",
            "/api/v2/catalog",
            params={"type": media_type, "limit": 1},
        )
        if not isinstance(response, dict):
            raise SiloApiError("Silo catalog response is not an object")

        total = response.get("total")
        if not isinstance(total, int) or isinstance(total, bool) or total < 0:
            raise SiloApiError("Silo catalog response has an invalid total")
        return total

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
