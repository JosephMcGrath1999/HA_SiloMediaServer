from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import SiloDataUpdateCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: SiloDataUpdateCoordinator = hass.data[DOMAIN][entry.entry_id]["coordinator"]
    entities: list[BinarySensorEntity] = [
        SiloServerAvailableBinarySensor(coordinator, entry),
        SiloServerHealthyBinarySensor(coordinator, entry),
        SiloLibraryScanningBinarySensor(coordinator, entry),
        SiloPlaybackBinarySensor(coordinator, entry, "active"),
        SiloPlaybackBinarySensor(coordinator, entry, "paused"),
        SiloRealtimeMonitoringBinarySensor(coordinator, entry),
    ]
    library_ids: set[str] = set()
    libraries = coordinator.data.get("libraries", {}).get("items", [])
    if isinstance(libraries, list):
        for library in libraries:
            if isinstance(library, dict) and library.get("id") is not None:
                library_ids.add(str(library["id"]))
                entities.extend(
                    (
                        SiloLibraryBinarySensor(
                            coordinator, entry, library, "enabled"
                        ),
                        SiloLibraryBinarySensor(
                            coordinator, entry, library, "realtime_monitoring"
                        ),
                    )
                )
    async_add_entities(entities)

    def add_new_libraries() -> None:
        current = coordinator.data.get("libraries", {}).get("items", [])
        if not isinstance(current, list):
            return
        new_entities: list[BinarySensorEntity] = []
        for library in current:
            if (
                not isinstance(library, dict)
                or library.get("id") is None
                or str(library["id"]) in library_ids
            ):
                continue
            library_ids.add(str(library["id"]))
            new_entities.extend(
                (
                    SiloLibraryBinarySensor(coordinator, entry, library, "enabled"),
                    SiloLibraryBinarySensor(
                        coordinator, entry, library, "realtime_monitoring"
                    ),
                )
            )
        if new_entities:
            async_add_entities(new_entities)

    entry.async_on_unload(coordinator.async_add_listener(add_new_libraries))


class SiloServerAvailableBinarySensor(
    CoordinatorEntity[SiloDataUpdateCoordinator],
    BinarySensorEntity,
):
    _attr_has_entity_name = True
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(
        self,
        coordinator: SiloDataUpdateCoordinator,
        entry: ConfigEntry,
    ) -> None:
        super().__init__(coordinator)
        self._attr_name = "Server Online"
        self._attr_unique_id = f"{entry.entry_id}_server_available"
        self._attr_device_info = {
            "identifiers": {(DOMAIN, entry.entry_id)},
            "name": "Silo Media Server",
            "manufacturer": "Silo",
            "configuration_url": coordinator.api.base_url,
        }

    @property
    def is_on(self) -> bool:
        return self.coordinator.last_update_success


class SiloServerHealthyBinarySensor(
    CoordinatorEntity[SiloDataUpdateCoordinator],
    BinarySensorEntity,
):
    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(
        self,
        coordinator: SiloDataUpdateCoordinator,
        entry: ConfigEntry,
    ) -> None:
        super().__init__(coordinator)
        self._attr_name = "Server Healthy"
        self._attr_unique_id = f"{entry.entry_id}_server_healthy"
        self._attr_device_info = {
            "identifiers": {(DOMAIN, entry.entry_id)},
            "name": "Silo Media Server",
            "manufacturer": "Silo",
            "configuration_url": coordinator.api.base_url,
        }

    def _components(self) -> list[dict[str, Any]]:
        report = self.coordinator.data.get("server_status", {})
        health = report.get("health") if isinstance(report, dict) else None
        if not isinstance(health, dict):
            return []
        return [
            component
            for component in (health.get("postgres"), health.get("redis"))
            if isinstance(component, dict) and component.get("configured") is True
        ]

    @property
    def available(self) -> bool:
        report = self.coordinator.data.get("server_status", {})
        return (
            super().available
            and isinstance(report, dict)
            and report.get("authorized") is True
            and bool(self._components())
            and all(isinstance(component.get("ok"), bool) for component in self._components())
        )

    @property
    def is_on(self) -> bool:
        return all(component.get("ok") is True for component in self._components())


class SiloLibraryScanningBinarySensor(
    CoordinatorEntity[SiloDataUpdateCoordinator],
    BinarySensorEntity,
):
    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(
        self,
        coordinator: SiloDataUpdateCoordinator,
        entry: ConfigEntry,
    ) -> None:
        super().__init__(coordinator)
        self._attr_name = "Library Scanning Active"
        self._attr_unique_id = f"{entry.entry_id}_library_scanning_active"
        self._attr_device_info = {
            "identifiers": {(DOMAIN, entry.entry_id)},
            "name": "Silo Media Server",
            "manufacturer": "Silo",
            "configuration_url": coordinator.api.base_url,
        }

    @property
    def available(self) -> bool:
        report = self.coordinator.data.get("autoscan_status", {})
        return (
            super().available
            and isinstance(report, dict)
            and report.get("authorized") is True
            and isinstance(report.get("running_scans"), int)
        )

    @property
    def is_on(self) -> bool:
        report = self.coordinator.data.get("autoscan_status", {})
        running_scans = report.get("running_scans", 0) if isinstance(report, dict) else 0
        return isinstance(running_scans, int) and running_scans > 0


class SiloPlaybackBinarySensor(
    CoordinatorEntity[SiloDataUpdateCoordinator],
    BinarySensorEntity,
):
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: SiloDataUpdateCoordinator,
        entry: ConfigEntry,
        metric: str,
    ) -> None:
        super().__init__(coordinator)
        self.metric = metric
        self._attr_name = (
            "Playback Active" if metric == "active" else "Playback Paused"
        )
        self._attr_unique_id = f"{entry.entry_id}_playback_{metric}"
        self._attr_device_info = {
            "identifiers": {(DOMAIN, entry.entry_id)},
            "name": "Silo Media Server",
            "manufacturer": "Silo",
            "configuration_url": coordinator.api.base_url,
        }

    @property
    def available(self) -> bool:
        return (
            super().available
            and self.coordinator.data.get("sessions", {}).get("authorized", True)
        )

    @property
    def is_on(self) -> bool:
        sessions = self.coordinator.data.get("sessions", {}).get("items", [])
        if not isinstance(sessions, list):
            return False
        if self.metric == "active":
            return bool(sessions)
        return any(
            isinstance(session, dict) and session.get("is_paused") is True
            for session in sessions
        )


class SiloRealtimeMonitoringBinarySensor(
    CoordinatorEntity[SiloDataUpdateCoordinator],
    BinarySensorEntity,
):
    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(
        self,
        coordinator: SiloDataUpdateCoordinator,
        entry: ConfigEntry,
    ) -> None:
        super().__init__(coordinator)
        self._attr_name = "Realtime Monitoring Enabled"
        self._attr_unique_id = f"{entry.entry_id}_realtime_monitoring_active"
        self._attr_device_info = {
            "identifiers": {(DOMAIN, entry.entry_id)},
            "name": "Silo Media Server",
            "manufacturer": "Silo",
            "configuration_url": coordinator.api.base_url,
        }

    @property
    def available(self) -> bool:
        report = self.coordinator.data.get("realtime_monitoring", {})
        return (
            super().available
            and isinstance(report, dict)
            and report.get("authorized") is True
            and isinstance(report.get("server_enabled"), bool)
        )

    @property
    def is_on(self) -> bool:
        report = self.coordinator.data.get("realtime_monitoring", {})
        return isinstance(report, dict) and report.get("server_enabled") is True


class SiloLibraryBinarySensor(
    CoordinatorEntity[SiloDataUpdateCoordinator],
    BinarySensorEntity,
):
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: SiloDataUpdateCoordinator,
        entry: ConfigEntry,
        library: dict[str, Any],
        metric: str,
    ) -> None:
        super().__init__(coordinator)
        self.library_id = str(library["id"])
        self.metric = metric
        label = (
            "Enabled"
            if metric == "enabled"
            else "Realtime Monitoring Enabled"
        )
        if metric == "realtime_monitoring":
            self._attr_entity_category = EntityCategory.DIAGNOSTIC
        self._attr_name = f"{library.get('name', 'Library')} {label}"
        self._attr_unique_id = f"{entry.entry_id}_library_{self.library_id}_{metric}"
        self._attr_device_info = {
            "identifiers": {(DOMAIN, entry.entry_id)},
            "name": "Silo Media Server",
            "manufacturer": "Silo",
            "configuration_url": coordinator.api.base_url,
        }

    def _library(self) -> dict[str, Any] | None:
        libraries = self.coordinator.data.get("libraries", {}).get("items", [])
        if not isinstance(libraries, list):
            return None
        return next(
            (
                library
                for library in libraries
                if isinstance(library, dict)
                and str(library.get("id")) == self.library_id
            ),
            None,
        )

    @property
    def available(self) -> bool:
        return super().available and self._library() is not None

    @property
    def is_on(self) -> bool:
        library = self._library()
        return bool(library and library.get(self.metric) is True)
