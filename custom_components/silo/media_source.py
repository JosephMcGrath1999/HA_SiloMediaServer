"""Native Home Assistant media browser for Silo."""

from __future__ import annotations

import asyncio
from collections import OrderedDict
from inspect import signature
import time
from typing import Any
from urllib.parse import quote, unquote

from homeassistant.components.media_player import BrowseError, BrowseMedia, MediaClass
from homeassistant.components.media_source import (
    BrowseMediaSource,
    MediaSource,
    MediaSourceItem,
    Unresolvable,
)
from homeassistant.core import HomeAssistant

try:
    from homeassistant.components.media_player import SearchMedia, SearchMediaQuery
except ImportError:
    SearchMedia = None
    SearchMediaQuery = Any

from .api import SiloApiError, SiloAuthError
from .const import DOMAIN

_PAGE_SIZE = 50
_CACHE_TTL = 60
_CACHE_MAX_SIZE = 128
try:
    _BROWSE_HAS_SEARCH = "can_search" in signature(BrowseMedia).parameters
except (TypeError, ValueError):
    _BROWSE_HAS_SEARCH = False


def _encoded_path(*parts: str) -> str:
    return "/".join(quote(part, safe="") for part in parts)


def _decoded_path(identifier: str) -> list[str]:
    return [unquote(part) for part in identifier.split("/") if part]


def _items(response: dict[str, Any]) -> list[dict[str, Any]]:
    items = response.get("items")
    if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
        raise SiloApiError("Silo response does not contain a valid items list")
    return items


def _next_cursor(response: dict[str, Any]) -> str | None:
    page = response.get("page")
    cursor = page.get("next_cursor") if isinstance(page, dict) else None
    if cursor is None:
        cursor = response.get("next_cursor")
    return cursor if isinstance(cursor, str) and cursor else None


def _year_title(item: dict[str, Any]) -> str:
    title = str(item.get("title") or "Untitled")
    year = item.get("year")
    return (
        f"{title} ({year})"
        if isinstance(year, int) and not isinstance(year, bool) and year > 0
        else title
    )


def _artwork(item: dict[str, Any], base_url: str) -> str | None:
    for key in ("poster_url", "still_url", "series_poster_url", "backdrop_url"):
        url = item.get(key)
        if not isinstance(url, str):
            continue
        if url.startswith(("https://", "http://")):
            return url
        if url.startswith("/") and not url.startswith("//"):
            return f"{base_url.rstrip('/')}{url}"
    return None


def _browse(
    *,
    identifier: str,
    title: str,
    media_class: MediaClass | str,
    media_content_type: str,
    can_expand: bool = False,
    can_play: bool = False,
    thumbnail: str | None = None,
    children: list[BrowseMediaSource] | None = None,
    can_search: bool = False,
) -> BrowseMediaSource:
    kwargs: dict[str, Any] = {
        "domain": DOMAIN,
        "identifier": identifier,
        "media_class": media_class,
        "media_content_type": media_content_type,
        "title": title,
        "can_play": can_play,
        "can_expand": can_expand,
        "thumbnail": thumbnail,
        "children": children,
    }
    if _BROWSE_HAS_SEARCH:
        kwargs["can_search"] = can_search
    return BrowseMediaSource(**kwargs)


class SiloMediaSource(MediaSource):
    """Browse the catalog of configured Silo servers."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.domain = DOMAIN
        self.name = "Silo Media Server"
        self._cache: OrderedDict[
            tuple[str, str, tuple[tuple[str, str], ...]],
            tuple[float, dict[str, Any]],
        ] = OrderedDict()
        self._api_clients: dict[str, Any] = {}

    def _entries(self) -> list[tuple[str, dict[str, Any]]]:
        data = self.hass.data.get(DOMAIN, {})
        return [
            (entry_id, value)
            for entry_id, value in data.items()
            if isinstance(value, dict) and value.get("api") is not None
        ]

    async def _get(
        self,
        entry_id: str,
        entry_data: dict[str, Any],
        path: str,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        api = entry_data["api"]
        if self._api_clients.get(entry_id) is not api:
            for cached_key in [key for key in self._cache if key[0] == entry_id]:
                del self._cache[cached_key]
            self._api_clients[entry_id] = api
        key = (
            entry_id,
            path,
            tuple(sorted((str(k), str(v)) for k, v in (params or {}).items())),
        )
        now = time.monotonic()
        cached = self._cache.get(key)
        if cached is not None and now - cached[0] < _CACHE_TTL:
            self._cache.move_to_end(key)
            return cached[1]

        response = await api.request("GET", path, params=params)
        if not isinstance(response, dict):
            raise SiloApiError(f"Silo API response for {path} is not an object")

        self._cache[key] = (time.monotonic(), response)
        self._cache.move_to_end(key)
        while len(self._cache) > _CACHE_MAX_SIZE:
            self._cache.popitem(last=False)
        return response

    def _source_id(self, entry_id: str, *parts: str) -> str:
        return _encoded_path("server", entry_id, *parts)

    def _entry_for(self, identifier: str) -> tuple[str, dict[str, Any], list[str]]:
        parts = _decoded_path(identifier)
        entries = self._entries()
        if parts and parts[0] == "server":
            if len(parts) < 2:
                raise ValueError("Invalid Silo media identifier")
            for entry_id, entry_data in entries:
                if entry_id == parts[1]:
                    return entry_id, entry_data, parts[2:]
            raise ValueError("This Silo server is no longer configured")
        if not entries:
            raise ValueError("No Silo server is currently configured")
        if len(entries) != 1:
            raise ValueError("Select a configured Silo server first")
        return entries[0][0], entries[0][1], parts

    async def async_browse_media(
        self, item: MediaSourceItem
    ) -> BrowseMediaSource:
        try:
            return await self._async_browse(item)
        except SiloAuthError as err:
            raise BrowseError(
                "Silo credentials expired or were rejected; "
                "reauthenticate the integration."
            ) from err
        except SiloApiError as err:
            raise BrowseError(f"Unable to browse Silo media: {err}") from err
        except ValueError as err:
            raise BrowseError(str(err)) from err

    async def _async_browse(self, item: MediaSourceItem) -> BrowseMediaSource:
        if not item.identifier:
            entries = self._entries()
            if not entries:
                raise ValueError("No Silo server is currently configured")
            if len(entries) == 1:
                entry_id, _ = entries[0]
                return await self._browse_root(entry_id)
            children = [
                _browse(
                    identifier=self._source_id(entry_id, "root"),
                    title=str(entry_data.get("title") or "Silo Media Server"),
                    media_class=MediaClass.APP,
                    media_content_type="app",
                    can_expand=True,
                )
                for entry_id, entry_data in entries
            ]
            return _browse(
                identifier="",
                title="Silo Media Server",
                media_class=MediaClass.DIRECTORY,
                media_content_type="directory",
                can_expand=True,
                children=children,
            )

        entry_id, entry_data, parts = self._entry_for(item.identifier)
        if parts == ["root"]:
            return await self._browse_root(entry_id)
        if not parts:
            return await self._browse_root(entry_id)

        category = parts[0]
        if category == "movies":
            if len(parts) > 1 and parts[1] == "genres":
                return await self._browse_genres(entry_id, entry_data, parts[2:])
            if len(parts) > 1 and parts[1] == "item":
                return await self._browse_item_detail(
                    entry_id, entry_data, parts[2:]
                )
            return await self._browse_catalog(
                entry_id,
                entry_data,
                "movie",
                parts[1:],
                parent="movies",
                title="Movies",
                sort="title",
            )
        if category == "tv":
            if len(parts) == 1 or parts[1] == "page":
                return await self._browse_catalog(
                    entry_id,
                    entry_data,
                    "series",
                    parts[1:],
                    parent="tv",
                    title="TV Shows",
                    sort="title",
                )
            if parts[1] == "series" and len(parts) >= 3:
                return await self._browse_series(
                    entry_id, entry_data, parts[2:]
                )
            if parts[1] == "season" and len(parts) >= 4:
                return await self._browse_episodes(
                    entry_id, entry_data, parts[2], parts[3]
                )
        if category == "collections":
            if len(parts) == 1:
                return await self._browse_collections(entry_id, entry_data)
            if parts[1] == "collection" and len(parts) >= 5:
                if parts[2] not in ("library", "user") or len(parts) < 6:
                    raise ValueError("Invalid Silo collection identifier")
                library_id = None if parts[5] == "-" else parts[5]
                return await self._browse_catalog(
                    entry_id,
                    entry_data,
                    None,
                    parts[6:],
                    parent=(
                        f"collections/collection/{parts[2]}/{parts[3]}/"
                        f"{parts[4]}/{parts[5]}"
                    ),
                    title=parts[4],
                    sort="title",
                    source=(
                        "library_collection"
                        if parts[2] == "library"
                        else "user_collection"
                    ),
                    collection_id=parts[3],
                    library_id=library_id,
                )
        if category == "recent":
            if len(parts) == 1:
                children = [
                    _browse(
                        identifier=self._source_id(entry_id, "recent", "movies"),
                        title="Movies",
                        media_class=MediaClass.MOVIE,
                        media_content_type="movie",
                        can_expand=True,
                    ),
                    _browse(
                        identifier=self._source_id(entry_id, "recent", "episodes"),
                        title="Episodes",
                        media_class=MediaClass.EPISODE,
                        media_content_type="episode",
                        can_expand=True,
                    ),
                ]
                return _browse(
                    identifier=self._source_id(entry_id, "recent"),
                    title="Recently Added",
                    media_class=MediaClass.DIRECTORY,
                    media_content_type="directory",
                    can_expand=True,
                    children=children,
                )
            if len(parts) >= 2 and parts[1] in ("movies", "episodes"):
                return await self._browse_catalog(
                    entry_id,
                    entry_data,
                    "movie" if parts[1] == "movies" else "episode",
                    parts[2:],
                    parent=f"recent/{parts[1]}",
                    title="Recently Added Movies"
                    if parts[1] == "movies"
                    else "Recently Added Episodes",
                    sort="-added_at",
                )
        raise ValueError("Unknown Silo media folder")

    async def _browse_root(self, entry_id: str) -> BrowseMediaSource:
        children = [
            _browse(
                identifier=self._source_id(entry_id, "movies"),
                title="Movies",
                media_class=MediaClass.DIRECTORY,
                media_content_type="directory",
                can_expand=True,
                can_search=True,
            ),
            _browse(
                identifier=self._source_id(entry_id, "tv"),
                title="TV Shows",
                media_class=MediaClass.DIRECTORY,
                media_content_type="directory",
                can_expand=True,
                can_search=True,
            ),
            _browse(
                identifier=self._source_id(entry_id, "collections"),
                title="Collections",
                media_class=MediaClass.DIRECTORY,
                media_content_type="directory",
                can_expand=True,
            ),
            _browse(
                identifier=self._source_id(entry_id, "recent"),
                title="Recently Added",
                media_class=MediaClass.DIRECTORY,
                media_content_type="directory",
                can_expand=True,
            ),
        ]
        return _browse(
            identifier=self._source_id(entry_id, "root"),
            title="Silo Media Server",
            media_class=MediaClass.DIRECTORY,
            media_content_type="directory",
            can_expand=True,
            children=children,
        )

    async def _browse_catalog(
        self,
        entry_id: str,
        entry_data: dict[str, Any],
        media_type: str | None,
        path: list[str],
        *,
        parent: str,
        title: str,
        sort: str,
        genre: str | None = None,
        collection_id: str | None = None,
        source: str | None = None,
        library_id: str | None = None,
    ) -> BrowseMediaSource:
        cursor = path[-1] if len(path) >= 2 and path[-2] == "page" else ""
        params: dict[str, Any] = {"limit": _PAGE_SIZE, "sort": sort}
        if media_type:
            params["type"] = media_type
        if cursor:
            params["cursor"] = cursor
        if genre:
            params["genre"] = genre
        if collection_id:
            params.update({"source": source, "collection_id": collection_id})
        if library_id:
            params["library_id"] = library_id

        response = await self._get(entry_id, entry_data, "/api/v2/catalog", params)
        items = _items(response)
        children: list[BrowseMediaSource] = []
        if media_type == "movie" and parent == "movies":
            children.append(
                _browse(
                    identifier=self._source_id(entry_id, "movies", "genres"),
                    title="Browse by Genre",
                    media_class=MediaClass.GENRE,
                    media_content_type="genre",
                    can_expand=True,
                )
            )

        for media in items:
            content_id = media.get("content_id")
            if not isinstance(content_id, str) or not content_id:
                continue
            item_type = media.get("type")
            if item_type == "series" or media_type == "series":
                item_id = self._source_id(entry_id, "tv", "series", content_id)
                children.append(
                    _browse(
                        identifier=item_id,
                        title=_year_title(media),
                        media_class=MediaClass.TV_SHOW,
                        media_content_type="tvshow",
                        can_expand=True,
                        thumbnail=_artwork(media, entry_data["api"].base_url),
                    )
                )
            elif item_type == "episode" or media_type == "episode":
                children.append(
                    self._episode_item(
                        entry_id,
                        media,
                        content_id,
                        media.get("season_number"),
                        media.get("episode_number"),
                        entry_data["api"].base_url,
                    )
                )
            elif item_type in (None, "movie") or media_type == "movie":
                children.append(
                    _browse(
                        identifier=self._source_id(
                            entry_id, "movies", "item", content_id
                        ),
                        title=_year_title(media),
                        media_class=MediaClass.MOVIE,
                        media_content_type="movie",
                        can_expand=True,
                        thumbnail=_artwork(media, entry_data["api"].base_url),
                    )
                )

        next_cursor = _next_cursor(response)
        if next_cursor:
            prefix = path[:-2] if len(path) >= 2 and path[-2] == "page" else path
            next_path = [*prefix, "page", next_cursor]
            children.append(
                _browse(
                    identifier=self._source_id(
                        entry_id, *parent.split("/"), *next_path
                    ),
                    title="Next page",
                    media_class=MediaClass.DIRECTORY,
                    media_content_type="directory",
                    can_expand=True,
                )
            )

        return _browse(
            identifier=self._source_id(entry_id, *parent.split("/"), *path),
            title=title,
            media_class=MediaClass.DIRECTORY,
            media_content_type="directory",
            can_expand=True,
            children=children,
        )

    async def _browse_genres(
        self,
        entry_id: str,
        entry_data: dict[str, Any],
        path: list[str],
    ) -> BrowseMediaSource:
        if not path:
            response = await self._get(
                entry_id,
                entry_data,
                "/api/v2/catalog/filters",
                {"type": "movie", "skip_technical": "true"},
            )
            genres = response.get("genres")
            if not isinstance(genres, list):
                raise SiloApiError("Silo genre response has no genres list")
            children = [
                _browse(
                    identifier=self._source_id(
                        entry_id, "movies", "genres", "genre", str(genre)
                    ),
                    title=str(genre),
                    media_class=MediaClass.GENRE,
                    media_content_type="genre",
                    can_expand=True,
                )
                for genre in genres
                if isinstance(genre, str) and genre
            ]
            return _browse(
                identifier=self._source_id(entry_id, "movies", "genres"),
                title="Movie Genres",
                media_class=MediaClass.DIRECTORY,
                media_content_type="directory",
                can_expand=True,
                children=children,
            )

        if len(path) < 2 or path[0] != "genre":
            raise ValueError("Invalid Silo genre folder")
        genre = path[1]
        return await self._browse_catalog(
            entry_id,
            entry_data,
            "movie",
            path[2:],
            parent=f"movies/genres/genre/{genre}",
            title=genre,
            sort="title",
            genre=genre,
        )

    async def _browse_series(
        self,
        entry_id: str,
        entry_data: dict[str, Any],
        path: list[str],
    ) -> BrowseMediaSource:
        if not path:
            raise ValueError("Missing Silo series identifier")
        series_id = path[0]
        response = await self._get(
            entry_id,
            entry_data,
            f"/api/v2/catalog/series/{quote(series_id, safe='')}/seasons",
        )
        seasons = _items(response)
        children = [
            _browse(
                identifier=self._source_id(
                    entry_id,
                    "tv",
                    "season",
                    series_id,
                    str(season.get("season_number", 0)),
                ),
                title=str(
                    season.get("title")
                    or f"Season {season.get('season_number', 0)}"
                ),
                media_class=MediaClass.SEASON,
                media_content_type="season",
                can_expand=True,
                thumbnail=_artwork(season, entry_data["api"].base_url),
            )
            for season in seasons
        ]
        return _browse(
            identifier=self._source_id(entry_id, "tv", "series", series_id),
            title="Seasons",
            media_class=MediaClass.DIRECTORY,
            media_content_type="directory",
            can_expand=True,
            children=children,
        )

    async def _browse_episodes(
        self,
        entry_id: str,
        entry_data: dict[str, Any],
        series_id: str,
        season_number: str,
    ) -> BrowseMediaSource:
        try:
            season = int(season_number)
        except ValueError as err:
            raise ValueError("Invalid Silo season number") from err
        response = await self._get(
            entry_id,
            entry_data,
            (
                f"/api/v2/catalog/series/{quote(series_id, safe='')}/"
                f"seasons/{season}/episodes"
            ),
        )
        episodes = _items(response)
        children = [
            self._episode_item(
                entry_id,
                episode,
                str(episode.get("content_id") or ""),
                episode.get("season_number", season),
                episode.get("episode_number"),
                entry_data["api"].base_url,
            )
            for episode in episodes
            if isinstance(episode.get("content_id"), str)
        ]
        return _browse(
            identifier=self._source_id(
                entry_id, "tv", "season", series_id, season_number
            ),
            title=f"Season {season}",
            media_class=MediaClass.DIRECTORY,
            media_content_type="directory",
            can_expand=True,
            children=children,
        )

    def _episode_item(
        self,
        entry_id: str,
        episode: dict[str, Any],
        content_id: str,
        season_number: Any,
        episode_number: Any,
        base_url: str,
    ) -> BrowseMediaSource:
        title = str(episode.get("title") or "Untitled")
        if isinstance(season_number, int) and isinstance(episode_number, int):
            title = f"S{season_number:02}E{episode_number:02} - {title}"
        overview = episode.get("overview")
        if isinstance(overview, str) and overview:
            title = f"{title} - {overview[:160]}"
        return _browse(
            identifier=self._source_id(entry_id, "tv", "episode", content_id),
            title=title,
            media_class=MediaClass.EPISODE,
            media_content_type="episode",
            thumbnail=_artwork(episode, base_url),
        )

    async def _browse_collections(
        self, entry_id: str, entry_data: dict[str, Any]
    ) -> BrowseMediaSource:
        personal_response, server_response = await asyncio.gather(
            self._get(entry_id, entry_data, "/api/v2/collections"),
            self._get(entry_id, entry_data, "/api/v2/collections/server"),
        )
        personal = _items(personal_response)
        base_url = entry_data["api"].base_url
        children = [
            self._collection_item(entry_id, collection, "user", base_url)
            for collection in personal
        ]
        libraries = server_response.get("libraries")
        if not isinstance(libraries, list):
            raise SiloApiError("Silo server collections response has no libraries list")
        for library in libraries:
            if not isinstance(library, dict) or not isinstance(
                library.get("collections"), list
            ):
                raise SiloApiError("Silo server collections response is malformed")
            library_id = library.get("library_id")
            if not isinstance(library_id, (str, int)) or isinstance(library_id, bool):
                raise SiloApiError("Silo server collection has no library identifier")
            if any(
                not isinstance(collection, dict)
                for collection in library["collections"]
            ):
                raise SiloApiError(
                    "Silo server collection list contains an invalid entry"
                )
            children.extend(
                self._collection_item(
                    entry_id,
                    collection,
                    "library",
                    base_url,
                    str(library_id),
                )
                for collection in library["collections"]
            )
        return _browse(
            identifier=self._source_id(entry_id, "collections"),
            title="Collections",
            media_class=MediaClass.DIRECTORY,
            media_content_type="directory",
            can_expand=True,
            children=children,
        )

    def _collection_item(
        self,
        entry_id: str,
        collection: dict[str, Any],
        source: str,
        base_url: str,
        library_id: str | None = None,
    ) -> BrowseMediaSource:
        collection_id = collection.get("id")
        if not isinstance(collection_id, str) or not collection_id:
            collection_id = collection.get("collection_id")
        if not isinstance(collection_id, str) or not collection_id:
            raise SiloApiError("Silo collection is missing its identifier")
        title = str(collection.get("title") or "Untitled collection")
        return _browse(
            identifier=self._source_id(
                entry_id,
                "collections",
                "collection",
                source,
                collection_id,
                title,
                library_id or "-",
            ),
            title=title,
            media_class=MediaClass.DIRECTORY,
            media_content_type="directory",
            can_expand=True,
            thumbnail=_artwork(collection, base_url),
        )

    async def _browse_item_detail(
        self,
        entry_id: str,
        entry_data: dict[str, Any],
        path: list[str],
    ) -> BrowseMediaSource:
        if not path:
            raise ValueError("Missing Silo movie identifier")
        content_id = path[0]
        response = await self._get(
            entry_id,
            entry_data,
            f"/api/v2/catalog/items/{quote(content_id, safe='')}",
        )
        title = _year_title(response)
        overview = response.get("overview")
        children = []
        if isinstance(overview, str) and overview:
            children.append(
                _browse(
                    identifier=self._source_id(
                        entry_id, "movies", "item", content_id, "description"
                    ),
                    title=overview,
                    media_class=MediaClass.VIDEO,
                    media_content_type="text",
                )
            )
        return _browse(
            identifier=self._source_id(entry_id, "movies", "item", content_id),
            title=title,
            media_class=MediaClass.MOVIE,
            media_content_type="movie",
            can_expand=bool(children),
            thumbnail=_artwork(response, entry_data["api"].base_url),
            children=children,
        )

    async def async_search_media(
        self, item: MediaSourceItem, query: SearchMediaQuery
    ) -> Any:
        if SearchMedia is None:
            raise NotImplementedError(
                "This Home Assistant version does not support media source search"
            )
        search_text = str(getattr(query, "search_query", "")).strip()
        if not search_text:
            return SearchMedia(result=[])

        try:
            entry_id, entry_data, parts = self._entry_for(item.identifier)
            media_types = ["movie", "series"]
            if parts and parts[0] == "movies":
                media_types = ["movie"]
            elif parts and parts[0] == "tv":
                media_types = ["series"]
            query_type = getattr(query, "media_content_type", None)
            if query_type in ("movie", "tvshow"):
                media_types = ["movie" if query_type == "movie" else "series"]
            results: list[BrowseMediaSource] = []
            for media_type in media_types:
                response = await self._get(
                    entry_id,
                    entry_data,
                    "/api/v2/catalog",
                    {
                        "q": search_text,
                        "type": media_type,
                        "limit": _PAGE_SIZE,
                        "sort": "title",
                    },
                )
                for media in _items(response):
                    content_id = media.get("content_id")
                    if not isinstance(content_id, str) or not content_id:
                        continue
                    if media_type == "series":
                        identifier = self._source_id(
                            entry_id, "tv", "series", content_id
                        )
                        media_class = MediaClass.TV_SHOW
                        content_type = "tvshow"
                    else:
                        identifier = self._source_id(
                            entry_id, "movies", "item", content_id
                        )
                        media_class = MediaClass.MOVIE
                        content_type = "movie"
                    results.append(
                        _browse(
                            identifier=identifier,
                            title=_year_title(media),
                            media_class=media_class,
                            media_content_type=content_type,
                            can_expand=True,
                            thumbnail=_artwork(media, entry_data["api"].base_url),
                        )
                    )
            return SearchMedia(result=results)
        except SiloAuthError as err:
            raise BrowseError(
                "Silo credentials expired or were rejected; "
                "reauthenticate the integration."
            ) from err
        except SiloApiError as err:
            raise BrowseError(f"Unable to search Silo media: {err}") from err
        except ValueError as err:
            raise BrowseError(str(err)) from err

    async def async_resolve_media(self, item: MediaSourceItem) -> Any:
        raise Unresolvable(
            "Silo playback is unavailable until a playback manager can negotiate "
            "the selected Home Assistant player's capabilities and device mapping."
        )


async def async_get_media_source(hass: HomeAssistant) -> SiloMediaSource:
    """Set up the Silo media source platform."""
    return SiloMediaSource(hass)
