"""Followed creators on plugin sources.

couch keeps its own list rather than the plugin's server-side one:
that would need a login couch deliberately doesn't ask for, and a
household's profiles want separate lists anyway. See
``docs/subscriptions.md`` for the surfaces this feeds.
"""

from __future__ import annotations

from dataclasses import dataclass

from gi.repository import GObject

from . import db


@dataclass(frozen=True)
class Channel:
    """A creator on one source."""

    source_id: str
    channel_id: str
    name: str
    url: str | None = None
    thumbnail_url: str | None = None

    @property
    def key(self) -> str:
        return f"{self.source_id}:{self.channel_id}"


def channel_from_item(item) -> Channel | None:
    """The channel an item came from, if it carries one.

    Grayjay items arrive with their ``author`` already attached, so
    subscribing needs no extra plugin call — you can follow a creator
    straight from something of theirs you're watching.
    """
    extras = getattr(item, "extras", None) or {}
    # "author" is a display string; "channel" carries the identity.
    author = extras.get("channel") or {}
    if not isinstance(author, dict):
        return None
    channel_id = author.get("id") or author.get("url")
    name = author.get("name")
    if not channel_id or not name or not item.provider_id:
        return None
    return Channel(
        source_id=item.provider_id,
        channel_id=str(channel_id),
        name=name,
        url=author.get("url"),
        thumbnail_url=author.get("thumbnail"),
    )


class SubscriptionStore(GObject.Object):
    __gtype_name__ = "CouchSubscriptionStore"

    __gsignals__ = {
        # (profile_id,) — rails and pages reload on this.
        "subscriptions-changed": (
            GObject.SignalFlags.RUN_FIRST, None, (str,)),
    }

    def subscribe(self, profile_id: str, channel: Channel) -> None:
        with db.transaction() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO subscriptions"
                " (profile_id, source_id, channel_id, channel_name,"
                "  channel_url, thumbnail_url)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (profile_id, channel.source_id, channel.channel_id,
                 channel.name, channel.url, channel.thumbnail_url),
            )
        self.emit("subscriptions-changed", profile_id)

    def unsubscribe(self, profile_id: str, channel: Channel) -> None:
        with db.transaction() as conn:
            conn.execute(
                "DELETE FROM subscriptions WHERE profile_id = ?"
                " AND source_id = ? AND channel_id = ?",
                (profile_id, channel.source_id, channel.channel_id),
            )
        self.emit("subscriptions-changed", profile_id)

    def is_subscribed(self, profile_id: str, channel: Channel) -> bool:
        row = db.conn().execute(
            "SELECT 1 FROM subscriptions WHERE profile_id = ?"
            " AND source_id = ? AND channel_id = ?",
            (profile_id, channel.source_id, channel.channel_id),
        ).fetchone()
        return row is not None

    def toggle(self, profile_id: str, channel: Channel) -> bool:
        """Subscribe or unsubscribe; returns the new subscribed state."""
        if self.is_subscribed(profile_id, channel):
            self.unsubscribe(profile_id, channel)
            return False
        self.subscribe(profile_id, channel)
        return True

    def list(self, profile_id: str,
             source_id: str | None = None) -> list[Channel]:
        """Subscribed channels, newest first."""
        sql = ("SELECT source_id, channel_id, channel_name, channel_url,"
               " thumbnail_url FROM subscriptions WHERE profile_id = ?")
        args: list[str] = [profile_id]
        if source_id is not None:
            sql += " AND source_id = ?"
            args.append(source_id)
        sql += " ORDER BY added_at DESC"
        return [
            Channel(source_id=r["source_id"], channel_id=r["channel_id"],
                    name=r["channel_name"], url=r["channel_url"],
                    thumbnail_url=r["thumbnail_url"])
            for r in db.conn().execute(sql, args)
        ]

    def count(self, profile_id: str) -> int:
        row = db.conn().execute(
            "SELECT COUNT(*) AS n FROM subscriptions WHERE profile_id = ?",
            (profile_id,),
        ).fetchone()
        return int(row["n"]) if row else 0
