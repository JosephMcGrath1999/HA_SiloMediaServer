from __future__ import annotations

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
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
    async_add_entities(
        [
            SiloCatalogCountSensor(coordinator, entry, "movie"),
            SiloCatalogCountSensor(coordinator, entry, "series"),
            SiloLibraryCountSensor(coordinator, entry, "movie"),
            SiloLibraryCountSensor(coordinator, entry, "series"),
            SiloActiveSessionSensor(coordinator, entry),
        ]
    )


class SiloBaseSensor(CoordinatorEntity[SiloDataUpdateCoordinator], SensorEntity):
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: SiloDataUpdateCoordinator,
        entry: ConfigEntry,
        key: str,
    ) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = {
            "identifiers": {(DOMAIN, entry.entry_id)},
            "name": "Silo Media Server",
            "manufacturer": "Silo",
            "configuration_url": coordinator.api.base_url,
        }


class SiloCatalogCountSensor(SiloBaseSensor):
    def __init__(
        self,
        coordinator: SiloDataUpdateCoordinator,
        entry: ConfigEntry,
        media_type: str,
    ) -> None:
        super().__init__(coordinator, entry, f"{media_type}_count")
        self.media_type = media_type
        self._attr_name = "Movies" if media_type == "movie" else "TV Shows"
        self._attr_native_unit_of_measurement = "items"

    @property
    def native_value(self) -> int:
        return self.coordinator.data.get("catalog_counts", {}).get(self.media_type, 0)


class SiloLibraryCountSensor(SiloBaseSensor):
    def __init__(
        self,
        coordinator: SiloDataUpdateCoordinator,
        entry: ConfigEntry,
        media_type: str,
    ) -> None:
        super().__init__(coordinator, entry, f"{media_type}_library_count")
        self.media_type = media_type
        self._attr_name = "Movie Libraries" if media_type == "movie" else "TV Libraries"
        self._attr_native_unit_of_measurement = "libraries"

    @property
    def native_value(self) -> int:
        libraries = self.coordinator.data.get("libraries", {}).get("items", [])
        if not isinstance(libraries, list):
            return 0

        library_type = "movies" if self.media_type == "movie" else "series"
        return sum(
            1
            for library in libraries
            if isinstance(library, dict) and library.get("type") == library_type
        )


class SiloActiveSessionSensor(SiloBaseSensor):
    def __init__(
        self,
        coordinator: SiloDataUpdateCoordinator,
        entry: ConfigEntry,
    ) -> None:
        super().__init__(coordinator, entry, "active_sessions")
        self._attr_name = "Active Playback Sessions"

    @property
    def native_value(self) -> int:
        sessions = self.coordinator.data.get("sessions", {}).get("items", [])
        return len(sessions) if isinstance(sessions, list) else 0
