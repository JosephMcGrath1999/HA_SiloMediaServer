from __future__ import annotations

import asyncio
from importlib.util import find_spec
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch


workspace = Path(__file__).resolve().parents[1]
custom_components = types.ModuleType("custom_components")
custom_components.__path__ = [str(workspace / "custom_components")]
silo_package = types.ModuleType("custom_components.silo")
silo_package.__path__ = [str(workspace / "custom_components" / "silo")]
sys.modules.setdefault("custom_components", custom_components)
sys.modules.setdefault("custom_components.silo", silo_package)

from custom_components.silo.api import SiloApiClient, SiloApiError


class FakeResponse:
    def __init__(self, body, *, status=200, headers=None):
        self.body = body
        self.status = status
        self.headers = headers or {}
        self.session = None

    async def __aenter__(self):
        if self.session is not None:
            self.session.active += 1
            self.session.maximum_active = max(
                self.session.maximum_active,
                self.session.active,
            )
            if self.session.yield_on_enter:
                await asyncio.sleep(0)
        return self

    async def __aexit__(self, exc_type, exc_value, traceback):
        if self.session is not None:
            self.session.active -= 1
        return exc_type is None and exc_value is None and traceback is None

    async def json(self):
        return self.body

    async def text(self):
        return str(self.body)


class FakeSession:
    def __init__(self, body):
        self.bodies = body if isinstance(body, list) else [body]
        self.calls = []
        self.active = 0
        self.maximum_active = 0
        self.yield_on_enter = False

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        body = self.bodies.pop(0)
        response = body if isinstance(body, FakeResponse) else FakeResponse(body)
        response.session = self
        return response


class SiloApiTests(unittest.IsolatedAsyncioTestCase):
    async def test_rate_limit_retries_after_server_delay(self):
        session = FakeSession(
            [
                FakeResponse(
                    {"detail": "rate limited"},
                    status=429,
                    headers={"Retry-After": "2"},
                ),
                {"ok": True},
            ]
        )
        api = SiloApiClient(session, "https://silo.invalid", "secret")
        clock = [100.0]

        async def advance_time(delay):
            clock[0] += delay

        with patch(
            "custom_components.silo.api.asyncio.sleep",
            new_callable=AsyncMock,
        ) as sleep:
            sleep.side_effect = advance_time
            with patch(
                "custom_components.silo.api.monotonic",
                side_effect=lambda: clock[0],
            ):
                response = await api.request("GET", "/api/v2/account/me")

        self.assertEqual(response, {"ok": True})
        self.assertEqual(len(session.calls), 2)
        sleep.assert_awaited_once_with(2.0)

    async def test_requests_are_limited_to_three_concurrently(self):
        session = FakeSession([{"ok": True} for _ in range(8)])
        session.yield_on_enter = True
        api = SiloApiClient(session, "https://silo.invalid", "secret")

        await asyncio.gather(
            *(api.request("GET", f"/api/v2/resource/{index}") for index in range(8))
        )

        self.assertLessEqual(session.maximum_active, 3)

    async def test_rate_limit_error_is_preserved_after_retry(self):
        session = FakeSession(
            [
                FakeResponse(
                    {"detail": "rate limited"},
                    status=429,
                    headers={"Retry-After": "0"},
                ),
                FakeResponse(
                    {"detail": "still rate limited"},
                    status=429,
                    headers={"Retry-After": "0"},
                ),
            ]
        )
        api = SiloApiClient(session, "https://silo.invalid", "secret")

        with self.assertRaises(SiloApiError) as context:
            await api.request("GET", "/api/v2/account/me")

        self.assertEqual(context.exception.status_code, 429)
        self.assertEqual(len(session.calls), 2)

    async def test_catalog_page_reuses_catalog_endpoint_and_filters(self):
        session = FakeSession({"items": [{"title": "Heat"}], "total": 7})
        api = SiloApiClient(session, "https://silo.invalid/", "secret", "profile")

        page = await api.get_catalog_page(
            media_type="movie",
            library_id="4",
            limit=5,
            sort="-added_at",
        )

        self.assertEqual(page["total"], 7)
        method, url, kwargs = session.calls[0]
        self.assertEqual(method, "GET")
        self.assertEqual(url, "https://silo.invalid/api/v2/catalog")
        self.assertEqual(
            kwargs["params"],
            {
                "limit": 5,
                "type": "movie",
                "library_id": "4",
                "sort": "-added_at",
            },
        )
        self.assertEqual(kwargs["headers"]["X-Profile-Id"], "profile")

    async def test_catalog_page_passes_pagination_cursor(self):
        session = FakeSession(
            {
                "items": [{"title": "Next Episode"}],
                "total": 201,
                "page": {"has_more": True, "next_cursor": "cursor-2"},
            }
        )
        api = SiloApiClient(session, "https://silo.invalid", "secret")

        page = await api.get_catalog_page(
            media_type="episode",
            limit=200,
            sort="-added_at",
            cursor="cursor-1",
        )

        method, url, kwargs = session.calls[0]
        self.assertEqual(method, "GET")
        self.assertEqual(url, "https://silo.invalid/api/v2/catalog")
        self.assertEqual(
            kwargs["params"],
            {
                "limit": 200,
                "type": "episode",
                "sort": "-added_at",
                "cursor": "cursor-1",
            },
        )

    async def test_personal_list_count_uses_documented_catalog_query(self):
        session = FakeSession({"items": [], "total": 3})
        api = SiloApiClient(session, "https://silo.invalid", "secret", "profile")

        count = await api.get_personal_list_count("watchlist")

        self.assertEqual(count, 3)
        method, url, kwargs = session.calls[0]
        self.assertEqual(method, "POST")
        self.assertEqual(url, "https://silo.invalid/api/v2/catalog/query")
        self.assertEqual(kwargs["json"], {"source": "watchlist", "limit": 1})

    async def test_calendar_uses_bounded_date_window_parameters(self):
        session = FakeSession({"events": []})
        api = SiloApiClient(session, "https://silo.invalid", "secret", "profile")

        calendar = await api.get_calendar("2026-01-01", "2026-01-31", "UTC")

        self.assertEqual(calendar, {"events": []})
        method, url, kwargs = session.calls[0]
        self.assertEqual(method, "GET")
        self.assertEqual(url, "https://silo.invalid/api/v2/calendar")
        self.assertEqual(
            kwargs["params"],
            {
                "start": "2026-01-01",
                "end": "2026-01-31",
                "timezone": "UTC",
            },
        )

    async def test_catalog_filters_use_shared_filter_endpoint(self):
        session = FakeSession({"technical": {"resolutions": ["1080p", "4K"]}})
        api = SiloApiClient(session, "https://silo.invalid", "secret")

        filters = await api.get_catalog_filters()

        self.assertEqual(filters["technical"]["resolutions"], ["1080p", "4K"])
        self.assertEqual(
            session.calls[0][:2],
            ("GET", "https://silo.invalid/api/v2/catalog/filters"),
        )

    async def test_realtime_monitoring_uses_library_status_endpoint(self):
        session = FakeSession(
            {
                "server_enabled": True,
                "libraries": [{"library_id": "2", "state": "monitoring"}],
            }
        )
        api = SiloApiClient(session, "https://silo.invalid", "secret", "profile")

        report = await api.get_library_realtime_monitoring()

        self.assertTrue(report["authorized"])
        self.assertEqual(report["libraries"][0]["state"], "monitoring")
        self.assertEqual(
            session.calls[0][:2],
            (
                "GET",
                "https://silo.invalid/api/v2/libraries/realtime-monitoring",
            ),
        )

    async def test_events_capabilities_use_profile_header_and_endpoint(self):
        session = FakeSession(
            {
                "allowed": False,
                "state": "available",
                "channels": ["catalog", "notifications"],
            }
        )
        api = SiloApiClient(session, "https://silo.invalid", "secret", "profile")

        capabilities = await api.get_events_capabilities()

        self.assertFalse(capabilities["allowed"])
        self.assertEqual(
            session.calls[0][:2],
            ("GET", "https://silo.invalid/api/v2/events/capabilities"),
        )
        self.assertEqual(
            session.calls[0][2]["headers"]["X-Profile-Id"],
            "profile",
        )

    async def test_realtime_monitoring_rejects_malformed_status(self):
        api = SiloApiClient(
            FakeSession(
                {
                    "server_enabled": "true",
                    "libraries": [{"library_id": "2", "state": "monitoring"}],
                }
            ),
            "https://silo.invalid",
            "secret",
        )

        with self.assertRaises(SiloApiError):
            await api.get_library_realtime_monitoring()

    async def test_catalog_page_rejects_malformed_response(self):
        api = SiloApiClient(
            FakeSession({"items": [], "total": True}),
            "https://silo.invalid",
            "secret",
        )

        with self.assertRaises(SiloApiError):
            await api.get_catalog_page()

    async def test_admin_dashboard_stats_uses_documented_endpoint(self):
        body = {
            "total_files": 12,
            "total_movie_files": 4,
            "total_show_files": 8,
            "total_movies": 4,
            "total_shows": 2,
            "total_storage_bytes": 2048,
            "watch_providers": [],
        }
        session = FakeSession(body)
        api = SiloApiClient(session, "https://silo.invalid", "secret")

        report = await api.get_admin_dashboard_stats()

        self.assertTrue(report["authorized"])
        self.assertEqual(report["total_files"], 12)
        self.assertEqual(
            session.calls[0][:2],
            ("GET", "https://silo.invalid/api/v2/admin/stats"),
        )

    async def test_admin_download_preparations_validate_counts_and_items(self):
        session = FakeSession(
            {
                "counts": {
                    "running": 1,
                    "queued": 2,
                    "retrying": 0,
                    "paused": 0,
                    "failed_recent": 1,
                },
                "items": [
                    {"state": "running", "format": "transcode"},
                    {"state": "queued", "format": "remux"},
                    {"state": "queued", "format": "transcode"},
                    {"state": "failed", "format": "transcode"},
                ],
            }
        )
        api = SiloApiClient(session, "https://silo.invalid", "secret")

        report = await api.get_admin_download_preparations()

        self.assertTrue(report["authorized"])
        self.assertEqual(
            session.calls[0][2]["params"],
            {"limit": 500},
        )

    async def test_admin_download_preparations_reject_invalid_counts(self):
        api = SiloApiClient(
            FakeSession(
                {
                    "counts": {
                        "running": True,
                        "queued": 0,
                        "retrying": 0,
                        "paused": 0,
                        "failed_recent": 0,
                    },
                    "items": [],
                }
            ),
            "https://silo.invalid",
            "secret",
        )

        with self.assertRaises(SiloApiError):
            await api.get_admin_download_preparations()

    async def test_all_admin_jobs_follow_cursor_pages(self):
        session = FakeSession(
            [
                {
                    "items": [{"id": "job-1", "kind": "library_refresh"}],
                    "page": {"has_more": True, "next_cursor": "next"},
                },
                {
                    "items": [{"id": "job-2", "kind": "backup_restore"}],
                    "page": {"has_more": False},
                },
            ]
        )
        api = SiloApiClient(session, "https://silo.invalid", "secret")

        report = await api.get_all_admin_jobs()

        self.assertEqual([job["id"] for job in report["items"]], ["job-1", "job-2"])
        self.assertEqual(session.calls[0][2]["params"], {"limit": 200})
        self.assertEqual(
            session.calls[1][2]["params"],
            {"limit": 200, "cursor": "next"},
        )

    async def test_admin_job_pagination_rejects_missing_next_cursor(self):
        api = SiloApiClient(
            FakeSession(
                {
                    "items": [],
                    "page": {"has_more": True},
                }
            ),
            "https://silo.invalid",
            "secret",
        )

        with self.assertRaises(SiloApiError):
            await api.get_all_admin_jobs()


if __name__ == "__main__":
    unittest.main()
