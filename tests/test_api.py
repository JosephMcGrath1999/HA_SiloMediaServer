from __future__ import annotations

import sys
import types
import unittest
from pathlib import Path


workspace = Path(__file__).resolve().parents[1]
custom_components = types.ModuleType("custom_components")
custom_components.__path__ = [str(workspace / "custom_components")]
silo_package = types.ModuleType("custom_components.silo")
silo_package.__path__ = [str(workspace / "custom_components" / "silo")]
sys.modules.setdefault("custom_components", custom_components)
sys.modules.setdefault("custom_components.silo", silo_package)

from custom_components.silo.api import SiloApiClient, SiloApiError


class FakeResponse:
    status = 200

    def __init__(self, body):
        self.body = body

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_value, traceback):
        return exc_type is None and exc_value is None and traceback is None

    async def json(self):
        return self.body


class FakeSession:
    def __init__(self, body):
        self.body = body
        self.calls = []

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        return FakeResponse(self.body)


class SiloApiTests(unittest.IsolatedAsyncioTestCase):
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


if __name__ == "__main__":
    unittest.main()
