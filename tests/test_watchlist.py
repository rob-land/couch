"""Watchlist entries survive the trip through SQLite."""

from suite_providers.models import StereoConfidence, StereoFormat, StereoHint

from couch import db
from couch.models import ContentRating, ContentType, MediaItem
from couch.profile import ProfileManager
from couch.watchlist import WatchlistStore, _deserialize


def test_round_trip_keeps_every_field():
    db.init()
    profile, _ = ProfileManager().create_profile("Ann")
    item = MediaItem(
        "jellyfin-1", "42", "Tron", ContentType.MOVIE,
        rating=ContentRating.PG, canonical_id="tmdb:20526",
        stereo=StereoHint(StereoFormat.SBS_HALF, StereoConfidence.SERVER),
    )
    store = WatchlistStore()
    store.add(profile.id, item)
    assert store.list(profile.id) == [item]
    assert store.contains(profile.id, item)


def test_rows_saved_before_stereo_existed_still_load():
    item = _deserialize(
        {"provider_id": "a", "provider_item_id": "1", "title": "Old",
         "content_type": "movie"})
    assert not item.stereo.format.is_stereo
