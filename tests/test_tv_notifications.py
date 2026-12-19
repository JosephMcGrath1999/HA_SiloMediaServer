from __future__ import annotations

import asyncio
from pathlib import Path
import sys
import tempfile
import types
import unittest
from types import SimpleNamespace
from unittest.mock import patch


def _install_home_assistant_stubs() -> None:
    if "homeassistant.core" not in sys.modules:
        homeassistant = types.ModuleType("homeassistant")
        homeassistant.__path__ = []
        core = types.ModuleType("homeassistant.core")
        core.HomeAssistant = type("HomeAssistant", (), {})
        core.ServiceCall = type("ServiceCall", (), {})
        sys.modules["homeassistant"] = homeassistant
        sys.modules["homeassistant.core"] = core

    core = sys.modules["homeassistant.core"]
    core.HomeAssistant = getattr(core, "HomeAssistant", type("HomeAssistant", (), {}))
    core.ServiceCall = getattr(core, "ServiceCall", type("ServiceCall", (), {}))

    if "homeassistant.helpers" not in sys.modules:
        helpers = types.ModuleType("homeassistant.helpers")
        helpers.__path__ = []
        sys.modules["homeassistant.helpers"] = helpers
    if "homeassistant.helpers.aiohttp_client" not in sys.modules:
        aiohttp_client = types.ModuleType("homeassistant.helpers.aiohttp_client")
        aiohttp_client.async_get_clientsession = lambda hass: None
        sys.modules["homeassistant.helpers.aiohttp_client"] = aiohttp_client


_install_home_assistant_stubs()

from custom_components.silo import tv_notifications


_JPEG = b"\xff\xd8\xff" + b"valid-image-data" + b"\xff\xd9"


class FakeResponse:
    def __init__(self, content: bytes, status: int = 200):
        self.content = FakeContent(content)
        self.content_length = len(content)
        self.status = status

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_value, traceback):
        return False


class FakeContent:
    def __init__(self, content: bytes):
        self.content = content

    async def iter_chunked(self, size: int):
        yield self.content


class FakeSession:
    def __init__(self, response: FakeResponse):
        self.response = response
        self.requested = []

    def get(self, url: str, *, timeout):
        self.requested.append((url, timeout))
        return self.response


class FakeServices:
    def __init__(
        self,
        media_root: Path,
        *,
        fail_send: bool = False,
        native_action: bool = True,
    ):
        self.media_root = media_root
        self.fail_send = fail_send
        self.native_action = native_action
        self.calls = []
        self.service_checks = []

    def has_service(self, domain: str, service: str) -> bool:
        self.service_checks.append((domain, service))
        return self.native_action and (domain, service) == (
            "nfandroidtv",
            "send_message",
        )

    async def async_call(
        self, domain, service, service_data, *, target, blocking
    ):
        self.calls.append((domain, service, service_data, target, blocking))
        if self.fail_send:
            raise RuntimeError("TV send failed")


def _fake_hass(
    media_root: Path, *, fail_send: bool = False, native_action: bool = True
):
    services = FakeServices(
        media_root, fail_send=fail_send, native_action=native_action
    )

    async def async_add_executor_job(function, *args):
        return await asyncio.to_thread(function, *args)

    hass = SimpleNamespace(
        config=SimpleNamespace(media_dirs={"local": str(media_root)}),
        services=services,
        async_add_executor_job=async_add_executor_job,
    )
    return hass, services


def _service_call(**overrides):
    data = {
        "entity_id": ["notify.living_room_tv", "notify.bedroom_tv"],
        "title": "New media",
        "message": "A movie was added",
        "poster_url": "http://silo.local/poster.jpg?sig=temporary",
        "attach_poster": True,
        "background_color": "black",
        "fontsize": "medium",
        "transparency": 25,
    }
    data.update(overrides)
    return SimpleNamespace(data=data)


class TVNotificationTests(unittest.IsolatedAsyncioTestCase):
    async def test_no_targets_skips_download_and_tv_service(self):
        with tempfile.TemporaryDirectory() as directory:
            hass, services = _fake_hass(Path(directory))
            session = FakeSession(FakeResponse(_JPEG))

            with patch.object(
                tv_notifications, "async_get_clientsession", return_value=session
            ):
                await tv_notifications.async_send_tv_notification(
                    hass, _service_call(entity_id=[])
                )

            self.assertEqual(session.requested, [])
            self.assertEqual(services.calls, [])
            self.assertEqual(services.service_checks, [])

    async def test_missing_native_action_falls_back_to_text_notify(self):
        with tempfile.TemporaryDirectory() as directory:
            hass, services = _fake_hass(
                Path(directory), native_action=False
            )
            session = FakeSession(FakeResponse(_JPEG))

            with patch.object(
                tv_notifications, "async_get_clientsession", return_value=session
            ):
                await tv_notifications.async_send_tv_notification(
                    hass, _service_call()
                )

            self.assertEqual(session.requested, [])
            self.assertEqual(services.calls[0][0:2], ("notify", "send_message"))
            self.assertNotIn("image", services.calls[0][2])

    async def test_native_notification_uses_configured_position(self):
        with tempfile.TemporaryDirectory() as directory:
            hass, services = _fake_hass(Path(directory))
            session = FakeSession(FakeResponse(_JPEG))

            with patch.object(
                tv_notifications, "async_get_clientsession", return_value=session
            ):
                await tv_notifications.async_send_tv_notification(
                    hass, _service_call(attach_poster=False, position="top-left")
                )

            self.assertEqual(services.calls[0][2]["position"], "top-left")

    async def test_poster_is_unique_for_concurrent_calls_and_removed_after_send(self):
        with tempfile.TemporaryDirectory() as directory:
            media_root = Path(directory)
            hass, services = _fake_hass(media_root)
            session = FakeSession(FakeResponse(_JPEG))
            seen_paths = []

            async def inspect_send(domain, service, service_data, *, target, blocking):
                image_id = service_data["image"]["media_content_id"]
                relative_path = image_id.split("/local/", 1)[1]
                image_path = media_root / relative_path
                self.assertTrue(image_path.is_file())
                seen_paths.append(image_path)
                services.calls.append((domain, service, service_data, target, blocking))
                await asyncio.sleep(0.01)

            services.async_call = inspect_send
            with patch.object(
                tv_notifications, "async_get_clientsession", return_value=session
            ):
                await asyncio.gather(
                    tv_notifications.async_send_tv_notification(
                        hass, _service_call()
                    ),
                    tv_notifications.async_send_tv_notification(
                        hass, _service_call()
                    ),
                )

            self.assertEqual(len(seen_paths), 2)
            self.assertNotEqual(seen_paths[0], seen_paths[1])
            self.assertTrue(all(not path.exists() for path in seen_paths))
            self.assertEqual(
                services.calls[0][3]["entity_id"],
                ["notify.living_room_tv", "notify.bedroom_tv"],
            )
            self.assertTrue(all(call[4] for call in services.calls))

    async def test_failed_download_sends_text_only(self):
        with tempfile.TemporaryDirectory() as directory:
            media_root = Path(directory)
            hass, services = _fake_hass(media_root)
            session = FakeSession(FakeResponse(b"", status=503))

            with patch.object(
                tv_notifications, "async_get_clientsession", return_value=session
            ):
                await tv_notifications.async_send_tv_notification(
                    hass, _service_call()
                )

            self.assertNotIn("image", services.calls[0][2])
            self.assertEqual(list(media_root.rglob("*.jpg")), [])

    async def test_non_image_download_sends_text_only(self):
        with tempfile.TemporaryDirectory() as directory:
            media_root = Path(directory)
            hass, services = _fake_hass(media_root)
            session = FakeSession(FakeResponse(b"<html>not an image</html>"))

            with patch.object(
                tv_notifications, "async_get_clientsession", return_value=session
            ):
                await tv_notifications.async_send_tv_notification(
                    hass, _service_call()
                )

            self.assertNotIn("image", services.calls[0][2])
            self.assertEqual(list(media_root.rglob("*.*")), [])

    async def test_failed_tv_send_still_removes_downloaded_poster(self):
        with tempfile.TemporaryDirectory() as directory:
            media_root = Path(directory)
            hass, _services = _fake_hass(media_root, fail_send=True)
            session = FakeSession(FakeResponse(_JPEG))

            with patch.object(
                tv_notifications, "async_get_clientsession", return_value=session
            ):
                with self.assertRaisesRegex(RuntimeError, "TV send failed"):
                    await tv_notifications.async_send_tv_notification(
                        hass, _service_call()
                    )

            self.assertEqual(list(media_root.rglob("*.jpg")), [])

    async def test_disabled_poster_does_not_download(self):
        with tempfile.TemporaryDirectory() as directory:
            hass, services = _fake_hass(Path(directory))
            session = FakeSession(FakeResponse(_JPEG))

            with patch.object(
                tv_notifications, "async_get_clientsession", return_value=session
            ):
                await tv_notifications.async_send_tv_notification(
                    hass, _service_call(attach_poster=False)
                )

            self.assertEqual(session.requested, [])
            self.assertNotIn("image", services.calls[0][2])
