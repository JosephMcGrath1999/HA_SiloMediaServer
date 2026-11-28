from __future__ import annotations

from importlib.util import find_spec
import sys
import types
import unittest
from enum import StrEnum
from pathlib import Path
from types import SimpleNamespace


def _install_home_assistant_stubs() -> None:
    if "homeassistant" in sys.modules or find_spec("homeassistant") is not None:
        return

    class FakeBrowseMedia:
        def __init__(self, **kwargs):
            self.__dict__.update(kwargs)

    class FakeMediaClass(StrEnum):
        APP = "app"
        DIRECTORY = "directory"
        EPISODE = "episode"
        GENRE = "genre"
        MOVIE = "movie"
        SEASON = "season"
        TV_SHOW = "tv_show"
        VIDEO = "video"

    class FakeSearchMedia:
        def __init__(self, *, result):
            self.result = result

    class FakeSearchMediaQuery:
        pass

    media_player = types.ModuleType("homeassistant.components.media_player")
    media_player.BrowseError = type("BrowseError", (Exception,), {})
    media_player.BrowseMedia = FakeBrowseMedia
    media_player.MediaClass = FakeMediaClass
    media_player.SearchMedia = FakeSearchMedia
    media_player.SearchMediaQuery = FakeSearchMediaQuery

    media_source = types.ModuleType("homeassistant.components.media_source")

    class FakeBrowseMediaSource(FakeBrowseMedia):
        def __init__(self, *, domain, identifier, **kwargs):
            super().__init__(
                media_content_id=f"media-source://{domain}/{identifier or ''}",
                domain=domain,
                identifier=identifier,
                **kwargs,
            )

    media_source.BrowseMediaSource = FakeBrowseMediaSource
    media_source.MediaSource = object

    class FakeMediaSourceItem:
        def __init__(self, hass, domain, identifier, target_media_player):
            self.hass = hass
            self.domain = domain
            self.identifier = identifier
            self.target_media_player = target_media_player

    media_source.MediaSourceItem = FakeMediaSourceItem
    media_source.Unresolvable = type("Unresolvable", (Exception,), {})

    homeassistant = types.ModuleType("homeassistant")
    homeassistant.__path__ = []
    components = types.ModuleType("homeassistant.components")
    components.__path__ = []
    core = types.ModuleType("homeassistant.core")
    core.HomeAssistant = type("HomeAssistant", (), {})

    sys.modules.update(
        {
            "homeassistant": homeassistant,
            "homeassistant.components": components,
            "homeassistant.components.media_player": media_player,
            "homeassistant.components.media_source": media_source,
            "homeassistant.core": core,
        }
    )


_install_home_assistant_stubs()

workspace = Path(__file__).resolve().parents[1]
custom_components = types.ModuleType("custom_components")
custom_components.__path__ = [str(workspace / "custom_components")]
silo_package = types.ModuleType("custom_components.silo")
silo_package.__path__ = [str(workspace / "custom_components" / "silo")]
sys.modules.setdefault("custom_components", custom_components)
sys.modules.setdefault("custom_components.silo", silo_package)

from custom_components.silo.api import SiloAuthError
from custom_components.silo.const import DOMAIN
from custom_components.silo.media_source import SiloMediaSource


class FakeApi:
    def __init__(self):
        self.calls = []
        self.fail_auth = False
        self.base_url = "https://silo.invalid"

    async def request(self, method, path, *, params=None):
        self.calls.append((method, path, params))
        if self.fail_auth:
            raise SiloAuthError("unauthorized")
        if path == "/api/v2/catalog":
            if params.get("type") == "movie":
                cursor = params.get("cursor")
                if cursor:
                    return {"items": [], "page": {"next_cursor": None}}
                return {
                    "items": [
                        {
                            "content_id": "movie:heat-1995",
                            "type": "movie",
                            "title": "Heat",
                            "year": 1995,
                            "poster_url": "/api/v2/artwork/poster?sig=temporary",
                        }
                    ],
                    "page": {"next_cursor": "opaque/next"},
                }
            if params.get("type") == "series":
                return {
                    "items": [
                        {
                            "content_id": "series:heat",
                            "type": "series",
                            "title": "Heat",
                            "year": 2022,
                        }
                    ],
                    "page": {"next_cursor": None},
                }
            return {"items": [], "page": {"next_cursor": None}}
        if path == "/api/v2/catalog/filters":
            return {"genres": ["Drama"]}
        if path == "/api/v2/collections":
            return {"items": [{"id": "user-1", "title": "Favorites"}]}
        if path == "/api/v2/collections/server":
            return {
                "libraries": [
                    {
                        "library_id": "2",
                        "collections": [{"id": "library-1", "title": "Classics"}],
                    }
                ]
            }
        if path.endswith("/seasons"):
            return {
                "items": [
                    {
                        "season_number": 1,
                        "title": "Season 1",
                        "poster_url": "https://silo.invalid/season.jpg",
                    }
                ]
            }
        if path.endswith("/episodes"):
            return {
                "items": [
                    {
                        "content_id": "episode:show-s01e01",
                        "season_number": 1,
                        "episode_number": 1,
                        "title": "Pilot",
                        "overview": "The series begins.",
                        "still_url": "https://silo.invalid/still.jpg",
                    }
                ]
            }
        return {"items": []}


class MediaSourceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.api = FakeApi()
        self.hass = SimpleNamespace(
            data={DOMAIN: {"entry": {"api": self.api}}},
        )
        self.source = SiloMediaSource(self.hass)

    async def test_root_has_required_categories(self):
        from homeassistant.components.media_source import MediaSourceItem

        root = await self.source.async_browse_media(
            MediaSourceItem(self.hass, DOMAIN, "", None)
        )
        self.assertEqual(root.title, "Silo Media Server")
        self.assertEqual(
            [child.title for child in root.children],
            ["Movies", "TV Shows", "Collections", "Recently Added"],
        )

    async def test_movie_page_includes_year_artwork_and_cursor(self):
        from homeassistant.components.media_source import MediaSourceItem

        page = await self.source.async_browse_media(
            MediaSourceItem(self.hass, DOMAIN, "server/entry/movies", None)
        )
        movie = next(child for child in page.children if child.media_class == "movie")
        next_page = page.children[-1]
        self.assertEqual(movie.title, "Heat (1995)")
        self.assertEqual(
            movie.thumbnail,
            "https://silo.invalid/api/v2/artwork/poster?sig=temporary",
        )
        self.assertNotIn("sa_", movie.thumbnail)
        self.assertFalse(movie.can_play)
        self.assertIn("opaque%2Fnext", next_page.identifier)

        await self.source.async_browse_media(
            MediaSourceItem(self.hass, DOMAIN, next_page.identifier, None)
        )
        self.assertEqual(self.api.calls[-1][2]["cursor"], "opaque/next")

    async def test_genre_facet_uses_catalog_filter_api(self):
        from homeassistant.components.media_source import MediaSourceItem

        genres = await self.source.async_browse_media(
            MediaSourceItem(self.hass, DOMAIN, "server/entry/movies/genres", None)
        )
        self.assertEqual([child.title for child in genres.children], ["Drama"])
        self.assertEqual(self.api.calls[-1][1], "/api/v2/catalog/filters")

    async def test_browse_responses_are_cached(self):
        from homeassistant.components.media_source import MediaSourceItem

        item = MediaSourceItem(self.hass, DOMAIN, "server/entry/movies/genres", None)
        await self.source.async_browse_media(item)
        await self.source.async_browse_media(item)
        self.assertEqual(len(self.api.calls), 1)

    async def test_tv_browses_seasons_and_episode_details(self):
        from homeassistant.components.media_source import MediaSourceItem

        seasons = await self.source.async_browse_media(
            MediaSourceItem(
                self.hass,
                DOMAIN,
                "server/entry/tv/series/series%3Ashow",
                None,
            )
        )
        self.assertEqual(seasons.children[0].title, "Season 1")
        episodes = await self.source.async_browse_media(
            MediaSourceItem(
                self.hass,
                DOMAIN,
                "server/entry/tv/season/series%3Ashow/1",
                None,
            )
        )
        self.assertIn("Pilot - The series begins.", episodes.children[0].title)
        self.assertEqual(
            episodes.children[0].thumbnail,
            "https://silo.invalid/still.jpg",
        )

    async def test_server_collections_are_browsable_by_library(self):
        from homeassistant.components.media_source import MediaSourceItem

        collections = await self.source.async_browse_media(
            MediaSourceItem(self.hass, DOMAIN, "server/entry/collections", None)
        )
        self.assertEqual(
            [child.title for child in collections.children],
            ["Favorites", "Classics"],
        )
        await self.source.async_browse_media(
            MediaSourceItem(
                self.hass,
                DOMAIN,
                "server/entry/collections/collection/library/library-1/"
                "Classics/2",
                None,
            )
        )
        self.assertEqual(self.api.calls[-1][2]["source"], "library_collection")
        self.assertEqual(self.api.calls[-1][2]["library_id"], "2")

    async def test_recently_added_uses_cursor_paged_catalog(self):
        from homeassistant.components.media_source import MediaSourceItem

        recent = await self.source.async_browse_media(
            MediaSourceItem(self.hass, DOMAIN, "server/entry/recent/movies", None)
        )
        self.assertEqual(self.api.calls[-1][2]["sort"], "-added_at")
        self.assertEqual(self.api.calls[-1][2]["type"], "movie")
        self.assertTrue(recent.children[-1].title == "Next page")

    async def test_search_returns_movies_and_tv_shows(self):
        from homeassistant.components.media_source import MediaSourceItem

        results = await self.source.async_search_media(
            MediaSourceItem(self.hass, DOMAIN, "server/entry/root", None),
            SimpleNamespace(search_query="Heat", media_content_type=None),
        )
        self.assertEqual(
            [result.title for result in results.result],
            ["Heat (1995)", "Heat (2022)"],
        )
        self.assertEqual(self.api.calls[-1][2]["q"], "Heat")

    async def test_expired_credentials_are_reported_as_browse_errors(self):
        from homeassistant.components.media_player import BrowseError
        from homeassistant.components.media_source import MediaSourceItem

        self.api.fail_auth = True
        with self.assertRaises(BrowseError):
            await self.source.async_browse_media(
                MediaSourceItem(self.hass, DOMAIN, "server/entry/movies", None)
            )

    async def test_resolve_refuses_playback_without_device_capabilities(self):
        from homeassistant.components.media_source import MediaSourceItem, Unresolvable

        with self.assertRaises(Unresolvable):
            await self.source.async_resolve_media(
                MediaSourceItem(self.hass, DOMAIN, "server/entry/movies/item/id", None)
            )


if __name__ == "__main__":
    unittest.main()
