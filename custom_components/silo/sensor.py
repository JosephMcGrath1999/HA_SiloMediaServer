from __future__ import annotations

import re
from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import Any

from homeassistant.const import PERCENTAGE
from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .coordinator import SiloDataUpdateCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: SiloDataUpdateCoordinator = hass.data[DOMAIN][entry.entry_id]["coordinator"]
    entities: list[SensorEntity] = [
        SiloCatalogCountSensor(coordinator, entry, "movie"),
        SiloCatalogCountSensor(coordinator, entry, "series"),
        SiloCatalogCountSensor(coordinator, entry, "episode"),
        SiloCatalogCountSensor(coordinator, entry, "season"),
        SiloTotalLibraryCountSensor(coordinator, entry),
        SiloEnabledLibraryCountSensor(coordinator, entry, True),
        SiloEnabledLibraryCountSensor(coordinator, entry, False),
        SiloLibraryCountSensor(coordinator, entry, "movie"),
        SiloLibraryCountSensor(coordinator, entry, "series"),
        SiloHighestResolutionSensor(coordinator, entry),
        SiloLastCompletedScanSensor(coordinator, entry),
        SiloActiveSessionSensor(coordinator, entry),
        SiloRecentAdditionSensor(coordinator, entry, "all"),
        SiloRecentAdditionSensor(coordinator, entry, "movie"),
        SiloRecentAdditionSensor(coordinator, entry, "series"),
        SiloRecentAdditionSensor(coordinator, entry, "episode"),
        SiloLastAddedDateSensor(coordinator, entry),
        SiloPersonalListCountSensor(coordinator, entry, "watchlist"),
        SiloPersonalListCountSensor(coordinator, entry, "favorites"),
        SiloReportMetricSensor(
            coordinator, entry, "admin_stats", ("total_files",),
            "Total Media Files", unit="files", state_class=SensorStateClass.MEASUREMENT,
        ),
        SiloReportMetricSensor(
            coordinator, entry, "admin_stats", ("total_storage_bytes",),
            "Total Media Storage", unit="B", state_class=SensorStateClass.MEASUREMENT,
            device_class=SensorDeviceClass.DATA_SIZE,
        ),
        SiloReportMetricSensor(
            coordinator, entry, "build_info", ("display",), "Installed Silo Version"
        ),
        SiloReportMetricSensor(
            coordinator, entry, "server_status", ("health", "errors_24h"),
            "API Errors in 24 Hours", unit="errors",
            state_class=SensorStateClass.MEASUREMENT,
        ),
        SiloReportMetricSensor(
            coordinator, entry, "insights_activity", ("summary", "movies"),
            "Movie Plays", unit="plays", state_class=SensorStateClass.MEASUREMENT,
        ),
        SiloReportMetricSensor(
            coordinator, entry, "insights_activity", ("summary", "episodes"),
            "Episode Plays", unit="plays", state_class=SensorStateClass.MEASUREMENT,
        ),
        SiloReportMetricSensor(
            coordinator, entry, "insights_activity", ("summary", "completion_rate"),
            "Viewing Completion", unit=PERCENTAGE,
            state_class=SensorStateClass.MEASUREMENT,
            transform=lambda value: round(value * 100, 1)
            if isinstance(value, (int, float))
            else None,
        ),
        SiloProgressCountSensor(coordinator, entry),
        SiloRecentWatchedSensor(coordinator, entry, "title"),
        SiloRecentWatchedSensor(coordinator, entry, "date"),
        SiloProfileViewingStatisticsSensor(coordinator, entry),
        SiloDownloadMetricSensor(coordinator, entry, "active"),
        SiloDownloadMetricSensor(coordinator, entry, "pending"),
        SiloDownloadMetricSensor(coordinator, entry, "completed"),
        SiloDownloadMetricSensor(coordinator, entry, "failed"),
        SiloDownloadMetricSensor(coordinator, entry, "preparing"),
        SiloDownloadMetricSensor(coordinator, entry, "transferring"),
        SiloDownloadMetricSensor(coordinator, entry, "queue_size"),
        SiloDownloadProgressSensor(coordinator, entry),
        SiloTranscodeMetricSensor(coordinator, entry, "active"),
        SiloTranscodeMetricSensor(coordinator, entry, "pending"),
        SiloTranscodeMetricSensor(coordinator, entry, "failed"),
        SiloTranscodeMetricSensor(coordinator, entry, "queue_size"),
        SiloScanMetricSensor(coordinator, entry, "pending"),
        SiloScanMetricSensor(coordinator, entry, "running"),
        SiloScanMetricSensor(coordinator, entry, "failed"),
        SiloScanMetricSensor(coordinator, entry, "metadata_pending"),
        SiloScanMetricSensor(coordinator, entry, "last_duration"),
        SiloScanMetricSensor(coordinator, entry, "last_result"),
        SiloScanMetricSensor(coordinator, entry, "current_status"),
        SiloPlaybackMetricSensor(
            coordinator, entry, "title", "Currently Playing Title",
            lambda session: session.get("media_title"),
        ),
        SiloPlaybackMetricSensor(
            coordinator, entry, "media_type", "Current Media Type",
            lambda session: session.get("media_type"),
        ),
        SiloPlaybackMetricSensor(
            coordinator, entry, "profile", "Current User Profile",
            lambda session: session.get("profile_name") or session.get("username"),
        ),
        SiloPlaybackMetricSensor(
            coordinator, entry, "device", "Current Playback Device",
            lambda session: session.get("device_platform") or session.get("device_id"),
        ),
        SiloPlaybackMetricSensor(
            coordinator, entry, "client", "Current Client Application",
            lambda session: session.get("client_name") or session.get("client_label"),
        ),
        SiloPlaybackMetricSensor(
            coordinator, entry, "position", "Playback Position",
            lambda session: session.get("position_seconds"),
            unit="s",
        ),
        SiloPlaybackMetricSensor(
            coordinator, entry, "progress", "Playback Progress",
            _playback_progress,
            unit=PERCENTAGE,
        ),
        SiloPlaybackMetricSensor(
            coordinator, entry, "duration", "Playback Duration",
            lambda session: session.get("file_duration"),
            unit="s",
        ),
        SiloPlaybackMetricSensor(
            coordinator, entry, "bitrate", "Stream Bitrate",
            lambda session: session.get("stream_bitrate_kbps"),
            unit="kbps",
        ),
        SiloPlaybackMetricSensor(
            coordinator, entry, "video_resolution", "Video Resolution",
            lambda session: session.get("source_video_resolution"),
        ),
        SiloPlaybackMetricSensor(
            coordinator, entry, "video_codec", "Video Codec",
            lambda session: session.get("source_video_codec"),
        ),
        SiloPlaybackMetricSensor(
            coordinator, entry, "audio_codec", "Audio Codec",
            lambda session: session.get("source_audio_codec"),
        ),
        SiloPlaybackMetricSensor(
            coordinator, entry, "subtitle_language", "Subtitle Language",
            _subtitle_language,
        ),
        SiloPlaybackMetricSensor(
            coordinator, entry, "device_ip", "Device IP Address",
            lambda session: session.get("client_ip"),
        ),
        SiloPlaybackCountSensor(coordinator, entry, "transcodes"),
        SiloPlaybackCountSensor(coordinator, entry, "direct_play"),
        SiloApiResponseTimeSensor(coordinator, entry),
        SiloLastUpdateSensor(coordinator, entry),
    ]
    if coordinator.enable_calendar:
        entities.extend(
            SiloCalendarSensor(coordinator, entry, metric)
            for metric in (
                "movie_count",
                "episode_count",
                "release_count",
                "next_movie",
                "next_episode",
                "next_event",
                "next_event_date",
                "events_today",
                "events_this_week",
                "events_this_month",
            )
        )

    libraries = coordinator.data.get("libraries", {}).get("items", [])
    library_ids: set[str] = set()
    if isinstance(libraries, list):
        for library in libraries:
            if isinstance(library, dict) and library.get("id") is not None:
                library_ids.add(str(library["id"]))
                entities.append(
                    SiloLibraryItemCountSensor(coordinator, entry, library)
                )
                entities.append(
                    SiloLibraryLastScanSensor(coordinator, entry, library)
                )
                entities.append(
                    SiloLibraryRealtimeMonitoringStateSensor(
                        coordinator, entry, library
                    )
                )
                entities.extend(
                    (
                        SiloLibraryScanMetricSensor(
                            coordinator, entry, library, "pending"
                        ),
                        SiloLibraryScanMetricSensor(
                            coordinator, entry, library, "running"
                        ),
                        SiloLibraryScanMetricSensor(
                            coordinator, entry, library, "last_status"
                        ),
                    )
                )
    async_add_entities(entities)

    def add_new_libraries() -> None:
        current = coordinator.data.get("libraries", {}).get("items", [])
        if not isinstance(current, list):
            return
        new_entities: list[SensorEntity] = []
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
                    SiloLibraryItemCountSensor(coordinator, entry, library),
                    SiloLibraryLastScanSensor(coordinator, entry, library),
                    SiloLibraryRealtimeMonitoringStateSensor(
                        coordinator, entry, library
                    ),
                    SiloLibraryScanMetricSensor(
                        coordinator, entry, library, "pending"
                    ),
                    SiloLibraryScanMetricSensor(
                        coordinator, entry, library, "running"
                    ),
                    SiloLibraryScanMetricSensor(
                        coordinator, entry, library, "last_status"
                    ),
                )
            )
        if new_entities:
            async_add_entities(new_entities)

    entry.async_on_unload(coordinator.async_add_listener(add_new_libraries))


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


class SiloReportMetricSensor(SiloBaseSensor):
    def __init__(
        self,
        coordinator: SiloDataUpdateCoordinator,
        entry: ConfigEntry,
        report_key: str,
        path: tuple[str, ...],
        name: str,
        *,
        unit: str | None = None,
        state_class: SensorStateClass | None = None,
        device_class: SensorDeviceClass | None = None,
        transform: Callable[[Any], str | int | float | None] | None = None,
    ) -> None:
        super().__init__(coordinator, entry, f"{report_key}_{'_'.join(path)}")
        self.report_key = report_key
        self.path = path
        self.transform = transform
        self._attr_name = name
        self._attr_native_unit_of_measurement = unit
        self._attr_state_class = state_class
        self._attr_device_class = device_class

    @property
    def native_value(self) -> str | int | float | None:
        value: Any = self.coordinator.data.get(self.report_key, {})
        for field in self.path:
            if not isinstance(value, dict):
                return None
            value = value.get(field)
        if self.transform is not None:
            return self.transform(value)
        return value if isinstance(value, (str, int, float)) else None

    @property
    def available(self) -> bool:
        report = self.coordinator.data.get(self.report_key, {})
        return (
            super().available
            and isinstance(report, dict)
            and report.get("authorized") is True
            and self.native_value is not None
        )


class SiloProgressCountSensor(SiloBaseSensor):
    def __init__(
        self,
        coordinator: SiloDataUpdateCoordinator,
        entry: ConfigEntry,
    ) -> None:
        super().__init__(coordinator, entry, "continue_watching_count")
        self._attr_name = "Continue Watching Count"
        self._attr_native_unit_of_measurement = "items"
        self._attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self) -> int | None:
        report = self.coordinator.data.get("in_progress_count", {})
        count = report.get("count") if isinstance(report, dict) else None
        return count if isinstance(count, int) else None

    @property
    def available(self) -> bool:
        report = self.coordinator.data.get("in_progress_count", {})
        return (
            super().available
            and isinstance(report, dict)
            and report.get("authorized") is True
            and self.native_value is not None
        )


class SiloRecentWatchedSensor(SiloBaseSensor):
    def __init__(
        self,
        coordinator: SiloDataUpdateCoordinator,
        entry: ConfigEntry,
        metric: str,
    ) -> None:
        super().__init__(coordinator, entry, f"recently_watched_{metric}")
        self.metric = metric
        self._attr_name = (
            "Recently Watched Title" if metric == "title" else "Last Watched Date"
        )
        if metric == "date":
            self._attr_device_class = SensorDeviceClass.TIMESTAMP

    def _latest(self) -> dict[str, Any] | None:
        history = self.coordinator.data.get("latest_history", {})
        items = history.get("items", []) if isinstance(history, dict) else []
        return items[0] if isinstance(items, list) and items and isinstance(
            items[0], dict
        ) else None

    @property
    def native_value(self) -> str | datetime | None:
        item = self._latest()
        if item is None:
            return None
        if self.metric == "title":
            title = item.get("title")
            return title if isinstance(title, str) else None
        watch = item.get("watch")
        watched_at = watch.get("watched_at") if isinstance(watch, dict) else None
        if not isinstance(watched_at, str):
            return None
        return datetime.fromisoformat(watched_at.replace("Z", "+00:00"))

    @property
    def available(self) -> bool:
        history = self.coordinator.data.get("latest_history", {})
        return (
            super().available
            and isinstance(history, dict)
            and history.get("authorized") is True
            and self.native_value is not None
        )


class SiloProfileViewingStatisticsSensor(SiloBaseSensor):
    def __init__(
        self,
        coordinator: SiloDataUpdateCoordinator,
        entry: ConfigEntry,
    ) -> None:
        super().__init__(coordinator, entry, "profile_viewing_statistics")
        self._attr_name = "Profiles with Viewing Statistics"
        self._attr_native_unit_of_measurement = "profiles"
        self._attr_state_class = SensorStateClass.MEASUREMENT

    def _profiles(self) -> list[dict[str, Any]]:
        report = self.coordinator.data.get("insights_people", {})
        accounts = report.get("accounts", []) if isinstance(report, dict) else []
        profiles: list[dict[str, Any]] = []
        if not isinstance(accounts, list):
            return profiles
        for account in accounts:
            if not isinstance(account, dict):
                continue
            account_profiles = account.get("profiles", [])
            if not isinstance(account_profiles, list):
                continue
            for profile in account_profiles:
                if isinstance(profile, dict):
                    profiles.append(
                        {
                            "username": account.get("username"),
                            "profile_id": profile.get("profile_id"),
                            "profile_name": profile.get("profile_name"),
                            "plays": profile.get("plays"),
                            "sessions": profile.get("sessions"),
                            "watch_seconds": profile.get("watch_seconds"),
                            "completed_plays": profile.get("completed_plays"),
                            "completion_rate": profile.get("completion_rate"),
                            "last_seen_at": profile.get("last_seen_at"),
                        }
                    )
        return profiles

    @property
    def native_value(self) -> int:
        return len(self._profiles())

    @property
    def available(self) -> bool:
        report = self.coordinator.data.get("insights_people", {})
        return (
            super().available
            and isinstance(report, dict)
            and report.get("authorized") is True
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        report = self.coordinator.data.get("insights_people", {})
        return {
            "profiles": self._profiles(),
            "profiles_complete": report.get("profiles_complete", False)
            if isinstance(report, dict)
            else False,
        }


class SiloDownloadMetricSensor(SiloBaseSensor):
    _NAMES = {
        "active": "Active Downloads",
        "pending": "Pending Downloads",
        "completed": "Completed Downloads",
        "failed": "Failed Downloads",
        "preparing": "Downloads Preparing",
        "transferring": "Downloads Currently Transferring",
        "queue_size": "Download Queue Size",
    }

    def __init__(
        self,
        coordinator: SiloDataUpdateCoordinator,
        entry: ConfigEntry,
        metric: str,
    ) -> None:
        super().__init__(coordinator, entry, f"downloads_{metric}")
        self.metric = metric
        self._attr_name = self._NAMES[metric]
        self._attr_native_unit_of_measurement = "downloads"
        self._attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self) -> int | None:
        report = self.coordinator.data.get("download_counts", {})
        if not isinstance(report, dict):
            return None
        preparing = report.get("preparing")
        ready = report.get("ready")
        transferring = report.get("downloading")
        if not all(isinstance(value, int) for value in (preparing, ready, transferring)):
            return None
        values = {
            "active": preparing + ready + transferring,
            "pending": preparing + ready,
            "preparing": preparing,
            "transferring": transferring,
            "queue_size": preparing + ready + transferring,
            "completed": report.get("completed"),
            "failed": report.get("failed"),
        }
        value = values[self.metric]
        return value if isinstance(value, int) else None

    @property
    def available(self) -> bool:
        report = self.coordinator.data.get("download_counts", {})
        return (
            super().available
            and isinstance(report, dict)
            and report.get("authorized") is True
            and self.native_value is not None
        )


class SiloDownloadProgressSensor(SiloBaseSensor):
    def __init__(
        self,
        coordinator: SiloDataUpdateCoordinator,
        entry: ConfigEntry,
    ) -> None:
        super().__init__(coordinator, entry, "download_preparation_progress")
        self._attr_name = "Download Preparation Progress"
        self._attr_native_unit_of_measurement = PERCENTAGE
        self._attr_state_class = SensorStateClass.MEASUREMENT

    def _latest_progress(self) -> dict[str, Any] | None:
        report = self.coordinator.data.get("download_preparations", {})
        items = report.get("items", []) if isinstance(report, dict) else []
        candidates = [
            item
            for item in items
            if isinstance(item, dict)
            and isinstance(item.get("progress"), dict)
            and isinstance(item["progress"].get("duration_seconds"), (int, float))
            and item["progress"]["duration_seconds"] > 0
        ] if isinstance(items, list) else []
        return max(
            candidates,
            key=lambda item: str(item["progress"].get("updated_at", "")),
            default=None,
        )

    @property
    def native_value(self) -> float | None:
        item = self._latest_progress()
        progress = item.get("progress") if item else None
        if not isinstance(progress, dict):
            return None
        encoded = progress.get("encoded_seconds")
        duration = progress.get("duration_seconds")
        if not isinstance(encoded, (int, float)) or not isinstance(
            duration, (int, float)
        ) or duration <= 0:
            return None
        return round(min(encoded / duration * 100, 100), 1)

    @property
    def available(self) -> bool:
        report = self.coordinator.data.get("download_preparations", {})
        return (
            super().available
            and isinstance(report, dict)
            and report.get("authorized") is True
            and self.native_value is not None
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        item = self._latest_progress()
        if item is None:
            return {}
        return {
            "title": item.get("media_title"),
            "job_id": item.get("id"),
            "progress_unavailable": item.get("progress_unavailable"),
        }


class SiloTranscodeMetricSensor(SiloBaseSensor):
    _NAMES = {
        "pending": "Pending Transcodes",
        "active": "Active Download Transcode Preparations",
        "failed": "Failed Download Transcodes in 24 Hours",
        "queue_size": "Transcode Queue Size",
    }

    def __init__(
        self,
        coordinator: SiloDataUpdateCoordinator,
        entry: ConfigEntry,
        metric: str,
    ) -> None:
        super().__init__(coordinator, entry, f"transcodes_{metric}")
        self.metric = metric
        self._attr_name = self._NAMES[metric]
        self._attr_native_unit_of_measurement = "transcodes"
        self._attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self) -> int | None:
        report = self.coordinator.data.get("download_preparations", {})
        items = report.get("items", []) if isinstance(report, dict) else []
        if not isinstance(items, list):
            return None
        queued_states = {"queued", "retrying", "paused"}
        if self.metric in ("pending", "queue_size"):
            states = queued_states | ({"running"} if self.metric == "queue_size" else set())
            return sum(
                1
                for item in items
                if isinstance(item, dict)
                and item.get("format") == "transcode"
                and item.get("state") in states
            )
        if self.metric == "active":
            return sum(
                1
                for item in items
                if isinstance(item, dict)
                and item.get("format") == "transcode"
                and item.get("state") == "running"
            )
        return sum(
            1
            for item in items
            if isinstance(item, dict)
            and item.get("format") == "transcode"
            and item.get("state") == "failed"
        )

    @property
    def available(self) -> bool:
        report = self.coordinator.data.get("download_preparations", {})
        return (
            super().available
            and isinstance(report, dict)
            and report.get("authorized") is True
            and _download_preparations_complete(report)
        )


def _download_preparations_complete(report: dict[str, Any]) -> bool:
    items = report.get("items")
    counts = report.get("counts")
    if not isinstance(items, list) or not isinstance(counts, dict):
        return False
    count_fields = ("running", "queued", "retrying", "paused", "failed_recent")
    values = [counts.get(field) for field in count_fields]
    return (
        all(
            isinstance(value, int) and not isinstance(value, bool) and value >= 0
            for value in values
        )
        and all(isinstance(item, dict) for item in items)
        and sum(values) == len(items)
    )


class SiloScanMetricSensor(SiloBaseSensor):
    _NAMES = {
        "pending": "Pending Scan Jobs",
        "running": "Running Background Jobs",
        "failed": "Failed Background Jobs",
        "metadata_pending": "Pending Metadata Refresh Jobs",
        "last_duration": "Last Scan Duration",
        "last_result": "Last Scan Result",
        "current_status": "Current Scan Status",
    }

    def __init__(
        self,
        coordinator: SiloDataUpdateCoordinator,
        entry: ConfigEntry,
        metric: str,
    ) -> None:
        super().__init__(coordinator, entry, f"scan_{metric}")
        self.metric = metric
        self._attr_name = self._NAMES[metric]
        if metric in {"pending", "running", "failed", "metadata_pending"}:
            self._attr_native_unit_of_measurement = "jobs"
            self._attr_state_class = SensorStateClass.MEASUREMENT
        elif metric == "last_duration":
            self._attr_native_unit_of_measurement = "s"
            self._attr_state_class = SensorStateClass.MEASUREMENT

    def _last_completed_scan(self) -> dict[str, Any] | None:
        report = self.coordinator.data.get("autoscan_scans", {})
        items = report.get("items", []) if isinstance(report, dict) else []
        if not isinstance(items, list):
            return None
        completed = [
            scan
            for scan in items
            if isinstance(scan, dict) and scan.get("status") == "completed"
        ]
        return max(
            completed,
            key=lambda scan: str(scan.get("completed_at", "")),
            default=None,
        )

    @property
    def native_value(self) -> str | int | float | None:
        if self.metric == "pending":
            return _report_int(self.coordinator, "autoscan_status", "accepted_scans")
        if self.metric == "running":
            jobs = self.coordinator.data.get("admin_jobs", {})
            items = jobs.get("items", []) if isinstance(jobs, dict) else []
            if not isinstance(items, list):
                return None
            return sum(
                1
                for job in items
                if isinstance(job, dict) and job.get("state") == "running"
            )
        if self.metric == "failed":
            jobs = self.coordinator.data.get("admin_jobs", {})
            items = jobs.get("items", []) if isinstance(jobs, dict) else []
            if not isinstance(items, list):
                return None
            return sum(
                1
                for job in items
                if isinstance(job, dict) and job.get("state") == "failed"
            )
        if self.metric == "metadata_pending":
            jobs = self.coordinator.data.get("admin_jobs", {})
            items = jobs.get("items", []) if isinstance(jobs, dict) else []
            if not isinstance(items, list):
                return None
            return sum(
                1
                for job in items
                if isinstance(job, dict)
                and job.get("kind") == "library_refresh"
                and job.get("state") == "queued"
            )
        if self.metric == "current_status":
            report = self.coordinator.data.get("autoscan_status", {})
            if not isinstance(report, dict) or report.get("authorized") is not True:
                return None
            if report.get("running_scans", 0) > 0:
                return "running"
            if report.get("accepted_scans", 0) > 0:
                return "pending"
            return "idle" if report.get("enabled") is True else "disabled"
        scan = self._last_completed_scan()
        if scan is None:
            return None
        if self.metric == "last_result":
            return scan.get("status") if isinstance(scan.get("status"), str) else None
        started = scan.get("started_at")
        completed = scan.get("completed_at")
        if not isinstance(started, str) or not isinstance(completed, str):
            return None
        return (
            datetime.fromisoformat(completed.replace("Z", "+00:00"))
            - datetime.fromisoformat(started.replace("Z", "+00:00"))
        ).total_seconds()

    @property
    def available(self) -> bool:
        source_key = {
            "pending": "autoscan_status",
            "running": "admin_jobs",
            "failed": "admin_jobs",
            "metadata_pending": "admin_jobs",
            "last_duration": "autoscan_scans",
            "last_result": "autoscan_scans",
            "current_status": "autoscan_status",
        }[self.metric]
        report = self.coordinator.data.get(source_key, {})
        return (
            super().available
            and isinstance(report, dict)
            and report.get("authorized") is True
            and self.native_value is not None
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        if self.metric != "last_result":
            return {}
        scan = self._last_completed_scan()
        return {
            "scan_id": scan.get("id"),
            "library_id": scan.get("library_id"),
            "result": scan.get("result"),
        } if scan else {}


class SiloLibraryScanMetricSensor(SiloBaseSensor):
    _NAMES = {
        "pending": "Pending Scan Count",
        "running": "Running Scan Count",
        "last_status": "Last Scan Status",
    }

    def __init__(
        self,
        coordinator: SiloDataUpdateCoordinator,
        entry: ConfigEntry,
        library: dict[str, Any],
        metric: str,
    ) -> None:
        library_id = str(library["id"])
        super().__init__(
            coordinator, entry, f"library_{library_id}_scan_{metric}"
        )
        self.library_id = library_id
        self.metric = metric
        self._attr_name = f"{library.get('name', 'Library')} {self._NAMES[metric]}"
        if metric != "last_status":
            self._attr_native_unit_of_measurement = "jobs"
            self._attr_state_class = SensorStateClass.MEASUREMENT

    def _scans(self, key: str) -> list[dict[str, Any]]:
        report = self.coordinator.data.get(key, {})
        items = report.get("items", []) if isinstance(report, dict) else []
        return [
            scan
            for scan in items
            if isinstance(scan, dict)
            and str(scan.get("library_id")) == self.library_id
        ] if isinstance(items, list) else []

    @property
    def native_value(self) -> int | str | None:
        if self.metric == "pending":
            return len(self._scans("accepted_scans"))
        if self.metric == "running":
            return len(self._scans("running_scans"))
        scans = self._scans("autoscan_scans")
        latest = max(
            scans,
            key=lambda scan: str(
                scan.get("completed_at")
                or scan.get("started_at")
                or scan.get("requested_at")
                or ""
            ),
            default=None,
        )
        state = latest.get("status") if latest else None
        return state if isinstance(state, str) else None

    @property
    def available(self) -> bool:
        key = {
            "pending": "accepted_scans",
            "running": "running_scans",
            "last_status": "autoscan_scans",
        }[self.metric]
        report = self.coordinator.data.get(key, {})
        return (
            super().available
            and isinstance(report, dict)
            and report.get("authorized") is True
            and (self.metric != "last_status" or self.native_value is not None)
        )


class SiloCatalogCountSensor(SiloBaseSensor):
    def __init__(
        self,
        coordinator: SiloDataUpdateCoordinator,
        entry: ConfigEntry,
        media_type: str,
    ) -> None:
        super().__init__(coordinator, entry, f"{media_type}_count")
        self.media_type = media_type
        self._attr_name = {
            "movie": "Movies",
            "series": "TV Shows",
            "episode": "Episodes",
            "season": "Seasons",
        }[media_type]
        self._attr_native_unit_of_measurement = "items"
        self._attr_state_class = SensorStateClass.MEASUREMENT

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
        self._attr_state_class = SensorStateClass.MEASUREMENT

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


class SiloTotalLibraryCountSensor(SiloBaseSensor):
    def __init__(
        self,
        coordinator: SiloDataUpdateCoordinator,
        entry: ConfigEntry,
    ) -> None:
        super().__init__(coordinator, entry, "total_libraries")
        self._attr_name = "Total Libraries"
        self._attr_native_unit_of_measurement = "libraries"
        self._attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self) -> int:
        libraries = self.coordinator.data.get("libraries", {}).get("items", [])
        return len(libraries) if isinstance(libraries, list) else 0


class SiloEnabledLibraryCountSensor(SiloBaseSensor):
    def __init__(
        self,
        coordinator: SiloDataUpdateCoordinator,
        entry: ConfigEntry,
        enabled: bool,
    ) -> None:
        key = "enabled_libraries" if enabled else "disabled_libraries"
        super().__init__(coordinator, entry, key)
        self._enabled = enabled
        self._attr_name = "Enabled Libraries" if enabled else "Disabled Libraries"
        self._attr_native_unit_of_measurement = "libraries"
        self._attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self) -> int:
        libraries = self.coordinator.data.get("libraries", {}).get("items", [])
        if not isinstance(libraries, list):
            return 0
        return sum(
            library.get("enabled") is self._enabled
            for library in libraries
            if isinstance(library, dict)
        )


class SiloHighestResolutionSensor(SiloBaseSensor):
    def __init__(
        self,
        coordinator: SiloDataUpdateCoordinator,
        entry: ConfigEntry,
    ) -> None:
        super().__init__(coordinator, entry, "highest_available_resolution")
        self._attr_name = "Highest Available Resolution"

    @property
    def native_value(self) -> str | None:
        filters = self.coordinator.data.get("catalog_filters", {})
        technical = filters.get("technical") if isinstance(filters, dict) else None
        resolutions = (
            technical.get("resolutions") if isinstance(technical, dict) else None
        )
        if not isinstance(resolutions, list):
            return None
        available = [
            (height, resolution)
            for resolution in resolutions
            if isinstance(resolution, str)
            and (height := _resolution_height(resolution)) is not None
        ]
        return max(available)[1] if available else None


class SiloLastCompletedScanSensor(SiloBaseSensor):
    def __init__(
        self,
        coordinator: SiloDataUpdateCoordinator,
        entry: ConfigEntry,
    ) -> None:
        super().__init__(coordinator, entry, "last_completed_scan")
        self._attr_name = "Last Completed Scan"
        self._attr_device_class = SensorDeviceClass.TIMESTAMP

    @property
    def native_value(self) -> datetime | None:
        timestamps = [
            library["last_scanned_at"]
            for library in _libraries(self.coordinator)
            if isinstance(library.get("last_scanned_at"), str)
        ]
        if not timestamps:
            return None
        return datetime.fromisoformat(max(timestamps).replace("Z", "+00:00"))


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

    @property
    def available(self) -> bool:
        return (
            super().available
            and self.coordinator.data.get("sessions", {}).get("authorized", True)
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        sessions = self.coordinator.data.get("sessions", {}).get("items", [])
        return {"sessions": sessions} if isinstance(sessions, list) else {}


class SiloRecentAdditionSensor(SiloBaseSensor):
    def __init__(
        self,
        coordinator: SiloDataUpdateCoordinator,
        entry: ConfigEntry,
        media_type: str,
    ) -> None:
        super().__init__(coordinator, entry, f"last_added_{media_type}")
        self.media_type = media_type
        self._attr_name = {
            "all": "Last Added Media Title",
            "movie": "Last Added Movie",
            "series": "Last Added TV Series",
            "episode": "Last Added Episode",
        }[media_type]

    def _latest(self) -> dict[str, Any] | None:
        if self.media_type == "all":
            additions = self.coordinator.data.get("recent_additions", [])
            return additions[0] if isinstance(additions, list) and additions else None
        latest = self.coordinator.data.get("latest_by_type", {}).get(self.media_type)
        return latest if isinstance(latest, dict) else None

    @property
    def native_value(self) -> str | None:
        latest = self._latest()
        title = latest.get("title") if latest else None
        return title if isinstance(title, str) else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        latest = self._latest()
        if self.media_type != "all" or latest is None:
            return {"added_at": latest.get("added_at")} if latest else {}
        additions = self.coordinator.data.get("recent_additions", [])
        return {
            "added_at": latest.get("added_at"),
            "latest_five_additions": [
                {
                    key: item[key]
                    for key in ("content_id", "title", "type", "added_at")
                    if key in item
                }
                for item in additions[:5]
                if isinstance(item, dict)
            ],
        }


class SiloLastAddedDateSensor(SiloBaseSensor):
    def __init__(
        self,
        coordinator: SiloDataUpdateCoordinator,
        entry: ConfigEntry,
    ) -> None:
        super().__init__(coordinator, entry, "last_added_date")
        self._attr_name = "Last Added Date"
        self._attr_device_class = SensorDeviceClass.TIMESTAMP

    @property
    def native_value(self) -> datetime | None:
        additions = self.coordinator.data.get("recent_additions", [])
        if not isinstance(additions, list) or not additions or not isinstance(
            additions[0], dict
        ):
            return None
        added_at = additions[0].get("added_at")
        if not isinstance(added_at, str):
            return None
        return datetime.fromisoformat(added_at.replace("Z", "+00:00"))


class SiloPersonalListCountSensor(SiloBaseSensor):
    def __init__(
        self,
        coordinator: SiloDataUpdateCoordinator,
        entry: ConfigEntry,
        source: str,
    ) -> None:
        super().__init__(coordinator, entry, f"{source}_count")
        self.source = source
        self._attr_name = "Watchlist Count" if source == "watchlist" else "Favourites Count"
        self._attr_native_unit_of_measurement = "items"
        self._attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self) -> int | None:
        return self.coordinator.data.get("personal_list_counts", {}).get(self.source)


class SiloPlaybackMetricSensor(SiloBaseSensor):
    def __init__(
        self,
        coordinator: SiloDataUpdateCoordinator,
        entry: ConfigEntry,
        key: str,
        name: str,
        value: Callable[[dict[str, Any]], str | int | float | None],
        *,
        unit: str | None = None,
    ) -> None:
        super().__init__(coordinator, entry, f"playback_{key}")
        self._attr_name = name
        self._attr_native_unit_of_measurement = unit
        if unit is not None:
            self._attr_state_class = SensorStateClass.MEASUREMENT
        self._value = value

    @property
    def native_value(self) -> str | int | float | None:
        session = _current_session(self.coordinator)
        return self._value(session) if session else None

    @property
    def available(self) -> bool:
        return (
            super().available
            and self.coordinator.data.get("sessions", {}).get("authorized", True)
        )


class SiloPlaybackCountSensor(SiloBaseSensor):
    def __init__(
        self,
        coordinator: SiloDataUpdateCoordinator,
        entry: ConfigEntry,
        count_type: str,
    ) -> None:
        super().__init__(coordinator, entry, f"active_{count_type}")
        self.count_type = count_type
        self._attr_name = (
            "Active Transcodes"
            if count_type == "transcodes"
            else "Active Direct Play Sessions"
        )
        self._attr_native_unit_of_measurement = "sessions"
        self._attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self) -> int:
        sessions = _sessions(self.coordinator)
        field = "transcode" if self.count_type == "transcodes" else "direct"
        return sum(
            1
            for session in sessions
            if session.get("effective_play_method") == field
        )

    @property
    def available(self) -> bool:
        return (
            super().available
            and self.coordinator.data.get("sessions", {}).get("authorized", True)
        )


class SiloApiResponseTimeSensor(SiloBaseSensor):
    def __init__(
        self,
        coordinator: SiloDataUpdateCoordinator,
        entry: ConfigEntry,
    ) -> None:
        super().__init__(coordinator, entry, "api_response_time")
        self._attr_name = "API Response Time"
        self._attr_native_unit_of_measurement = "ms"
        self._attr_state_class = SensorStateClass.MEASUREMENT
        self._attr_icon = "mdi:timer-outline"

    @property
    def native_value(self) -> float | None:
        return self.coordinator.data.get("api_response_ms")


class SiloLastUpdateSensor(SiloBaseSensor):
    def __init__(
        self,
        coordinator: SiloDataUpdateCoordinator,
        entry: ConfigEntry,
    ) -> None:
        super().__init__(coordinator, entry, "last_successful_api_update")
        self._attr_name = "Last Successful API Update"
        self._attr_device_class = SensorDeviceClass.TIMESTAMP

    @property
    def native_value(self) -> datetime | None:
        value = self.coordinator.data.get("last_successful_update")
        if not isinstance(value, str):
            return None
        return datetime.fromisoformat(value.replace("Z", "+00:00"))


class SiloLibraryItemCountSensor(SiloBaseSensor):
    def __init__(
        self,
        coordinator: SiloDataUpdateCoordinator,
        entry: ConfigEntry,
        library: dict[str, Any],
    ) -> None:
        library_id = str(library["id"])
        super().__init__(coordinator, entry, f"library_{library_id}_item_count")
        self.library_id = library_id
        self._attr_name = f"{library.get('name', 'Library')} Item Count"
        self._attr_native_unit_of_measurement = "items"
        self._attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self) -> int | None:
        return self.coordinator.data.get("library_counts", {}).get(self.library_id)


class SiloLibraryLastScanSensor(SiloBaseSensor):
    def __init__(
        self,
        coordinator: SiloDataUpdateCoordinator,
        entry: ConfigEntry,
        library: dict[str, Any],
    ) -> None:
        library_id = str(library["id"])
        super().__init__(coordinator, entry, f"library_{library_id}_last_scan")
        self.library_id = library_id
        self._attr_name = f"{library.get('name', 'Library')} Last Completed Scan"
        self._attr_device_class = SensorDeviceClass.TIMESTAMP

    @property
    def native_value(self) -> datetime | None:
        library = next(
            (
                item
                for item in _libraries(self.coordinator)
                if str(item.get("id")) == self.library_id
            ),
            None,
        )
        if library is None:
            return None
        value = library.get("last_scanned_at")
        if not isinstance(value, str):
            return None
        return datetime.fromisoformat(value.replace("Z", "+00:00"))


class SiloLibraryRealtimeMonitoringStateSensor(SiloBaseSensor):
    def __init__(
        self,
        coordinator: SiloDataUpdateCoordinator,
        entry: ConfigEntry,
        library: dict[str, Any],
    ) -> None:
        library_id = str(library["id"])
        super().__init__(coordinator, entry, f"library_{library_id}_monitoring_state")
        self.library_id = library_id
        self._attr_name = f"{library.get('name', 'Library')} Realtime Monitoring Status"

    @property
    def native_value(self) -> str | None:
        report = self.coordinator.data.get("realtime_monitoring", {})
        libraries = report.get("libraries", []) if isinstance(report, dict) else []
        if not isinstance(libraries, list):
            return None
        library = next(
            (
                item
                for item in libraries
                if isinstance(item, dict)
                and str(item.get("library_id")) == self.library_id
            ),
            None,
        )
        state = library.get("state") if library else None
        return state if isinstance(state, str) else None

    @property
    def available(self) -> bool:
        report = self.coordinator.data.get("realtime_monitoring", {})
        return (
            super().available
            and isinstance(report, dict)
            and report.get("authorized") is True
            and self.native_value is not None
        )


class SiloCalendarSensor(SiloBaseSensor):
    _NAMES = {
        "movie_count": "Upcoming Movie Count",
        "episode_count": "Upcoming Episode Count",
        "release_count": "Total Upcoming Releases",
        "next_movie": "Next Movie Release",
        "next_episode": "Next Episode Release",
        "next_event": "Next Calendar Event",
        "next_event_date": "Next Release Date",
        "events_today": "Calendar Events Today",
        "events_this_week": "Calendar Events This Week",
        "events_this_month": "Calendar Events This Month",
    }

    def __init__(
        self,
        coordinator: SiloDataUpdateCoordinator,
        entry: ConfigEntry,
        metric: str,
    ) -> None:
        super().__init__(coordinator, entry, f"calendar_{metric}")
        self.metric = metric
        self._attr_name = self._NAMES[metric]
        if metric in {
            "movie_count",
            "episode_count",
            "release_count",
            "events_today",
            "events_this_week",
            "events_this_month",
        }:
            self._attr_native_unit_of_measurement = "events"
            self._attr_state_class = SensorStateClass.MEASUREMENT
        if metric == "next_event_date":
            self._attr_device_class = SensorDeviceClass.DATE

    @property
    def native_value(self) -> str | int | date | None:
        events = _calendar_events(self.coordinator)
        today = dt_util.now().date()
        upcoming = [
            event for event in events if _calendar_event_date(event) >= today
        ]
        if self.metric in ("movie_count", "episode_count", "release_count"):
            event_type = {
                "movie_count": "movie",
                "episode_count": "episode",
            }.get(self.metric)
            return sum(
                1
                for event in upcoming
                if event_type is None or event.get("type") == event_type
            )
        if self.metric == "events_today":
            return sum(_calendar_event_date(event) == today for event in events)
        if self.metric == "events_this_week":
            week_end = today + timedelta(days=6)
            return sum(
                today <= _calendar_event_date(event) <= week_end for event in events
            )
        if self.metric == "events_this_month":
            return sum(
                _calendar_event_date(event).year == today.year
                and _calendar_event_date(event).month == today.month
                for event in events
            )
        event_type = {
            "next_movie": "movie",
            "next_episode": "episode",
        }.get(self.metric)
        target = next(
            (
                event
                for event in upcoming
                if event_type is None or event.get("type") == event_type
            ),
            None,
        )
        if target is None:
            return None
        if self.metric == "next_event_date":
            return _calendar_event_date(target)
        if self.metric == "next_episode" and target.get("episode_title"):
            return f"{target['title']}: {target['episode_title']}"
        return target.get("title")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        events = _calendar_events(self.coordinator)
        today = dt_util.now().date()
        upcoming = [
            event for event in events if _calendar_event_date(event) >= today
        ]
        if self.metric == "next_event":
            return {
                "next_five_releases": [
                    {
                        key: event[key]
                        for key in (
                            "date",
                            "content_id",
                            "type",
                            "title",
                            "episode_title",
                            "air_date",
                        )
                        if key in event
                    }
                    for event in upcoming[:5]
                ]
            }
        return {}


def _calendar_events(
    coordinator: SiloDataUpdateCoordinator,
) -> list[dict[str, Any]]:
    calendar = coordinator.data.get("calendar")
    if not isinstance(calendar, dict):
        return []
    days = calendar.get("events")
    if not isinstance(days, list):
        return []
    events: list[dict[str, Any]] = []
    for day in days:
        if not isinstance(day, dict):
            continue
        day_date = day.get("date")
        items = day.get("items")
        if not isinstance(day_date, str) or not isinstance(items, list):
            continue
        events.extend(
            {"date": day_date, **event}
            for event in items
            if isinstance(event, dict)
        )
    return events


def _calendar_event_date(event: dict[str, Any]) -> date:
    event_date = event.get("date")
    if not isinstance(event_date, str):
        raise ValueError("Silo calendar event has no date")
    return date.fromisoformat(event_date)


def _sessions(coordinator: SiloDataUpdateCoordinator) -> list[dict[str, Any]]:
    sessions = coordinator.data.get("sessions", {}).get("items", [])
    if not isinstance(sessions, list):
        return []
    return [session for session in sessions if isinstance(session, dict)]


def _libraries(coordinator: SiloDataUpdateCoordinator) -> list[dict[str, Any]]:
    libraries = coordinator.data.get("libraries", {}).get("items", [])
    if not isinstance(libraries, list):
        return []
    return [library for library in libraries if isinstance(library, dict)]


def _resolution_height(resolution: str) -> int | None:
    normalized = resolution.strip().upper()
    common_resolutions = {
        "8K": 4320,
        "4K": 2160,
        "UHD": 2160,
        "FHD": 1080,
        "HD": 720,
        "SD": 480,
    }
    if normalized in common_resolutions:
        return common_resolutions[normalized]
    match = re.search(r"\d+", normalized)
    if match is None:
        return None
    return int(match.group())


def _current_session(
    coordinator: SiloDataUpdateCoordinator,
) -> dict[str, Any] | None:
    sessions = _sessions(coordinator)
    if not sessions:
        return None
    return max(
        sessions,
        key=lambda session: str(
            session.get("updated_at") or session.get("started_at") or ""
        ),
    )


def _report_int(
    coordinator: SiloDataUpdateCoordinator,
    report_key: str,
    field: str,
) -> int | None:
    report = coordinator.data.get(report_key, {})
    value = report.get(field) if isinstance(report, dict) else None
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _playback_progress(session: dict[str, Any]) -> float | None:
    duration = session.get("file_duration")
    position = session.get("position_seconds")
    if not isinstance(duration, (int, float)) or duration <= 0:
        return None
    if not isinstance(position, (int, float)):
        return None
    return round(min(position / duration * 100, 100), 1)


def _subtitle_language(session: dict[str, Any]) -> str | None:
    subtitle = session.get("subtitle")
    if not isinstance(subtitle, dict):
        return None
    language = subtitle.get("language")
    return language if isinstance(language, str) else None
