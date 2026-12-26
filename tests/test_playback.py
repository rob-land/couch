"""Playback page lifecycle: every exit stops everything, once."""

import time
import types

import pytest

from couch.input import Action
from couch.models import ContentType, MediaItem, StreamInfo

pytestmark = pytest.mark.usefixtures("gtk", "sync_async")


class FakeMpv:
    pause = False
    terminated = False

    def terminate(self):
        self.terminated = True


class FakeProvider:
    def __init__(self):
        self.reports = []
        self.next_episode = None

    async def report_progress(self, item, position, creds, completed=False):
        self.reports.append((position, completed))

    async def get_next_episode(self, item, creds):
        return self.next_episode


def episode(number):
    return MediaItem("src", str(number), f"Episode {number}",
                     ContentType.EPISODE, parent_id="show",
                     runtime_seconds=1000, progress_seconds=100.0,
                     progress_fraction=0.1)


@pytest.fixture
def provider():
    return FakeProvider()


@pytest.fixture
def make_page(provider):
    from couch import db
    from couch.pages.playback import PlaybackPage
    from couch.profile import Profile
    db.init()
    pages = []

    def make(playing=True, profile=None, **kwargs):
        sources = types.SimpleNamespace(
            config=lambda _i: types.SimpleNamespace(id="src"),
            provider=lambda _i: provider)
        profiles = types.SimpleNamespace(credentials_for=lambda *_: {})
        page = PlaybackPage(episode(1), sources, profiles,
                            profile or Profile("p", "P"), **kwargs)
        page.events = []
        for name in ("exit-playback", "play-next", "progress-saved"):
            page.connect(name, lambda *_a, n=name: page.events.append(n))
        if playing:
            page._mpv = FakeMpv()
            page._has_played = True
            page._position, page._duration = 600.0, 1000.0
        pages.append(page)
        return page

    yield make
    for page in pages:
        page.shutdown()


def spin(seconds=0.0, until=lambda: False):
    from gi.repository import GLib
    ctx = GLib.MainContext.default()
    end = time.monotonic() + seconds
    while True:
        while ctx.pending():
            ctx.iteration(False)
        if until() or time.monotonic() >= end:
            return
        time.sleep(0.01)


# -- leaving ---------------------------------------------------------------

def test_back_during_countdown_cancels_autoplay(make_page):
    page = make_page()
    page.AUTOPLAY_COUNTDOWN_S = 1
    page._show_autoplay_overlay(episode(2))
    page._on_action(Action.BACK)
    spin(1.5)
    assert "exit-playback" in page.events
    assert "play-next" not in page.events


def test_back_while_stream_resolves_never_starts_player(make_page):
    page = make_page(playing=False)
    page._init_mpv = lambda: pytest.fail("player started after exit")
    page._exit()
    page._on_stream(StreamInfo(url="http://example.invalid/x"))


def test_back_while_next_episode_resolves(make_page):
    page = make_page()
    page._exit()
    page._on_next_episode_ready(episode(2))
    assert page._autoplay_overlay is None
    assert page.events.count("exit-playback") == 1


def test_play_next_leaves_no_timers(make_page):
    page = make_page()
    mpv = page._mpv
    page._update_position()
    page._set_sleep(30)
    page._show_osd()
    page._fire_autoplay(episode(2))
    page._update_position()     # one still queued from mpv's thread
    assert mpv.terminated
    assert not any((page._progress_timer, page._sleep_timer, page._osd_timer,
                    page._clock_timer, page._volume_timer))


# -- progress --------------------------------------------------------------

def test_exit_always_sends_final_position(make_page, provider):
    page = make_page()
    page._last_report = time.monotonic()
    page._exit()
    assert provider.reports == [(600.0, False)]
    assert page._item.progress_seconds == 600.0
    assert page._item.progress_fraction == 0.6
    assert "progress-saved" in page.events


def test_finished_item_no_longer_resumes(make_page, provider):
    page = make_page()
    page._position = 980.0
    page._exit()
    assert provider.reports == [(980.0, True)]
    assert page._item.progress_seconds is None


def test_failed_start_keeps_resume_point(make_page, provider):
    page = make_page(playing=False)
    page._mpv = FakeMpv()
    page._exit()
    assert provider.reports == []
    assert page._item.progress_seconds == 100.0
    assert "progress-saved" in page.events


# -- sleep timer -----------------------------------------------------------

def test_sleep_at_end_of_program_skips_autoplay(make_page, provider):
    provider.next_episode = episode(2)
    page = make_page()
    page._set_sleep(-1)
    page._handle_eof()
    assert page._autoplay_overlay is None
    assert "exit-playback" in page.events


def test_sleep_timer_carries_to_next_episode(make_page):
    first = make_page()
    first._set_sleep(30)
    first._fire_autoplay(episode(2))
    second = make_page(sleep_deadline=first.sleep_deadline)
    assert second._sleep_timer
    assert second.sleep_deadline == first.sleep_deadline


# -- end of file -----------------------------------------------------------

def test_second_eof_does_not_restart_countdown(make_page, provider):
    provider.next_episode = episode(2)
    page = make_page()
    page._handle_eof()
    overlay = page._autoplay_overlay
    assert overlay is not None
    page._handle_eof()
    assert page._autoplay_overlay is overlay


def test_arrows_reach_the_countdown_buttons(make_page):
    page = make_page()
    page._show_autoplay_overlay(episode(2))
    assert not page._on_action(Action.LEFT)
    assert not page._on_action(Action.OK)


@pytest.fixture
def real_mpv_page(make_page):
    """A page driving real libmpv, with sound and video going nowhere."""
    pytest.importorskip("mpv", exc_type=(ImportError, OSError))
    page = make_page(playing=False)
    page._renderer = types.SimpleNamespace(
        ctx=object(), attach=lambda _m: None, close=lambda: None)
    assert page._init_mpv()
    page._mpv["ao"] = "null"
    page._mpv["vid"] = "no"
    return page


def test_real_mpv_end_of_file_offers_next_episode(real_mpv_page, provider):
    provider.next_episode = episode(2)
    page = real_mpv_page
    page._mpv.play("av://lavfi:sine=duration=1")
    spin(10, until=lambda: page._autoplay_overlay is not None)
    assert page._autoplay_overlay is not None


def test_real_mpv_load_failure_is_shown(real_mpv_page):
    page = real_mpv_page
    page._mpv.play("/nonexistent/video.mkv")
    spin(10, until=lambda: page._load_failed)
    assert page._load_failed
    assert page._video_holder.get_first_child().get_title() \
        == "Playback unavailable"


def test_real_mpv_stream_info(real_mpv_page):
    page = real_mpv_page
    page._mpv.play("av://lavfi:sine=duration=5")
    spin(10, until=lambda: page._has_played)
    page._show_stream_info()
    assert "Audio: " in page._volume_label.get_label()
