"""Multi-source UI checks that don't need a GtkApplication.

1. Continue Watching activates straight to playback (no detail page).
2. A feed source (Grayjay-style) gets its own home rail and stays out
   of the Movies library rail.
3. Tiles badge the source, not the plugin host.
"""
import sys

import glob as _glob
import os as _os

_ROOT = _os.path.abspath(_os.path.join(_os.path.dirname(__file__), "..", ".."))
sys.path[:0] = _glob.glob(
    _os.path.join(_ROOT, "_install/lib/python*/site-packages"))
sys.path.insert(0, _os.environ.get(
    "SUITE_PROVIDERS", "/home/rob/projects/suite/providers"))

import gi  # noqa: E402
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk  # noqa: E402

FAILURES: list[str] = []


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        FAILURES.append(msg)


def make_stub_feed_provider():
    from couch.providers.base import MediaProvider
    from suite_providers.media import Capability, ContentType, MediaItem

    class StubFeed(MediaProvider):
        provider_id = "stubfeed"
        display_name = "StubFeed"

        def get_capabilities(self):
            return {Capability.FEED, Capability.SEARCH}

        async def authenticate(self, credentials=None):
            from suite_providers.media import AuthStatus
            return AuthStatus(ok=True)

        async def search(self, query, credentials=None,
                         max_content_rating_index=None):
            return []

        async def list_library(self, content_type, credentials=None,
                               max_content_rating_index=None, limit=60):
            if content_type is not ContentType.OTHER:
                return []
            return [
                MediaItem(
                    provider_id=self.source_id,
                    provider_item_id=f"v{i}",
                    title=f"Feed video {i}",
                    content_type=ContentType.OTHER,
                    extras={"source_display_name":
                            self.source_display_name or self.display_name},
                )
                for i in range(6)
            ]

        async def get_stream_url(self, item, credentials=None):
            raise NotImplementedError

        async def get_continue_watching(self, credentials=None,
                                        max_content_rating_index=None,
                                        limit=12):
            return []

        async def report_progress(self, item, position_seconds,
                                  credentials=None, **kwargs):
            return None

    return StubFeed


def main():
    # HomePage builds rails that submit coroutines immediately, so the
    # async runner has to exist (normally Application.do_startup).
    from couch import async_loop
    app = Adw.Application(application_id="qa.couch.check")
    app.runner = async_loop.AsyncRunner()
    app.register(None)

    from couch import db, providers
    from couch.aggregator import ContentAggregator
    from couch.profile import ProfileManager
    from couch.source_manager import SourceManager
    from couch.widgets.rail import CouchRail
    from couch.widgets.tile import CouchTile
    from suite_providers.media import ContentType, MediaItem

    providers.REGISTRY["stubfeed"] = make_stub_feed_provider()

    db.init()
    # Register a feed source for this run.
    with db.transaction() as c:
        c.execute(
            "INSERT OR REPLACE INTO sources (id, provider, display_name,"
            " config_json, enabled, sort_order)"
            " VALUES ('sf1', 'stubfeed', 'PeerTube', '{}', 1, 5)")

    profiles = ProfileManager()
    sources = SourceManager()
    from couch.watchlist import WatchlistStore
    watchlist = WatchlistStore()
    agg = ContentAggregator(sources, profiles)
    profile = profiles.get("p1")

    print("\n1. Continue Watching resumes without a detail page")
    from couch.pages.home import HomePage
    page = HomePage(agg, sources, profiles, watchlist, profile)
    seen = {"play": None, "detail": None}
    page.connect("play-requested", lambda _p, it: seen.__setitem__("play", it))
    page.connect("item-activated", lambda _p, it: seen.__setitem__("detail", it))
    item = MediaItem(provider_id="jf1", provider_item_id="m8",
                     title="Jaws", content_type=ContentType.MOVIE)
    page._on_resume(None, item)
    check(seen["play"] is item, "CW activation emits play-requested")
    check(seen["detail"] is None, "CW activation does NOT push a detail page")

    print("\n2. Feed sources")
    feeds = agg.feed_sources(profile)
    check(("sf1", "PeerTube") in feeds,
          f"feed_sources reports the source by name: {feeds}")
    items = GLib.MainLoop()  # noqa: F841  (loop unused; run coroutine below)
    import asyncio
    got = asyncio.run(agg.feed(profile, "sf1", limit=6))
    check(len(got) == 6, f"feed() returns that source's items ({len(got)})")
    movies = asyncio.run(agg.list_library(profile, ContentType.MOVIE, limit=50))
    leaked = [m for m in movies if m.provider_id == "sf1"]
    check(not leaked,
          f"feed items stay out of the Movies library rail ({len(leaked)} leaked)")

    rails = []

    def find(w):
        child = w.get_first_child()
        while child is not None:
            if isinstance(child, CouchRail):
                rails.append(child)
            find(child)
            child = child.get_next_sibling()

    find(page)
    titles = [r._title_label.get_text() for r in rails]
    check("PeerTube" in titles, f"home has a rail named for the source: {titles}")

    print("\n3. Tile badges name the source")
    tile = CouchTile(got[0], orientation="poster")
    badge = tile._build_badge()
    label = badge.get_label() if isinstance(badge, Gtk.Label) else "(logo)"
    check(label == "P",
          f"badge initials the source, not the plugin host: {label!r}")
    check((badge.get_tooltip_text() or "") == "PeerTube",
          f"badge tooltip names the source: {badge.get_tooltip_text()!r}")

    # The stub provider only exists in this process; leaving its source
    # row behind makes the real app fail to build a provider for it and
    # come up with a blank window.
    with db.transaction() as c:
        c.execute("DELETE FROM sources WHERE provider = 'stubfeed'")

    print("\nRESULT:", "PASS" if not FAILURES else f"FAIL ({len(FAILURES)})")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    Adw.init()
    sys.exit(main())
