from __future__ import annotations

import asyncio
import logging
from collections import OrderedDict
from typing import Any
from urllib.parse import quote

import aiohttp

from homeassistant.components.event import EventEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .api import SiloApiClient, SiloApiError, SiloAuthError
from .const import DOMAIN
from .events import (
    EVENT_TYPES,
    SiloEventSubscriptionError,
    add_media_details,
    async_iter_events,
    event_for_frame,
)
from .coordinator import SiloDataUpdateCoordinator

_LOGGER = logging.getLogger(__package__)
_RECONNECT_MAX_SECONDS = 60


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    api: SiloApiClient = hass.data[DOMAIN][entry.entry_id]["api"]
    coordinator: SiloDataUpdateCoordinator = hass.data[DOMAIN][entry.entry_id][
        "coordinator"
    ]
    async_add_entities(
        [
            SiloEventEntity(
                api,
                async_get_clientsession(hass),
                coordinator,
                entry,
            )
        ]
    )


class SiloEventEntity(EventEntity):
    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_event_types = list(EVENT_TYPES)
    _attr_should_poll = False

    def __init__(
        self,
        api: SiloApiClient,
        session: aiohttp.ClientSession,
        coordinator: SiloDataUpdateCoordinator,
        entry: ConfigEntry,
    ) -> None:
        self._api = api
        self._session = session
        self._coordinator = coordinator
        self._entry = entry
        self._media_cache: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self._fallback_seen_ids: set[str] = set()
        self._tasks: list[asyncio.Task[None]] = []
        self._attr_name = "Silo Events"
        self._attr_unique_id = f"{entry.entry_id}_events"
        self._attr_device_info = {
            "identifiers": {(DOMAIN, entry.entry_id)},
            "name": "Silo Media Server",
            "manufacturer": "Silo",
            "configuration_url": api.base_url,
        }

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        try:
            capabilities = await self._api.get_events_capabilities()
        except (SiloAuthError, SiloApiError) as err:
            _LOGGER.warning(
                "Silo realtime event capabilities are unavailable: %s; "
                "using catalog polling fallback",
                err,
            )
            self._start_catalog_polling_fallback()
            return

        if capabilities.get("allowed") is not True:
            _LOGGER.warning(
                "Silo realtime event permissions are denied; using catalog polling fallback"
            )
            self._start_catalog_polling_fallback()
            return

        self._tasks = [
            self.hass.async_create_task(
                self._run_channel("catalog", include_profile=False)
            ),
            self.hass.async_create_task(
                self._run_channel("notifications", include_profile=True)
            ),
        ]

    def _start_catalog_polling_fallback(self) -> None:
        for item in self._coordinator.data.get("recent_additions", []):
            if not isinstance(item, dict):
                continue
            content_id = item.get("content_id")
            if not isinstance(content_id, str):
                item_id = item.get("id")
                content_id = str(item_id) if item_id is not None else None
            if content_id:
                self._fallback_seen_ids.add(content_id)

        remove_listener = self._coordinator.async_add_listener(
            self._catalog_fallback_updated
        )
        if hasattr(self, "_entry"):
            self._entry.async_on_unload(remove_listener)

    def _catalog_fallback_updated(self) -> None:
        self.hass.async_create_task(self._async_catalog_fallback_updated())

    async def _async_catalog_fallback_updated(self) -> None:
        recent = self._coordinator.data.get("recent_additions", [])
        if not isinstance(recent, list):
            return

        for item in reversed(recent):
            if not isinstance(item, dict):
                continue
            content_id = item.get("content_id")
            if not isinstance(content_id, str):
                item_id = item.get("id")
                content_id = str(item_id) if item_id is not None else None
            if not content_id or content_id in self._fallback_seen_ids:
                continue

            self._fallback_seen_ids.add(content_id)
            attributes = dict(item)
            attributes.update(
                {
                    "change": "added",
                    "content_id": content_id,
                    "silo_channel": "catalog",
                    "silo_event": "catalog.item.changed",
                }
            )
            await self._async_add_media_details(attributes)
            self._trigger_event("media_added", attributes)
            self.async_write_ha_state()

    async def async_will_remove_from_hass(self) -> None:
        for task in self._tasks:
            task.cancel()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
        await super().async_will_remove_from_hass()

    async def _run_channel(self, channel: str, *, include_profile: bool) -> None:
        retry_seconds = 1
        while True:
            try:
                async for frame in async_iter_events(
                    self._api,
                    self._session,
                    channel,
                    include_profile=include_profile,
                ):
                    retry_seconds = 1
                    converted = event_for_frame(frame)
                    if converted is not None:
                        await self._async_add_media_details(converted[1])
                        self._trigger_event(*converted)
                        self.async_write_ha_state()
                _LOGGER.debug("Silo %s event socket disconnected", channel)
            except asyncio.CancelledError:
                raise
            except (SiloAuthError, SiloEventSubscriptionError) as err:
                _LOGGER.warning(
                    "Silo %s events are unavailable with the configured API key: %s",
                    channel,
                    err,
                )
                return
            except aiohttp.ClientResponseError as err:
                if err.status in (400, 401, 403, 404, 501):
                    _LOGGER.warning(
                        "Silo %s events are unavailable with the configured API key: %s",
                        channel,
                        err,
                    )
                    return
                _LOGGER.warning(
                    "Silo %s event connection failed; retrying: %s",
                    channel,
                    err,
                )
            except SiloApiError as err:
                if err.status_code in (400, 401, 403, 404, 501):
                    _LOGGER.warning(
                        "Silo %s events are unavailable with the configured API key: %s",
                        channel,
                        err,
                    )
                    return
                _LOGGER.warning(
                    "Silo %s event connection failed; retrying: %s",
                    channel,
                    err,
                )
            except (aiohttp.ClientError, asyncio.TimeoutError) as err:
                _LOGGER.warning(
                    "Silo %s event connection failed; retrying: %s",
                    channel,
                    err,
                )

            await asyncio.sleep(retry_seconds)
            retry_seconds = min(retry_seconds * 2, _RECONNECT_MAX_SECONDS)

    async def _async_add_media_details(
        self,
        attributes: dict[str, Any],
    ) -> None:
        add_media_details(attributes, attributes, self._api.base_url)
        content_id = attributes.get("content_id")
        cached_item = (
            self._find_cached_media(content_id)
            if isinstance(content_id, str)
            else None
        )
        if cached_item is not None:
            add_media_details(attributes, cached_item, self._api.base_url)

        has_media_name = isinstance(attributes.get("media_name"), str)
        has_poster = isinstance(attributes.get("poster_url"), str)
        has_episode_name = (
            attributes.get("type") != "episode"
            or isinstance(attributes.get("episode_name"), str)
        )
        if has_media_name and has_poster and has_episode_name:
            return

        if not isinstance(content_id, str) or not content_id:
            return

        detail = self._media_cache.get(content_id)
        if detail is None:
            try:
                response = await self._api.request(
                    "GET",
                    f"/api/v2/catalog/items/{quote(content_id, safe='')}",
                )
            except SiloApiError as err:
                _LOGGER.warning(
                    "Could not load Silo media details for event content %s: %s",
                    content_id,
                    err,
                )
                return
            if not isinstance(response, dict):
                _LOGGER.warning(
                    "Silo media detail response for event content %s is invalid",
                    content_id,
                )
                return
            detail = response
            self._media_cache[content_id] = detail
            self._media_cache.move_to_end(content_id)
            while len(self._media_cache) > 128:
                self._media_cache.popitem(last=False)

        add_media_details(attributes, detail, self._api.base_url)

    def _find_cached_media(self, content_id: str) -> dict[str, Any] | None:
        data = self._coordinator.data
        sources = [data.get("recent_additions", [])]
        latest_by_type = data.get("latest_by_type", {})
        if isinstance(latest_by_type, dict):
            sources.append(list(latest_by_type.values()))
        for source in sources:
            if not isinstance(source, list):
                continue
            for item in source:
                if (
                    isinstance(item, dict)
                    and item.get("content_id") == content_id
                ):
                    return item
        return None
