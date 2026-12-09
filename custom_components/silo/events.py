from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import urlencode, urlsplit, urlunsplit

import aiohttp

from .api import SiloApiClient, SiloApiError
from .artwork import artwork_url

EVENT_TYPES = (
    "media_added",
    "media_removed",
    "media_files_changed",
    "media_metadata_updated",
    "request_submitted",
    "request_approved",
    "request_declined",
    "request_fulfilled",
    "episode_available",
    "watchlist_available",
    "notification",
    "silo_event",
)

_CATALOG_CHANGE_EVENT_TYPES = {
    "added": "media_added",
    "removed": "media_removed",
    "files_changed": "media_files_changed",
    "metadata_updated": "media_metadata_updated",
}
_NOTIFICATION_EVENT_TYPES = {
    "request.submitted": "request_submitted",
    "request.approved": "request_approved",
    "request.declined": "request_declined",
    "request.fulfilled": "request_fulfilled",
    "episode.available": "episode_available",
    "watchlist.available": "watchlist_available",
}


class SiloEventSubscriptionError(Exception):
    """The Silo event socket refused the requested channel."""


def event_for_frame(
    frame: dict[str, Any],
) -> tuple[str, dict[str, Any]] | None:
    if frame.get("type") != "event":
        return None

    channel = frame.get("channel")
    event = frame.get("event")
    data = frame.get("data")
    if not isinstance(channel, str) or not isinstance(event, str):
        return None
    if not isinstance(data, dict):
        data = {}

    event_type = "silo_event"
    if channel == "catalog":
        if event == "catalog.item.changed":
            change = data.get("change")
            if isinstance(change, str):
                event_type = _CATALOG_CHANGE_EVENT_TYPES.get(change, event_type)
        elif event == "library.item_added":
            event_type = "media_added"
    elif channel == "notifications" and event == "notification.created":
        notification_type = data.get("type")
        if isinstance(notification_type, str):
            event_type = _NOTIFICATION_EVENT_TYPES.get(
                notification_type, "notification"
            )

    attributes = dict(data)
    attributes.update(
        {
            "silo_channel": channel,
            "silo_event": event,
        }
    )
    for frame_key, attribute_key in (
        ("event_id", "event_id"),
        ("timestamp", "timestamp"),
    ):
        value = frame.get(frame_key)
        if isinstance(value, str):
            attributes[attribute_key] = value
    if channel == "notifications" and event == "notification.created":
        notification_type = data.get("type")
        if isinstance(notification_type, str):
            attributes["notification_type"] = notification_type
    return event_type, attributes


def add_media_details(
    attributes: dict[str, Any],
    item: dict[str, Any],
    base_url: str,
) -> None:
    for key in (
        "content_id",
        "type",
        "title",
        "series_title",
        "episode_title",
        "season_number",
        "episode_number",
        "series_poster_url",
    ):
        value = item.get(key)
        if value is not None:
            attributes[key] = value

    media_type = item.get("type") or attributes.get("type")
    title = item.get("title") or attributes.get("title")
    series_title = item.get("series_title") or attributes.get("series_title")
    episode_title = item.get("episode_title") or attributes.get("episode_title")
    media_name = series_title or title
    if isinstance(media_name, str) and media_name:
        attributes["media_name"] = media_name

    if media_type == "episode":
        episode_name = episode_title or title
        if isinstance(episode_name, str) and episode_name:
            attributes["episode_name"] = episode_name
    elif isinstance(episode_title, str) and episode_title:
        attributes["episode_name"] = episode_title

    poster_url = artwork_url(item, base_url) or artwork_url(attributes, base_url)
    if poster_url is not None:
        attributes["poster_url"] = poster_url

    series_poster_url = item.get("series_poster_url") or attributes.get(
        "series_poster_url"
    )
    if isinstance(series_poster_url, str):
        normalized_series_poster = artwork_url(
            {"poster_url": series_poster_url},
            base_url,
        )
        if normalized_series_poster is not None:
            attributes["series_poster_url"] = normalized_series_poster


def _websocket_url(base_url: str, channel: str) -> str:
    parsed = urlsplit(base_url)
    scheme = "wss" if parsed.scheme == "https" else "ws"
    path = f"{parsed.path.rstrip('/')}/api/v2/events/ws"
    return urlunsplit(
        (scheme, parsed.netloc, path, urlencode({"channels": channel}), "")
    )


async def async_iter_events(
    api: SiloApiClient,
    session: aiohttp.ClientSession,
    channel: str,
    *,
    include_profile: bool,
) -> AsyncIterator[dict[str, Any]]:
    ticket_response = await api.request(
        "POST",
        "/api/v2/events/ws-ticket",
        include_profile=include_profile,
    )
    ticket = (
        ticket_response.get("ticket")
        if isinstance(ticket_response, dict)
        else None
    )
    if not isinstance(ticket, str) or not ticket:
        raise SiloApiError("Silo events response has no websocket ticket")

    async with session.ws_connect(
        _websocket_url(api.base_url, channel),
        protocols=("silo.events.v2", f"silo.ticket.{ticket}"),
        heartbeat=20,
        max_msg_size=1024 * 1024,
    ) as websocket:
        async for message in websocket:
            if message.type == aiohttp.WSMsgType.ERROR:
                error = websocket.exception()
                if error is not None:
                    raise error
                raise SiloApiError("Silo events websocket returned an error")
            if message.type != aiohttp.WSMsgType.TEXT:
                continue
            try:
                frame = json.loads(message.data)
            except json.JSONDecodeError as err:
                raise SiloApiError(
                    "Silo events websocket sent invalid JSON"
                ) from err
            if not isinstance(frame, dict):
                raise SiloApiError(
                    "Silo events websocket sent a non-object frame"
                )

            frame_type = frame.get("type")
            if frame_type == "hello":
                available = frame.get("available_channels")
                if isinstance(available, list) and channel not in available:
                    raise SiloEventSubscriptionError(
                        f"Silo did not grant the {channel} event channel"
                    )
                if frame.get("required_action") == "subscribe":
                    await websocket.send_json(
                        {"type": "subscribe", "channels": [channel]}
                    )
            elif frame_type == "subscribed":
                accepted = frame.get("channels")
                if not isinstance(accepted, list) or channel not in accepted:
                    rejected = frame.get("rejected", [])
                    reason = next(
                        (
                            item.get("code")
                            for item in rejected
                            if isinstance(item, dict)
                            and item.get("channel") == channel
                            and isinstance(item.get("code"), str)
                        ),
                        "not_granted",
                    )
                    raise SiloEventSubscriptionError(
                        f"Silo refused the {channel} event channel ({reason})"
                    )
            elif frame_type == "error":
                raise SiloEventSubscriptionError(
                    "Silo rejected the events websocket subscription"
                )
            elif frame_type == "event" and frame.get("channel") == channel:
                yield frame
