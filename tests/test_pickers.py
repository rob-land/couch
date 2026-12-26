"""Menus and playback controls work from a D-pad."""

import types

import pytest

from couch.input import Action
from couch.models import ContentType, MediaItem

from test_playback import make_page, provider, spin  # noqa: F401

pytestmark = pytest.mark.usefixtures("gtk", "sync_async")


class TrackMpv:
    pause = False
    speed = 1.0
    track_list = [
        {"type": "audio", "id": 1, "lang": "eng", "selected": True},
        {"type": "sub", "id": 1, "lang": "eng"},
        {"type": "sub", "id": 2, "title": "Signs", "selected": True},
    ]

    def __init__(self):
        self.props, self.seeks = {}, []

    def __getitem__(self, name):
        return self.props.get(name)

    def __setitem__(self, name, value):
        self.props[name] = value

    def seek(self, *args):
        self.seeks.append(args)

    def terminate(self):
        pass


@pytest.fixture
def page(make_page):  # noqa: F811
    from gi.repository import Gtk
    page = make_page()
    page._mpv = TrackMpv()
    page._start = lambda: None
    window = Gtk.Window(child=page)
    window.present()
    spin(2, until=page.get_mapped)
    page._leave_controls()
    yield page
    page.shutdown()
    window.destroy()


def focused(page):
    return page.get_root().get_focus()


def open_menu(page, button):
    page._enter_controls()
    popover = button.get_popover()
    # A compositor may dismiss a grabbing popup that no key press opened.
    popover.set_autohide(False)
    button.popup()
    spin(2, until=popover.get_mapped)
    return popover


def rows(popover):
    out = []

    def walk(widget):
        from gi.repository import Gtk
        if isinstance(widget, Gtk.ListBoxRow):
            out.append(widget)
        child = widget.get_first_child()
        while child is not None:
            walk(child)
            child = child.get_next_sibling()

    walk(popover)
    return out


def test_arrows_seek_until_controls_are_entered(page):
    page._on_action(Action.RIGHT)
    assert page._mpv.seeks == [(30, "relative")]
    page._on_action(Action.DOWN)
    assert focused(page) is page._play_btn
    page._on_action(Action.RIGHT)
    assert focused(page) is not page._play_btn
    assert page._in_controls()
    assert len(page._mpv.seeks) == 1


def test_every_control_is_reachable(page):
    page._on_action(Action.DOWN)
    reached = []
    for _ in range(12):
        reached.append(focused(page))
        page._on_action(Action.RIGHT)
    for button in (page._audio_btn, page._speed_btn, page._sleep_btn,
                   page._subs_btn):
        assert any(w is button or w.is_ancestor(button) for w in reached)


@pytest.mark.parametrize("key", [Action.UP, Action.BACK])
def test_leaving_controls_keeps_playing(page, key):
    page._on_action(Action.DOWN)
    page._on_action(key)
    assert not page._in_controls()
    assert page.events == []
    page._on_action(Action.BACK)
    assert "exit-playback" in page.events


def test_osd_timing_out_returns_to_seeking(page):
    page._on_action(Action.DOWN)
    page._hide_osd()
    assert not page._osd.get_visible()
    page._on_action(Action.LEFT)
    assert page._mpv.seeks == [(-10, "relative")]


def test_picking_subtitles(page):
    popover = open_menu(page, page._subs_btn)
    off, english, signs = rows(popover)
    assert focused(page) is signs           # opens on the current track
    english.activate()
    assert page._mpv.props["sid"] == "1"
    spin(1, until=lambda: not popover.get_visible())
    assert not popover.get_visible()


def test_subtitles_off(page):
    rows(open_menu(page, page._subs_btn))[0].activate()
    assert page._mpv.props["sid"] == "no"


def test_down_passes_through_the_sliders(page):
    from gi.repository import Gdk, Gtk
    popover = open_menu(page, page._subs_btn)
    seen = []
    for _ in range(4):
        popover._on_key(None, Gdk.KEY_Down, 0, 0)
        seen.append(focused(page))
    scales = {id(w) for w in seen if isinstance(w, Gtk.Scale)}
    assert len(scales) == 2
    assert "sub-scale" not in page._mpv.props
    popover._on_key(None, Gdk.KEY_Up, 0, 0)
    popover._on_key(None, Gdk.KEY_Up, 0, 0)
    assert isinstance(focused(page), Gtk.ListBoxRow)


def test_speed_and_sleep(page):
    speed = rows(open_menu(page, page._speed_btn))
    assert focused(page) is speed[2]        # 1x
    speed[4].activate()
    assert page._mpv.speed == 1.5
    rows(open_menu(page, page._sleep_btn))[0].activate()
    assert page._sleep_at_end


def test_osd_stays_while_a_menu_is_open(page):
    popover = open_menu(page, page._speed_btn)
    assert page._hide_osd() is True
    assert page._osd.get_visible()
    assert page._on_action(Action.BACK)     # closes only the menu
    assert not popover.get_visible()
    assert page.events == []


def test_ok_skips_intro_when_offered(page):
    page._skip_intro_btn.set_visible(True)
    page._skip_intro_target = 90.0
    page._on_action(Action.OK)
    assert page._mpv.seeks == [(90.0, "absolute")]
    page._on_action(Action.OK)
    assert page._mpv.pause is True


# -- detail page -----------------------------------------------------------

@pytest.fixture
def show_page():
    """A show on two sources, each with its own next episode."""
    from couch import db
    from couch.pages.detail import DetailPage
    from couch.profile import Profile, ProfileManager
    from couch.watchlist import WatchlistStore
    db.init()

    class Provider:
        def __init__(self, source):
            self.source = source

        async def next_up_for(self, _show, _creds):
            return MediaItem(self.source, "e", "Ep", ContentType.EPISODE,
                             season_index=1, episode_index=3)

        async def get_episodes(self, _show, _creds):
            return []

        async def get_similar(self, _item, _creds, limit=12):
            return []

    sources = types.SimpleNamespace(
        config=lambda i: types.SimpleNamespace(id=i) if i else None,
        provider=Provider)
    shows = [MediaItem(s, "s", "Show", ContentType.SHOW) for s in ("a", "b")]
    page = DetailPage(shows[0], sources, ProfileManager(), WatchlistStore(),
                      Profile("p", "P"))
    page.played = []
    page.connect("play-requested", lambda _p, it: page.played.append(it))
    return page, shows


def test_play_pause_key_plays_the_next_episode(show_page):
    page, _shows = show_page
    page._on_action(Action.PLAY_PAUSE)
    assert page.played[0].content_type is ContentType.EPISODE


def test_other_sources_do_not_replace_the_next_episode(show_page):
    page, shows = show_page
    page._apply_multi_source(shows)
    page._on_action(Action.PLAY_PAUSE)
    assert page.played[0].content_type is ContentType.EPISODE
    assert page.played[0].provider_id == "a"


def test_switching_source_plays_from_it(show_page):
    page, shows = show_page
    page._apply_multi_source(shows)
    choices = page._source_choices()
    assert [c.selected for c in choices] == [True, False]
    choices[1].activate()
    page._on_action(Action.PLAY_PAUSE)
    assert page.played[0].provider_id == "b"
    assert page.played[0].content_type is ContentType.EPISODE
    assert page._source_picker.get_label() == "Play from: b"
