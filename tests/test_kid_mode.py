"""Kid mode: what a capped profile sees, and what needs a grown-up."""

import asyncio
import types

import pytest

from couch.aggregator import ContentAggregator
from couch.models import (Capability, ContentRating, ContentType, MediaItem)
from couch.profile import Profile, ProfileManager


@pytest.fixture(autouse=True)
def clean_db():
    from couch import db
    db.init()
    with db.transaction() as c:
        c.execute("DELETE FROM profiles")
        c.execute("DELETE FROM settings")


@pytest.fixture
def profiles():
    return ProfileManager()


def film(title, rating, number="1", source="src"):
    return MediaItem(source, number, title, ContentType.MOVIE, rating=rating,
                     canonical_id=f"tmdb:{number}")


def kid(cap=ContentRating.PG, **kwargs):
    return Profile("k", "Kid", is_kid=True, max_content_rating=cap, **kwargs)


# -- what a profile may see ------------------------------------------------

def test_cap_hides_higher_and_unrated():
    assert kid().allows(film("ok", ContentRating.PG))
    assert not kid().allows(film("no", ContentRating.R))
    assert not kid().allows(film("unknown", None))
    assert Profile("a", "Adult").allows(film("no", ContentRating.R))


def test_title_lists():
    assert kid(allowed_titles={"tmdb:1"}).allows(film("x", None))
    assert not kid(cap=None, blocked_titles={"tmdb:1"}).allows(
        film("x", ContentRating.G))


def test_unrated_episode_takes_its_shows_rating():
    def show(rating):
        return MediaItem("src", "s", "S", ContentType.SHOW, rating=rating)

    def episode(rating=None):
        return MediaItem("src", "e", "E", ContentType.EPISODE, rating=rating)

    ep = episode()
    assert kid().allows_episode(ep, show(ContentRating.TV_Y))
    assert kid().allows(ep)
    assert not kid().allows_episode(episode(), show(ContentRating.TV_MA))
    assert not kid().allows_episode(
        episode(ContentRating.TV_MA), show(ContentRating.TV_Y))


def aggregator(library, profiles):
    class Provider:
        def get_capabilities(self):
            return {Capability.SEARCH, Capability.MOVIES}

        async def find_by_canonical_id(self, cid, _creds):
            return next((i for i in library if i.canonical_id == cid), None)

        async def search(self, _query, _creds):
            return library

    cfg = types.SimpleNamespace(id="src", enabled=True, display_name="Src")
    sources = types.SimpleNamespace(
        providers_for=lambda: [(cfg, Provider())], config=lambda _i: cfg)
    return ContentAggregator(sources, profiles)


def test_source_lookup_respects_the_cap(profiles):
    agg = aggregator([film("R film", ContentRating.R)], profiles)
    adult = Profile("a", "Adult")
    assert asyncio.run(agg.all_matches(kid(), "tmdb:1")) == []
    assert len(asyncio.run(agg.all_matches(adult, "tmdb:1"))) == 1


def test_source_lookup_respects_allowed_sources(profiles):
    agg = aggregator([film("Fine", ContentRating.G)], profiles)
    assert asyncio.run(
        agg.all_matches(kid(allowed_sources={"other"}), "tmdb:1")) == []


def test_trending_shows_only_what_the_library_vouches_for(
        profiles, monkeypatch):
    from couch import metadata

    async def trending(limit):
        return [{"kind": "movie", "id": n, "title": t} for n, t in
                ((1, "Allowed"), (2, "Too old"), (3, "Not in library"))]

    monkeypatch.setattr(metadata, "trending_items", trending)
    agg = aggregator([film("Allowed", ContentRating.G, "1"),
                      film("Too old", ContentRating.R, "2")], profiles)

    def titles(profile):
        return [i.title for i in asyncio.run(agg.trending(profile))]

    assert titles(kid()) == ["Allowed"]
    assert len(titles(Profile("a", "Adult"))) == 3


# -- PIN rules -------------------------------------------------------------

@pytest.mark.parametrize("pin", ["123", "123456", "12a4", "", "١٢٣٤"])
def test_only_four_digit_pins(profiles, pin):
    prof, _ = profiles.create_profile("Ann")
    with pytest.raises(ValueError):
        profiles.set_pin(prof.id, pin)
    with pytest.raises(ValueError):
        profiles.create_profile("Bob", is_protected=True, pin=pin)


def test_open_pages_see_a_changed_cap(profiles):
    prof, _ = profiles.create_profile("K", is_kid=True)
    active = profiles.set_active(prof.id)
    profiles.update_profile(prof.id, max_content_rating=ContentRating.G)
    assert active is profiles.active is prof
    assert active.max_content_rating is ContentRating.G


def test_wrong_pins_lock_every_candidate(profiles):
    ann, _ = profiles.create_profile("Ann", is_protected=True, pin="1111")
    bob, _ = profiles.create_profile("Bob", is_protected=True, pin="2222")
    assert profiles.try_any_pin([ann, bob], "2222") is bob
    for _ in range(3):
        assert profiles.try_any_pin([ann, bob], "9999") is None
    assert profiles.try_any_pin([ann, bob], "1111") is None
    assert not profiles.try_pin(bob.id, "2222")


@pytest.fixture
def family(profiles):
    ann, _ = profiles.create_profile("Ann", is_protected=True, pin="1111")
    shared, _ = profiles.create_profile("Shared")
    child, _ = profiles.create_profile("Kid", is_kid=True,
                                       max_content_rating=ContentRating.PG)
    return types.SimpleNamespace(ann=ann, shared=shared, kid=child)


def test_leaving_kid_profile_needs_a_grown_up(profiles, family):
    profiles.set_active(family.kid.id)
    profiles.clear_active()                         # Switch Profile
    after_restart = ProfileManager()
    for manager in (profiles, after_restart):
        assert [p.name for p in manager.unlockers_to_enter(
            family.shared.id)] == ["Ann"]
        assert manager.needs_pin_to_enter(family.ann.id)
        assert not manager.needs_pin_to_enter(family.kid.id)


def test_adult_to_unprotected_adult_is_free(profiles, family):
    profiles.set_active(family.ann.id)
    profiles.clear_active()
    assert not profiles.needs_pin_to_enter(family.shared.id)


def test_household_without_pins_is_never_locked_out(profiles):
    child, _ = profiles.create_profile("Kid", is_kid=True)
    adult, _ = profiles.create_profile("Ann")
    profiles.set_active(child.id)
    assert not profiles.unlockers_to_manage()
    assert not profiles.needs_pin_to_enter(adult.id)


# -- the window enforces them ----------------------------------------------

@pytest.fixture
def window(gtk, sync_async, family):
    from couch.window import CouchWindow
    win = CouchWindow()
    win._present_initial = lambda: False
    # The window has its own ProfileManager; use its objects.
    for name in ("ann", "shared", "kid"):
        setattr(win, name, win.profiles.get(getattr(family, name).id))
    yield win
    win.destroy()


def page_name(win):
    page = win.nav.get_visible_page()
    return type(page).__name__ if page else None


def enter_pin(win, pin):
    dialog = win._pin_dialog
    assert dialog is not None, "no PIN was asked for"
    for digit in pin:
        dialog._press_digit(digit)


def test_kid_cannot_open_settings(window):
    window._enter_profile(window.kid)
    window.activate_action("win.open-settings", None)   # shortcut
    window._home_page.emit("settings-requested")        # button
    assert page_name(window) == "HomePage"
    enter_pin(window, "9999")
    assert page_name(window) == "HomePage"
    enter_pin(window, "1111")
    assert page_name(window) == "SettingsPage"


@pytest.mark.parametrize("signal", ["manage-requested", "create-requested"])
def test_picker_management_needs_pin(window, monkeypatch, signal):
    created = []
    monkeypatch.setattr(window, "_open_create_profile",
                        lambda: created.append(1))
    window._push_profile_picker()
    window.nav.get_visible_page().emit(signal)
    assert page_name(window) == "ProfilePickerPage" and not created
    enter_pin(window, "1111")
    assert created or page_name(window) == "SettingsPage"


def test_editing_protected_profile_needs_its_pin(window, monkeypatch):
    edited = []
    monkeypatch.setattr(window, "_open_edit_profile", edited.append)
    window._enter_profile(window.shared)
    window._request_settings(window.shared)
    settings = window.nav.get_visible_page()
    settings.emit("edit-profile-requested", window.kid)
    assert edited == [window.kid]
    settings.emit("edit-profile-requested", window.ann)
    assert edited == [window.kid]
    enter_pin(window, "1111")
    assert edited == [window.kid, window.ann]


def test_pin_is_not_asked_twice(window, monkeypatch):
    edited = []
    monkeypatch.setattr(window, "_open_edit_profile", edited.append)
    window._enter_profile(window.kid)
    window._request_settings(window.kid)
    enter_pin(window, "1111")
    window.nav.get_visible_page().emit("edit-profile-requested", window.ann)
    assert edited == [window.ann]


def test_nothing_above_the_cap_opens_or_plays(window):
    window._enter_profile(window.kid)
    item = film("R film", ContentRating.R)
    window._on_item_activated(None, item)
    window._open_playback(item)
    assert page_name(window) == "HomePage"


# -- edit dialog -----------------------------------------------------------

def test_kid_switch_picks_a_cap(gtk, profiles):
    from couch.dialogs.edit_profile import EditProfileDialog
    dialog = EditProfileDialog(profiles, None)
    dialog._name.set_text("Kid")
    dialog._kid_switch.set_active(True)
    dialog._save()
    assert profiles.all_profiles()[0].max_content_rating is ContentRating.PG


@pytest.mark.parametrize("pin", ["", "123456"])
def test_protect_without_valid_pin_is_refused(gtk, profiles, pin):
    from couch.dialogs.edit_profile import EditProfileDialog
    dialog = EditProfileDialog(profiles, None)
    dialog._name.set_text("Ann")
    dialog._protect_switch.set_active(True)
    dialog._pin_row.set_text(pin)
    dialog._save()
    assert profiles.all_profiles() == []
    assert dialog._pin_row.has_css_class("error")
