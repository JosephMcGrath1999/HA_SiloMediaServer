from __future__ import annotations

from typing import Any


def artwork_url(item: dict[str, Any], base_url: str) -> str | None:
    for key in ("poster_url", "still_url", "series_poster_url", "backdrop_url"):
        url = item.get(key)
        if not isinstance(url, str):
            continue
        if url.startswith(("https://", "http://")):
            return url
        if url.startswith("/") and not url.startswith("//"):
            return f"{base_url.rstrip('/')}{url}"
    return None
