"""SubscriptionStore behaviour, including subscribing straight from an
item's author (the primary 10-foot path)."""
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
    from couch import db
    from couch.subscriptions import (Channel, SubscriptionStore,
                                     channel_from_item)
    from suite_providers.media import ContentType, MediaItem
    db.init()
    store = SubscriptionStore()
    P = "p1"
    for c in store.list(P):
        store.unsubscribe(P, c)

    item = MediaItem(
        provider_id="grayjay-1", provider_item_id="v1",
        title="Some video", content_type=ContentType.OTHER,
        extras={"channel": {"id": "ch99", "name": "Kurzgesagt",
                           "url": "https://peertube/c/kurz",
                           "thumbnail": "https://t/a.png"},
                "source_display_name": "PeerTube"})
    ch = channel_from_item(item)
    check(ch is not None and ch.name == "Kurzgesagt",
          f"channel derived from the item's author: {ch}")
    check(ch.source_id == "grayjay-1" and ch.channel_id == "ch99",
          "channel keyed by (source, channel id)")

    check(not store.is_subscribed(P, ch), "not subscribed initially")
    check(store.toggle(P, ch) is True, "toggle subscribes")
    check(store.is_subscribed(P, ch), "subscription persists")
    check([c.name for c in store.list(P)] == ["Kurzgesagt"],
          "listed for the profile")
    check(store.list("other-profile") == [],
          "another profile has its own list")

    other = Channel(source_id="grayjay-2", channel_id="ch99",
                    name="Same id, other source")
    store.subscribe(P, other)
    check(store.count(P) == 2,
          "same channel id on two sources stays distinct")
    check([c.name for c in store.list(P, source_id="grayjay-1")]
          == ["Kurzgesagt"], "can list per source")

    fired = []
    store.connect("subscriptions-changed", lambda _s, pid: fired.append(pid))
    check(store.toggle(P, ch) is False, "toggle unsubscribes")
    check(fired == [P], f"change signal fired once: {fired}")
    check(not store.is_subscribed(P, ch), "unsubscribe persists")

    bare = MediaItem(provider_id="jf1", provider_item_id="m1",
                     title="A film", content_type=ContentType.MOVIE)
    check(channel_from_item(bare) is None,
          "library items with no author yield no channel")

    for c in store.list(P):
        store.unsubscribe(P, c)
    print("\nRESULT:", "PASS" if not FAIL else f"FAIL ({len(FAIL)})")
    return 1 if FAIL else 0

if __name__ == "__main__":
    Adw.init(); sys.exit(main())
