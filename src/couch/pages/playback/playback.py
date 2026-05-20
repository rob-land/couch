"""PlaybackPage — the assembled video page.

Owns __init__ + the lifecycle entry points (stream resolution, mpv
creation, exit). Feature areas live in sibling mixin modules and are
composed onto Adw.NavigationPage via plain multiple inheritance.
"""

from __future__ import annotations

import logging
import os

from gi.repository import Adw, GLib, GObject, Gtk

from ... import async_loop, db, trakt
from ... import input as input_
from ...models import MediaItem, StreamInfo
from ...profile import Profile, ProfileManager
from ...source_manager import SourceManager
from ._autoplay import AutoplayMixin
from ._controls import ControlsMixin
from ._mpv import MPVMixin
from ._osd import OSDMixin
from ._pickers import PickersMixin

log = logging.getLogger(__name__)


class PlaybackPage(
    OSDMixin,
    MPVMixin,
    ControlsMixin,
    AutoplayMixin,
    PickersMixin,
    Adw.NavigationPage,
):
    __gtype_name__ = "CouchPlaybackPage"

    __gsignals__ = {
        "exit-playback": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "play-next": (GObject.SignalFlags.RUN_FIRST, None, (object,)),
    }

    OSD_TIMEOUT_MS = 3500
    AUTOPLAY_COUNTDOWN_S = 10

    def __init__(self, item: MediaItem,
                 sources: SourceManager,
                 profiles: ProfileManager,
                 profile: Profile) -> None:
        super().__init__(title="Playing")
        self._item = item
        self._sources = sources
        self._profiles = profiles
        self._profile = profile
        self._mpv = None
        self._mpv_widget: Gtk.Widget | None = None
        self._osd_timer: int = 0
        self._progress_timer: int = 0
        self._sleep_timer: int = 0
        self._sleep_at_monotonic: float | None = None
        self._auto_paused: bool = False
        self._duration: float | None = None
        self._position: float = 0.0
        self._scrubbing: bool = False
        self._last_report: float = 0.0
        self._stream: StreamInfo | None = None

        toolbar = Adw.ToolbarView()
        self.set_child(toolbar)
        toolbar.set_top_bar_style(Adw.ToolbarStyle.RAISED_BORDER)

        # Body: video on the bottom, OSD overlaid on top.
        overlay = Gtk.Overlay()
        toolbar.set_content(overlay)

        self._video_holder = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self._video_holder.set_hexpand(True)
        self._video_holder.set_vexpand(True)
        overlay.set_child(self._video_holder)

        # Loading state shown until the first frame lands.
        self._loading = Adw.StatusPage(
            title=item.title,
            description="Starting playback…",
            icon_name="multimedia-player-symbolic",
        )
        self._loading.set_vexpand(True)
        spinner = Adw.Spinner()
        spinner.set_size_request(64, 64)
        self._loading.set_child(spinner)
        overlay.add_overlay(self._loading)

        self._osd = self._build_osd()
        overlay.add_overlay(self._osd)

        # Skip Intro button — auto-shown only while the playhead is
        # inside a chapter that smells like an intro.
        self._skip_intro_btn = Gtk.Button(label="Skip Intro")
        self._skip_intro_btn.add_css_class("couch-skip-intro")
        self._skip_intro_btn.add_css_class("suggested-action")
        self._skip_intro_btn.add_css_class("pill")
        self._skip_intro_btn.set_halign(Gtk.Align.END)
        self._skip_intro_btn.set_valign(Gtk.Align.END)
        self._skip_intro_btn.set_margin_end(48)
        self._skip_intro_btn.set_margin_bottom(180)
        self._skip_intro_btn.set_visible(False)
        self._skip_intro_btn.connect("clicked",
                                     lambda *_: self._do_skip_intro())
        overlay.add_overlay(self._skip_intro_btn)
        self._skip_intro_target: float | None = None

        # Top-right clock + ends-at label that appears when the OSD
        # is visible. Useful at night to know "should I keep going?"
        self._clock = Gtk.Label()
        self._clock.add_css_class("couch-osd-clock")
        self._clock.set_halign(Gtk.Align.END)
        self._clock.set_valign(Gtk.Align.START)
        self._clock.set_margin_top(24)
        self._clock.set_margin_end(32)
        self._clock.set_visible(False)
        overlay.add_overlay(self._clock)
        self._clock_timer: int = 0

        # Mouse-motion / key-press wakes the OSD.
        motion = Gtk.EventControllerMotion()
        motion.connect("motion", lambda *_: self._show_osd())
        overlay.add_controller(motion)

        input_.attach(self, self._on_action)

        # Kick off stream resolution + mpv embed once we're realized.
        self.connect("showing", lambda *_: self._start())

        # Pause when the kiosk window loses focus (alt-tab, system
        # notification, etc.); resume only if we were the ones who
        # paused. User-initiated pause stays paused on refocus.
        self.connect("map", lambda *_: self._wire_focus_handler())

    # ── mpv lifecycle ──
    def _start(self) -> None:
        if self._stream is not None:
            return  # already started

        log.debug("playback: start for %s (provider=%s)",
                  self._item.title, self._item.provider_id)
        cfg = self._sources.config(self._item.provider_id)
        if cfg is None:
            log.debug("playback: no source config for %s", self._item.provider_id)
            self._show_message("No source for this item.")
            return
        provider = self._sources.provider(self._item.provider_id)
        creds = self._profiles.credentials_for(self._profile.id, cfg.id)

        async def _go():
            return await provider.get_stream_url(self._item, creds)

        async_loop.run_async(
            _go(),
            on_result=self._on_stream,
            on_error=lambda exc: (
                log.exception("playback: get_stream_url failed"),
                self._show_message(f"Couldn't start playback: {exc}"),
            ),
        )

    def _on_stream(self, stream: StreamInfo) -> None:
        log.debug("playback: got stream url=%s start_offset=%s",
                  stream.url, stream.start_offset)
        self._stream = stream
        if not self._init_mpv():
            return
        log.debug("playback: mpv ready, calling play()")
        # Set the resume offset BEFORE play() — mpv consumes `start`
        # as part of the file load, which is more reliable than a
        # post-play seek that races duration probing.
        if stream.start_offset:
            try:
                self._mpv["start"] = f"{stream.start_offset:.3f}"
            except Exception:
                log.exception("set mpv start failed")
        try:
            self._mpv.play(stream.url)
            # Make sure we're not paused (defensive — focus handler
            # could have flipped pause before video-out came up).
            try:
                self._mpv.pause = False
            except Exception:
                pass
        except Exception as exc:
            log.exception("mpv play failed")
            self._show_message(f"Playback error: {exc}")
            return
        # Fallback: hide the loading overlay after 5s even if mpv
        # never reports a frame (covers VOs where neither time-pos
        # nor video-out-params land quickly).
        GLib.timeout_add_seconds(5, self._hide_loading)
        # Trakt scrobble: tell Trakt we started watching. Quietly
        # no-ops when no token is configured for this profile.
        async_loop.run_async(
            trakt.scrobble_start(self._profile.id, self._item,
                                 self._progress_percent()),
            on_error=lambda *_: None,
        )

    def _init_mpv(self) -> bool:
        if self._mpv is not None:
            return True
        try:
            import mpv  # type: ignore
        except (ImportError, OSError) as exc:
            # python-mpv loads libmpv at import time via ctypes, so a
            # missing system library raises OSError, not ImportError.
            log.exception("python-mpv not available")
            self._show_message(
                "Video backend isn't ready.\n\n"
                f"{exc}\n\n"
                "Install libmpv on the host (Silverblue: "
                "`sudo rpm-ostree install mpv-libs && systemctl reboot`)."
            )
            return False

        # Pin the GPU context to whichever display server we're on.
        # Without this, a failed EGL probe on Wayland silently falls
        # through to the X11 VO, which aborts in vo_x11_init when
        # there's no usable X server.
        opts: dict[str, object] = dict(
            ytdl=False,
            input_default_bindings=False,
            input_vo_keyboard=False,
            osc=False,
            hwdec="auto-safe",
            config=False,
            terminal=False,
        )
        if os.environ.get("WAYLAND_DISPLAY"):
            opts["gpu_context"] = "wayland"
            opts["vo"] = "gpu,wlshm"
        elif os.environ.get("DISPLAY"):
            opts["gpu_context"] = "x11egl"
            opts["vo"] = "gpu"
        else:
            opts["vo"] = "gpu"

        # Auto-load preferred subtitle language if configured.
        slang = db.get_setting("playback.slang")
        if slang:
            opts["slang"] = slang

        log.debug("playback: initializing mpv with opts=%r", opts)
        try:
            self._mpv = mpv.MPV(
                log_handler=self._on_mpv_log,
                loglevel="warn",
                **opts,
            )
        except Exception as exc:
            log.exception("mpv init failed")
            self._show_message(f"Couldn't start mpv: {exc}")
            return False
        log.debug("playback: mpv constructed")

        # mpv signals a load failure via the 'end-file' event with
        # reason='error'; surface that as an in-app message instead
        # of leaving the user on the loading spinner.
        try:
            @self._mpv.event_callback("end-file")
            def _on_end_file(event):
                data = getattr(event, "data", None) or {}
                reason = (data.get("reason") if isinstance(data, dict)
                          else getattr(data, "reason", None))
                if reason == "error":
                    err = (data.get("file_error") if isinstance(data, dict)
                           else getattr(data, "file_error", "")) or ""
                    GLib.idle_add(self._on_load_failed, str(err))
        except Exception:
            log.exception("mpv end-file handler failed")

        # Restore persisted volume + sub scale.
        saved_vol = db.get_setting("playback.volume")
        if saved_vol:
            try:
                self._mpv.volume = float(saved_vol)
            except Exception:
                log.exception("restore volume failed")
        saved_sub = db.get_setting("playback.sub_scale")
        if saved_sub:
            try:
                self._mpv["sub-scale"] = float(saved_sub)
            except Exception:
                log.exception("restore sub scale failed")
        saved_delay = db.get_setting("playback.sub_delay")
        if saved_delay:
            try:
                self._mpv["sub-delay"] = float(saved_delay)
            except Exception:
                log.exception("restore sub delay failed")
        saved_speed = db.get_setting("playback.speed")
        if saved_speed:
            try:
                self._mpv.speed = float(saved_speed)
                self._speed_btn.set_label(f"{float(saved_speed):g}×")
            except Exception:
                log.exception("restore speed failed")

        self._mpv.observe_property("time-pos", self._on_time_pos)
        self._mpv.observe_property("duration", self._on_duration)
        self._mpv.observe_property("pause", self._on_pause_changed)
        self._mpv.observe_property("eof-reached", self._on_eof)
        self._mpv.observe_property("video-out-params", self._on_video_out)

        self._show_osd()
        return True

    # ── Focus handling ──
    def _wire_focus_handler(self) -> None:
        win = self.get_root()
        if not isinstance(win, Gtk.Window):
            return
        win.connect("notify::is-active", self._on_window_focus)

    def _on_window_focus(self, win, _pspec) -> None:
        if self._mpv is None:
            return
        active = win.get_property("is-active")
        try:
            if not active:
                if not self._mpv.pause:
                    self._mpv.pause = True
                    self._auto_paused = True
            else:
                if self._auto_paused and self._mpv.pause:
                    self._mpv.pause = False
                self._auto_paused = False
        except Exception:
            log.exception("focus pause toggle failed")

    # ── Exit + error surfacing ──
    def _exit(self) -> None:
        if self._mpv is not None:
            # Final progress flush.
            self._maybe_report_progress()
            try:
                self._mpv.terminate()
            except Exception:
                log.exception("mpv terminate failed")
            self._mpv = None
        if self._osd_timer:
            GLib.source_remove(self._osd_timer)
            self._osd_timer = 0
        if self._progress_timer:
            GLib.source_remove(self._progress_timer)
            self._progress_timer = 0
        if self._sleep_timer:
            GLib.source_remove(self._sleep_timer)
            self._sleep_timer = 0
        # Final scrobble so Trakt knows we stopped here.
        async_loop.run_async(
            trakt.scrobble_stop(self._profile.id, self._item,
                                self._progress_percent()),
            on_error=lambda *_: None,
        )
        self.emit("exit-playback")

    def _show_message(self, message: str) -> None:
        # Empty the video holder, drop a nice big message in the middle.
        self._loading.set_visible(False)
        child = self._video_holder.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self._video_holder.remove(child)
            child = nxt
        status = Adw.StatusPage(
            title="Playback unavailable",
            description=message,
            icon_name="multimedia-player-symbolic",
        )
        status.set_vexpand(True)
        self._video_holder.append(status)

    # ── Input dispatch ──
    def _on_action(self, action: input_.Action) -> bool:
        if action is input_.Action.BACK or action is input_.Action.HOME:
            self._exit()
            return True
        if action is input_.Action.OK or action is input_.Action.PLAY_PAUSE:
            self._toggle_pause()
            return True
        if action is input_.Action.LEFT or action is input_.Action.SEEK_BACKWARD:
            self._seek_relative(-10)
            return True
        if action is input_.Action.RIGHT or action is input_.Action.SEEK_FORWARD:
            self._seek_relative(30)
            return True
        if action is input_.Action.UP:
            self._show_osd()
            return True
        if action is input_.Action.DOWN:
            self._show_osd()
            return True
        if action is input_.Action.VOLUME_UP:
            self._adjust_volume(5)
            return True
        if action is input_.Action.VOLUME_DOWN:
            self._adjust_volume(-5)
            return True
        if action is input_.Action.MUTE:
            self._toggle_mute()
            return True
        if action is input_.Action.INFO:
            self._show_stream_info()
            return True
        return False
