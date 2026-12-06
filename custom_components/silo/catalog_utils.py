from __future__ import annotations

from datetime import datetime, timezone
from typing import Any


_OLDEST = datetime.min.replace(tzinfo=timezone.utc)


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
