"""The subscriptions payoff: follow a creator, get their new items in
one merged rail — cached, bounded, and resilient to a broken source."""
import sys, asyncio, time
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

CALLS = {"n": 0}

def main():
    from couch import db
    from couch.aggregator import ContentAggregator
    from couch.profile import ProfileManager
    from couch.source_manager import SourceManager
    from couch.subscriptions import Channel, SubscriptionStore
    from suite_providers.media import ContentType, MediaItem

    class StubChannels:
        def __init__(self, sid, broken=False):
            self.sid, self.broken = sid, broken
        async def get_channel_contents(self, url, limit=24):
            CALLS["n"] += 1
            if self.broken:
                raise RuntimeError("plugin exploded")
            return [MediaItem(provider_id=self.sid,
                              provider_item_id=f"{url}-{i}",
                              title=f"{url} clip {i}",
                              content_type=ContentType.VIDEO)
                    for i in range(3)]

    db.init()
    profiles, sources = ProfileManager(), SourceManager()
    agg = ContentAggregator(sources, profiles)
    profile = profiles.get("p1")
    store = SubscriptionStore()
    for c in store.list("p1"):
        store.unsubscribe("p1", c)

    good = Channel("gj-a", "c1", "Kurzgesagt", url="https://x/c1")
    good2 = Channel("gj-a", "c2", "Veritasium", url="https://x/c2")
    bad = Channel("gj-b", "c3", "Broken Source", url="https://x/c3")
    sources.provider = lambda sid: (
        StubChannels(sid, broken=(sid == "gj-b")))

    items = asyncio.run(agg.subscription_feed(profile, [good, good2, bad]))
    names = {i.provider_id for i in items}
    check(len(items) == 6, f"merged both working channels ({len(items)})")
    check("gj-b" not in names, "a broken source drops out, feed survives")
    check(CALLS["n"] == 3, f"one fetch per channel ({CALLS['n']})")

    before = CALLS["n"]
    asyncio.run(agg.subscription_feed(profile, [good, good2, bad]))
    check(CALLS["n"] == before + 1,
          f"cache serves repeats; only the failed one retried "
          f"({CALLS['n'] - before} call)")

    asyncio.run(agg.subscription_feed(profile, [good, good2], force=True))
    check(CALLS["n"] > before + 1, "force refetches")

    def _raise(sid):
        raise KeyError(sid)
    sources.provider = _raise
    gone = asyncio.run(agg.subscription_feed(profile, [
        Channel("deleted-src", "c8", "Gone", url="https://x/c8")]))
    check(gone == [], "a subscription whose source was removed is skipped")
    sources.provider = lambda sid: StubChannels(sid, broken=(sid == "gj-b"))

    no_url = Channel("gj-a", "c9", "No URL")
    got = asyncio.run(agg.subscription_feed(profile, [no_url]))
    check(got == [], "a channel with no url is skipped, not crashed")

    print("\nRESULT:", "PASS" if not FAIL else f"FAIL ({len(FAIL)})")
    return 1 if FAIL else 0

if __name__ == "__main__":
    Adw.init(); sys.exit(main())
