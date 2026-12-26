"""Watchlist persistence keyed by (profile, item).

The watchlist table stores the full ``MediaItem`` as JSON so the home
rail can render tiles without round-tripping to the provider — even if
the provider is offline. Entries are scoped per profile.
"""

from __future__ import annotations

from dataclasses import asdict, fields
from typing import Any

from gi.repository import GObject
from suite_providers.models import (
    StereoConfidence,
    StereoFormat,
    StereoHint,
)

from . import db
from .models import ContentRating, ContentType, MediaItem


def _key_for(item: MediaItem) -> str:
    # Prefer canonical_id (cross-source dedup) when available so the
    # same content from two sources doesn't double-up in the rail.
    return item.canonical_id or item.key


def _serialize(item: MediaItem) -> dict[str, Any]:
    blob = asdict(item)
    if item.content_type is not None:
        blob["content_type"] = item.content_type.value
    if item.rating is not None:
        blob["rating"] = item.rating.value
    blob["stereo"] = {
        "format": item.stereo.format.value,
        "confidence": item.stereo.confidence.value,
    }
    return blob


def _deserialize(blob: dict[str, Any]) -> MediaItem:
    valid = {f.name for f in fields(MediaItem)}
    data = {k: v for k, v in blob.items() if k in valid}
    if data.get("content_type") is not None:
        data["content_type"] = ContentType(data["content_type"])
    if data.get("rating") is not None:
        data["rating"] = ContentRating(data["rating"])
    stereo = data.pop("stereo", None)
    if stereo:
        data["stereo"] = StereoHint(
            StereoFormat(stereo["format"]),
            StereoConfidence(stereo["confidence"]),
        )
    return MediaItem(**data)


class WatchlistStore(GObject.GObject):
    __gtype_name__ = "CouchWatchlistStore"

    __gsignals__ = {
        "watchlist-changed": (GObject.SignalFlags.RUN_FIRST, None, (str,)),
    }

    def add(self, profile_id: str, item: MediaItem) -> None:
        with db.transaction() as c:
            c.execute(
                "INSERT OR REPLACE INTO watchlist "
                "(profile_id, item_key, item_json) VALUES (?, ?, ?)",
                (profile_id, _key_for(item), db.to_json(_serialize(item))),
            )
        self.emit("watchlist-changed", profile_id)

    def remove(self, profile_id: str, item: MediaItem | str) -> None:
        # Accept either a MediaItem (preferred — uses canonical key
        # when available) or a raw item_key string for backwards
        # compatibility with callers that only have the storage key.
        key = _key_for(item) if isinstance(item, MediaItem) else item
        with db.transaction() as c:
            c.execute(
                "DELETE FROM watchlist WHERE profile_id = ? AND item_key = ?",
                (profile_id, key),
            )
        self.emit("watchlist-changed", profile_id)

    def contains(self, profile_id: str, item: MediaItem | str) -> bool:
        key = _key_for(item) if isinstance(item, MediaItem) else item
        row = db.conn().execute(
            "SELECT 1 FROM watchlist WHERE profile_id = ? AND item_key = ?",
            (profile_id, key),
        ).fetchone()
        return row is not None

    def list(self, profile_id: str) -> list[MediaItem]:
        rows = db.conn().execute(
            "SELECT item_json FROM watchlist WHERE profile_id = ? "
            "ORDER BY added_at DESC",
            (profile_id,),
        ).fetchall()
        return [_deserialize(db.from_json(r["item_json"])) for r in rows]
