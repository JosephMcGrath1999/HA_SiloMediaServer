from __future__ import annotations

from datetime import datetime, timezone
from typing import Any


_OLDEST = datetime.min.replace(tzinfo=timezone.utc)


def catalog_item_id(item: dict[str, Any]) -> str | None:
    content_id = item.get("content_id")
    if isinstance(content_id, str) and content_id:
        return content_id
    item_id = item.get("id")
    if item_id is not None and not isinstance(item_id, bool):
        return str(item_id)
    return None


def catalog_media_availability(
    item: dict[str, Any],
) -> tuple[bool | None, tuple[str, ...]]:
    explicit_keys = (
        "media_available",
        "file_available",
        "playable",
        "has_media",
        "has_file",
        "available",
    )
    for key in explicit_keys:
        value = item.get(key)
        if type(value) is bool:
            return value, ()

    for key in ("files", "media_files", "file_versions"):
        value = item.get(key)
        if isinstance(value, list):
            identifiers: list[str] = []
            for file_item in value:
                if not isinstance(file_item, dict):
                    continue
                for identifier_key in (
                    "id",
                    "file_id",
                    "path",
                    "filename",
                    "content_id",
                ):
                    identifier = file_item.get(identifier_key)
                    if identifier is not None and not isinstance(identifier, bool):
                        identifiers.append(f"{identifier_key}:{identifier}")
                        break
            return bool(value), tuple(sorted(set(identifiers)))

    file_value = item.get("file")
    if isinstance(file_value, dict):
        identifiers = []
        for identifier_key in ("id", "file_id", "path", "filename", "content_id"):
            identifier = file_value.get(identifier_key)
            if identifier is not None and not isinstance(identifier, bool):
                identifiers.append(f"{identifier_key}:{identifier}")
                break
        available = bool(identifiers)
        return available, tuple(sorted(set(identifiers)))

    return None, ()


def merge_recent_catalog_pages(
    pages: list[dict[str, Any]],
    *,
    limit: int,
) -> list[dict[str, Any]]:
    items = [
        item
        for page in pages
        for item in page.get("items", [])
        if isinstance(item, dict)
    ]

    def added_at(item: dict[str, Any]) -> datetime:
        value = item.get("added_at")
        if not isinstance(value, str):
            return _OLDEST
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return _OLDEST
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)

    return sorted(items, key=added_at, reverse=True)[:limit]
