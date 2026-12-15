from __future__ import annotations

import json
import sys
import types
import unittest
from pathlib import Path
from types import SimpleNamespace

import aiohttp


workspace = Path(__file__).resolve().parents[1]
custom_components = types.ModuleType("custom_components")
custom_components.__path__ = [str(workspace / "custom_components")]
silo_package = types.ModuleType("custom_components.silo")
silo_package.__path__ = [str(workspace / "custom_components" / "silo")]
sys.modules.setdefault("custom_components", custom_components)
sys.modules.setdefault("custom_components.silo", silo_package)

from custom_components.silo.catalog_utils import (
    catalog_media_availability,
    merge_recent_catalog_pages,
)
from custom_components.silo.events import (
    SiloEventSubscriptionError,
    add_media_details,
    async_iter_events,
    event_for_frame,
)


class SiloEventsTests(unittest.TestCase):
    def test_recent_additions_merge_media_types_by_added_at(self):
        pages = [
            {
                "items": [
                    {
                        "type": "series",
                        "title": "Older Show",
                        "added_at": "2026-12-01T10:00:00Z",
                    }
                ]
            },
            {
                "items": [
                    {
                        "type": "episode",
                        "title": "New Episode",
                        "added_at": "2026-12-02T10:00:00Z",
                    }
                ]
            },
        ]

        recent = merge_recent_catalog_pages(pages, limit=5)

        self.assertEqual(recent[0]["title"], "New Episode")
        self.assertEqual([item["type"] for item in recent], ["episode", "series"])

    def test_media_availability_tracks_false_to_true_file_state(self):
        unavailable, unavailable_files = catalog_media_availability(
            {"content_id": "episode-1", "files": []}
        )
        available, available_files = catalog_media_availability(
            {
                "content_id": "episode-1",
                "files": [{"file_id": "file-1", "path": "/media/e1.mkv"}],
            }
        )

        self.assertFalse(unavailable)
        self.assertEqual(unavailable_files, ())
        self.assertTrue(available)
        self.assertIn("file_id:file-1", available_files)

    def test_media_availability_does_not_guess_from_missing_fields(self):
        available, signatures = catalog_media_availability(
            {"content_id": "episode-1", "title": "Episode"}
        )

        self.assertIsNone(available)
        self.assertEqual(signatures, ())

    def test_file_replacement_does_not_report_false_availability_transition(self):
        previous, _ = catalog_media_availability(
            {"files": [{"file_id": "file-1"}]}
        )
        replacement, _ = catalog_media_availability(
            {"files": [{"file_id": "file-2"}]}
        )

        self.assertTrue(previous)
        self.assertTrue(replacement)
        self.assertFalse(previous is False and replacement is True)

    def test_media_added_frame_maps_to_home_assistant_event(self):
        result = event_for_frame(
            {
                "type": "event",
                "channel": "catalog",
                "event": "catalog.item.changed",
                "event_id": "event-1",
                "timestamp": "2026-12-02T10:00:00Z",
                "data": {
                    "change": "added",
                    "content_id": "episode-1",
                    "library_id": "3",
                },
            }
        )

        self.assertIsNotNone(result)
        event_type, attributes = result
        self.assertEqual(event_type, "media_added")
        self.assertEqual(attributes["content_id"], "episode-1")
        self.assertEqual(attributes["library_id"], "3")
        self.assertEqual(attributes["silo_event"], "catalog.item.changed")

    def test_request_fulfilled_notification_maps_to_event(self):
        result = event_for_frame(
            {
                "type": "event",
                "channel": "notifications",
                "event": "notification.created",
                "data": {
                    "id": "delivery-1",
                    "type": "request.fulfilled",
                    "series_title": "Example Show",
                },
            }
        )

        self.assertIsNotNone(result)
        event_type, attributes = result
        self.assertEqual(event_type, "request_fulfilled")
        self.assertEqual(attributes["notification_type"], "request.fulfilled")
        self.assertEqual(attributes["series_title"], "Example Show")

    def test_episode_event_includes_series_episode_and_normalized_artwork(self):
        attributes = {"content_id": "episode-1"}

        add_media_details(
            attributes,
            {
                "content_id": "episode-1",
                "type": "episode",
                "title": "The Pilot",
                "series_title": "Example Show",
                "poster_url": "/api/v2/catalog/items/episode-1/poster",
            },
            "https://silo.invalid/base/",
        )

        self.assertEqual(attributes["media_name"], "Example Show")
        self.assertEqual(attributes["episode_name"], "The Pilot")
        self.assertEqual(
            attributes["poster_url"],
            "https://silo.invalid/base/api/v2/catalog/items/episode-1/poster",
        )


class FakeApi:
    base_url = "https://silo.invalid/base"

    def __init__(self):
        self.request_args = None

    async def request(self, method, path, *, include_profile=True):
        self.request_args = (method, path, include_profile)
        return {"ticket": "one-time"}


class FakeWebSocket:
    def __init__(self, frames):
        self.frames = frames
        self.sent_json = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_value, traceback):
        return False

    async def send_json(self, data):
        self.sent_json.append(data)

    def __aiter__(self):
        async def frames():
            for frame in self.frames:
                yield SimpleNamespace(
                    type=aiohttp.WSMsgType.TEXT,
                    data=json.dumps(frame),
                )

        return frames()


class FakeSession:
    def __init__(self, frames):
        self.websocket = FakeWebSocket(frames)
        self.connect_args = None

    def ws_connect(self, url, **kwargs):
        self.connect_args = (url, kwargs)
        return self.websocket


class SiloEventSocketTests(unittest.IsolatedAsyncioTestCase):
    async def test_declares_channel_and_uses_ticket_subprotocol(self):
        api = FakeApi()
        session = FakeSession(
            [
                {"type": "hello", "available_channels": ["catalog"]},
                {"type": "subscribed", "channels": ["catalog"]},
                {
                    "type": "event",
                    "channel": "catalog",
                    "event": "catalog.item.changed",
                    "data": {"change": "added"},
                },
            ]
        )

        frames = [
            frame
            async for frame in async_iter_events(
                api,
                session,
                "catalog",
                include_profile=False,
            )
        ]

        self.assertEqual(api.request_args, ("POST", "/api/v2/events/ws-ticket", False))
        url, options = session.connect_args
        self.assertEqual(
            url,
            "wss://silo.invalid/base/api/v2/events/ws?channels=catalog",
        )
        self.assertEqual(
            options["protocols"],
            ("silo.events.v2", "silo.ticket.one-time"),
        )
        self.assertEqual(len(frames), 1)
        self.assertEqual(session.websocket.sent_json, [])

    async def test_subscribes_when_server_requires_subscribe_frame(self):
        api = FakeApi()
        session = FakeSession(
            [
                {
                    "type": "hello",
                    "available_channels": ["catalog"],
                    "required_action": "subscribe",
                },
                {"type": "subscribed", "channels": ["catalog"]},
                {
                    "type": "event",
                    "channel": "catalog",
                    "event": "catalog.item.changed",
                    "data": {"change": "added"},
                },
            ]
        )

        frames = [
            frame
            async for frame in async_iter_events(
                api,
                session,
                "catalog",
                include_profile=False,
            )
        ]

        self.assertEqual(
            session.websocket.sent_json,
            [{"type": "subscribe", "channels": ["catalog"]}],
        )
        self.assertEqual(len(frames), 1)

    async def test_stops_when_server_does_not_grant_channel(self):
        api = FakeApi()
        session = FakeSession(
            [{"type": "hello", "available_channels": ["notifications"]}]
        )

        with self.assertRaises(SiloEventSubscriptionError):
            async for _ in async_iter_events(
                api,
                session,
                "catalog",
                include_profile=False,
            ):
                pass
