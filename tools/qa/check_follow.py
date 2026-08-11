"""The Follow control on a plugin item's detail page."""
import sys
import glob as _glob
import os as _os

_ROOT = _os.path.abspath(_os.path.join(_os.path.dirname(__file__), "..", ".."))
sys.path[:0] = _glob.glob(
    _os.path.join(_ROOT, "_install/lib/python*/site-packages"))
sys.path.insert(0, _os.environ.get(
    "SUITE_PROVIDERS", "/home/rob/projects/suite/providers"))
import gi
gi.require_version("Gtk", "4.0"); gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk

FAIL = []
def check(c, m):
    print(("  ok   " if c else "  FAIL ") + m)
    if not c: FAIL.append(m)

def buttons(w, out):
    ch = w.get_first_child()
    while ch is not None:
        if isinstance(ch, Gtk.Button) and ch.get_label():
            out.append(ch.get_label())
        buttons(ch, out)
        ch = ch.get_next_sibling()

def main():
    from couch import async_loop, db
    app = Adw.Application(application_id="qa.couch.follow")
    app.runner = async_loop.AsyncRunner(); app.register(None)
    from couch.pages.detail import DetailPage
    from couch.profile import ProfileManager
    from couch.source_manager import SourceManager
    from couch.subscriptions import SubscriptionStore
    from couch.watchlist import WatchlistStore
    from suite_providers.media import ContentType, MediaItem

    db.init()
    profiles, sources = ProfileManager(), SourceManager()
    store, wl = SubscriptionStore(), WatchlistStore()
    profile = profiles.get("p1")
    for c in store.list("p1"):
        store.unsubscribe("p1", c)

    clip = MediaItem(
        provider_id="gj-a", provider_item_id="v1", title="Some clip",
        content_type=ContentType.VIDEO,
        extras={"author": "Kurzgesagt",
                "channel": {"id": "c1", "name": "Kurzgesagt",
                            "url": "https://x/c1", "thumbnail": None}})
    # A stub provider so the creator rail has something to load.
    class StubProv:
        async def get_channel_contents(self, url, limit=24):
            return [MediaItem(provider_id="gj-a", provider_item_id=f"o{i}",
                              title=f"Other clip {i}",
                              content_type=ContentType.VIDEO)
                    for i in range(4)]
    sources.provider = lambda sid: StubProv()

    page = DetailPage(clip, sources, profiles, wl, profile,
                      subscriptions=store)
    rails = []
    def find_rails(w):
        from couch.widgets.rail import CouchRail
        ch = w.get_first_child()
        while ch is not None:
            if isinstance(ch, CouchRail):
                rails.append(ch._title_label.get_text())
            find_rails(ch); ch = ch.get_next_sibling()
    find_rails(page)
    check("More from Kurzgesagt" in rails,
          f"creator rail on a plugin item: {rails}")

    labels = []; buttons(page, labels)
    check(any("Follow Kurzgesagt" == l for l in labels),
          f"Follow control offered for a plugin item: {labels}")

    page._toggle_subscription()
    labels = []; buttons(page, labels)
    check(any("Following Kurzgesagt" == l for l in labels),
          f"label reflects the new state: {labels}")
    check(store.count("p1") == 1, "subscription stored")

    film = MediaItem(provider_id="jf1", provider_item_id="m1",
                     title="Heat", content_type=ContentType.MOVIE, year=1995)
    page2 = DetailPage(film, sources, profiles, wl, profile,
                       subscriptions=store)
    labels2 = []; buttons(page2, labels2)
    rails2 = []
    def find2(w):
        from couch.widgets.rail import CouchRail
        ch = w.get_first_child()
        while ch is not None:
            if isinstance(ch, CouchRail):
                rails2.append(ch._title_label.get_text())
            find2(ch); ch = ch.get_next_sibling()
    find2(page2)
    check(not any("More from" in r for r in rails2),
          f"no creator rail on library items: {rails2}")
    check(not any("Follow" in l for l in labels2),
          f"no Follow control on library items: {labels2}")

    for c in store.list("p1"):
        store.unsubscribe("p1", c)
    print("\nRESULT:", "PASS" if not FAIL else f"FAIL ({len(FAIL)})")
    return 1 if FAIL else 0

if __name__ == "__main__":
    Adw.init(); sys.exit(main())
