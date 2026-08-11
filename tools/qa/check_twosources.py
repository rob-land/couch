"""Two servers holding the same films: one tile, and a choice of source."""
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
from gi.repository import Adw

FAIL = []
def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond: FAIL.append(msg)

def main():
    import asyncio
    from couch import async_loop, db
    app = Adw.Application(application_id="qa.couch.two")
    app.runner = async_loop.AsyncRunner(); app.register(None)
    from couch.aggregator import ContentAggregator
    from couch.profile import ProfileManager
    from couch.source_manager import SourceManager
    from suite_providers.media import ContentType

    db.init()
    with db.transaction() as c:
        # A second Jellyfin pointed at the same fake server: identical
        # titles, different source ids, no TMDB ids anywhere.
        c.execute(
            "INSERT OR REPLACE INTO sources (id, provider, display_name,"
            " config_json, enabled, sort_order) VALUES"
            " ('jf2', 'jellyfin', 'Attic Server',"
            " '{\"server_url\": \"http://127.0.0.1:8811\"}', 1, 2)")
        c.execute(
            "INSERT OR REPLACE INTO source_credentials VALUES"
            " ('p1', 'jf2', '{\"access_token\": \"tok\","
            " \"user_id\": \"u1\"}')")

    profiles, sources = ProfileManager(), SourceManager()
    agg = ContentAggregator(sources, profiles)
    profile = profiles.get("p1")

    movies = asyncio.run(agg.list_library(profile, ContentType.MOVIE, limit=60))
    titles = [m.title for m in movies]
    dupes = {t for t in titles if titles.count(t) > 1}
    check(not dupes, f"same film from two servers collapses to one tile "
                     f"({len(dupes)} duplicated)")
    check(len(movies) > 0, f"movies still present ({len(movies)})")

    target = movies[0]
    matches = asyncio.run(agg.matches_for(profile, target))
    srcs = sorted({m.provider_id for m in matches})
    check(len(matches) >= 2,
          f"both sources offered for {target.title!r}: {srcs}")

    with db.transaction() as c:
        c.execute("DELETE FROM sources WHERE id = 'jf2'")
    print("\nRESULT:", "PASS" if not FAIL else f"FAIL ({len(FAIL)})")
    return 1 if FAIL else 0

if __name__ == "__main__":
    Adw.init(); sys.exit(main())
