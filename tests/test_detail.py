"""Detail page resume label follows what was actually watched."""

import types

import pytest

from couch.models import ContentType, MediaItem
from couch.profile import ProfileManager
from couch.watchlist import WatchlistStore

pytestmark = pytest.mark.usefixtures("gtk", "sync_async")


@pytest.fixture
def open_page():
    from couch import db
    from couch.pages.detail import DetailPage
    db.init()

    def make(item, provider=None):
        config = types.SimpleNamespace(id="src") if provider else None
        sources = types.SimpleNamespace(
            config=lambda _i: config, provider=lambda _i: provider)
        return DetailPage(item, sources, ProfileManager(), WatchlistStore(),
                          types.SimpleNamespace(id="p"))
    return make


def test_label_updates_after_playback(open_page):
    item = MediaItem("src", "1", "Film", ContentType.MOVIE,
                     runtime_seconds=6000, progress_seconds=600.0,
                     progress_fraction=0.1)
    page = open_page(item)
    assert page._play_btn.get_label() == "Resume — 90m left"

    item.progress_seconds, item.progress_fraction = 3000.0, 0.5
    page.refresh_progress()
    assert page._play_btn.get_label() == "Resume — 50m left"

    item.progress_seconds, item.progress_fraction = None, 1.0
    page.refresh_progress()
    assert page._play_btn.get_label() == "Play"
    assert page._watched_btn.get_label() == "Unwatched"


def test_show_moves_on_to_the_next_episode(open_page):
    def episode(n):
        return MediaItem("src", f"e{n}", f"Ep {n}", ContentType.EPISODE,
                         season_index=1, episode_index=n)

    class Provider:
        upcoming = episode(1)

        async def next_up_for(self, _show, _creds):
            return self.upcoming

        async def get_episodes(self, _show, _creds):
            return []

        async def get_similar(self, _item, _creds, limit=12):
            return []

    provider = Provider()
    page = open_page(MediaItem("src", "s", "Show", ContentType.SHOW), provider)
    assert page._play_btn.get_label() == "Play S01E01"
    provider.upcoming = episode(2)
    page.refresh_progress()
    assert page._play_btn.get_label() == "Play S01E02"
    assert page._active_item.provider_item_id == "e2"
