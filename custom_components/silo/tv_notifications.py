from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

import aiohttp
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers.aiohttp_client import async_get_clientsession

_LOGGER = logging.getLogger(__name__)
_MAX_ARTWORK_SIZE = 10 * 1024 * 1024
_ARTWORK_TIMEOUT = aiohttp.ClientTimeout(total=15)


async def async_send_tv_notification(
    hass: HomeAssistant, call: ServiceCall
) -> None:
    """Send a selected-TV notification, optionally with temporary artwork."""
    data = call.data
    targets = data["entity_id"]
    if not targets:
        return

    has_native_action = hass.services.has_service("nfandroidtv", "send_message")
    legacy_targets = (
        [
            entity_id.split(".", 1)[1]
            for entity_id in targets
            if hass.services.has_service("notify", entity_id.split(".", 1)[1])
        ]
        if not has_native_action
        else []
    )
    poster_url = data["poster_url"].strip()
    artwork: tuple[Path, str, str] | None = None

    if data["attach_poster"] and poster_url and (
        has_native_action or legacy_targets
    ):
        artwork = await _async_download_artwork(hass, poster_url)

    try:
        if has_native_action:
            await _async_send_native(hass, targets, data, artwork)
        else:
            await _async_send_legacy_or_generic(
                hass, targets, legacy_targets, data, artwork
            )
    finally:
        if artwork is not None:
            await _async_remove_artwork(hass, artwork[0])


async def _async_send_native(
    hass: HomeAssistant,
    targets: list[str],
    data: dict[str, Any],
    artwork: tuple[Path, str, str] | None,
) -> None:
    """Call the supported NFAndroidTV action and wait for its result."""
    service_data: dict[str, Any] = {
        "title": data["title"],
        "message": data["message"],
        "background_color": data["background_color"],
        "fontsize": data["fontsize"],
        "transparency": f"{data['transparency']}%",
        "position": data.get("position", "bottom-right"),
    }
    if artwork is not None:
        path, media_type, source_id = artwork
        relative_path = path.relative_to(hass.config.media_dirs[source_id]).as_posix()
        service_data["image"] = {
            "media_content_id": f"media-source://media_source/{source_id}/{relative_path}",
            "media_content_type": media_type,
        }

    await hass.services.async_call(
        "nfandroidtv",
        "send_message",
        service_data,
        target={"entity_id": targets},
        blocking=True,
    )


async def _async_send_legacy_or_generic(
    hass: HomeAssistant,
    targets: list[str],
    legacy_targets: list[str],
    data: dict[str, Any],
    artwork: tuple[Path, str, str] | None,
) -> None:
    """Support legacy notify services; otherwise send a text-only notification."""
    legacy_target_set = set(legacy_targets)
    generic_targets = [
        entity_id
        for entity_id in targets
        if entity_id.split(".", 1)[1] not in legacy_target_set
    ]

    for service_name in legacy_targets:
        notify_data = {
            "color": data["background_color"],
            "fontsize": data["fontsize"],
            "transparency": data["transparency"],
            "position": data.get("position", "bottom-right"),
        }
        if artwork is not None:
            artwork_path = str(artwork[0])
            if hass.config.is_allowed_path(artwork_path):
                notify_data["image"] = artwork_path
        await hass.services.async_call(
            "notify",
            service_name,
            {
                "title": data["title"],
                "message": data["message"],
                "data": notify_data,
            },
            blocking=True,
        )

    if generic_targets:
        await hass.services.async_call(
            "notify",
            "send_message",
            {"title": data["title"], "message": data["message"]},
            target={"entity_id": generic_targets},
            blocking=True,
        )


async def _async_download_artwork(
    hass: HomeAssistant, url: str
) -> tuple[Path, str, str] | None:
    """Download a supported image into a registered local media directory."""
    try:
        scheme = urlsplit(url).scheme.lower()
    except ValueError:
        _LOGGER.warning("Skipping TV poster with an invalid URL")
        return None
    if scheme not in ("http", "https"):
        _LOGGER.warning("Skipping TV poster with an unsupported URL scheme")
        return None

    media_dirs = hass.config.media_dirs
    if "local" in media_dirs:
        source_id = "local"
    elif len(media_dirs) == 1:
        source_id = next(iter(media_dirs))
    else:
        _LOGGER.warning(
            "Cannot choose a local media directory for the temporary TV poster"
        )
        return None

    try:
        async with async_get_clientsession(hass).get(
            url, timeout=_ARTWORK_TIMEOUT
        ) as response:
            if response.status != 200:
                _LOGGER.warning(
                    "TV poster download returned HTTP status %s", response.status
                )
                return None

            if (
                response.content_length is not None
                and response.content_length > _MAX_ARTWORK_SIZE
            ):
                _LOGGER.warning("TV poster exceeds the 10 MiB size limit")
                return None

            chunks = bytearray()
            async for chunk in response.content.iter_chunked(64 * 1024):
                chunks.extend(chunk)
                if len(chunks) > _MAX_ARTWORK_SIZE:
                    _LOGGER.warning("TV poster exceeds the 10 MiB size limit")
                    return None

        image_info = _image_info(bytes(chunks))
        if image_info is None:
            _LOGGER.warning("TV poster response is not a supported complete image")
            return None

        suffix, media_type = image_info
        filename = f"{uuid4().hex}.{suffix}"
        media_root = Path(media_dirs[source_id])
        artwork_path = media_root / "silo_media_server" / filename
        await hass.async_add_executor_job(
            _write_artwork, artwork_path, bytes(chunks)
        )
        return artwork_path, media_type, source_id
    except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as err:
        _LOGGER.warning("Unable to download TV poster: %s", err)
        return None


def _image_info(content: bytes) -> tuple[str, str] | None:
    """Return a file extension and MIME type for a complete supported image."""
    if (
        len(content) >= 10
        and content.startswith(b"\xff\xd8\xff")
        and content.endswith(b"\xff\xd9")
    ):
        return "jpg", "image/jpeg"
    if (
        len(content) >= 33
        and content.startswith(b"\x89PNG\r\n\x1a\n")
        and content[8:16] == b"\x00\x00\x00\rIHDR"
        and content.endswith(b"\x00\x00\x00\x00IEND\xaeB`\x82")
    ):
        return "png", "image/png"
    if content.startswith((b"GIF87a", b"GIF89a")) and content.endswith(b";"):
        return "gif", "image/gif"
    if (
        len(content) >= 30
        and content.startswith(b"RIFF")
        and content[8:12] == b"WEBP"
        and int.from_bytes(content[4:8], "little") + 8 <= len(content)
    ):
        return "webp", "image/webp"
    return None


def _write_artwork(path: Path, content: bytes) -> None:
    """Create the uniquely named artwork file without overwriting another run."""
    path.parent.mkdir(parents=True, exist_ok=True)
    created = False
    try:
        with path.open("xb") as artwork_file:
            created = True
            artwork_file.write(content)
    except OSError:
        if created:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                _LOGGER.exception("Unable to remove incomplete TV poster %s", path)
        raise


async def _async_remove_artwork(hass: HomeAssistant, path: Path) -> None:
    """Remove a temporary poster without hiding filesystem cleanup errors."""
    try:
        await hass.async_add_executor_job(path.unlink, True)
    except OSError:
        _LOGGER.exception("Unable to remove temporary TV poster %s", path)
