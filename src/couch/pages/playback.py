"""Playback page — embeds mpv, draws the OSD, handles input.

mpv is created lazily so a missing libmpv doesn't blow up the whole
shell. If python-mpv isn't importable we surface a clear "no video
backend" message instead of crashing — useful while the dev environment
is still being set up.
"""

from __future__ import annotations

import os
import time
from typing import Callable

from gi.repository import Adw, GLib, GObject, Gtk

from .. import async_loop, db, debug, input as input_, trakt
from ..models import ContentType, MediaItem, StreamInfo
from ..profile import Profile, ProfileManager
from ..source_manager import SourceManager


def _format_time(seconds: float | None) -> str:
    if seconds is None or seconds < 0:
        return "--:--"
    s = int(seconds)
    h, rem = divmod(s, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


class PlaybackPage(Adw.NavigationPage):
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

    # ------------------------------------------------------------------
    # OSD
    # ------------------------------------------------------------------

    def _build_osd(self) -> Gtk.Widget:
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        outer.set_valign(Gtk.Align.END)
        outer.set_halign(Gtk.Align.FILL)
        outer.add_css_class("couch-osd")

        title = Gtk.Label(label=self._item.title, xalign=0.0)
        title.add_css_class("couch-osd-title")
        title.set_wrap(True)
        outer.append(title)

        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        bar.set_margin_top(12)
        outer.append(bar)

        self._time_now = Gtk.Label(label="--:--")
        self._time_now.add_css_class("couch-osd-time")
        bar.append(self._time_now)

        self._scrubber = Gtk.Scale.new_with_range(
            Gtk.Orientation.HORIZONTAL, 0.0, 1.0, 0.0001,
        )
        self._scrubber.set_draw_value(False)
        self._scrubber.add_css_class("couch-osd-scrubber")
        self._scrubber.set_hexpand(True)
        self._scrubber.connect("change-value", self._on_scrub)
        bar.append(self._scrubber)

        self._time_total = Gtk.Label(label="--:--")
        self._time_total.add_css_class("couch-osd-time")
        bar.append(self._time_total)

        controls = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL,
                           spacing=8)
        controls.set_halign(Gtk.Align.CENTER)
        controls.set_margin_top(12)
        outer.append(controls)

        self._play_btn = Gtk.Button(icon_name="media-playback-pause-symbolic")
        self._play_btn.add_css_class("circular")
        self._play_btn.connect("clicked", lambda *_: self._toggle_pause())
        controls.append(self._play_btn)

        back_btn = Gtk.Button(label="−10")
        back_btn.add_css_class("circular")
        back_btn.add_css_class("couch-osd-skip")
        back_btn.set_tooltip_text("Back 10 seconds")
        back_btn.connect("clicked", lambda *_: self._seek_relative(-10))
        controls.append(back_btn)

        forward_btn = Gtk.Button(label="+30")
        forward_btn.add_css_class("circular")
        forward_btn.add_css_class("couch-osd-skip")
        forward_btn.set_tooltip_text("Forward 30 seconds")
        forward_btn.connect("clicked", lambda *_: self._seek_relative(30))
        controls.append(forward_btn)

        self._audio_btn = Gtk.MenuButton(
            icon_name="audio-volume-high-symbolic",
        )
        self._audio_btn.add_css_class("circular")
        self._audio_btn.set_tooltip_text("Audio track")
        self._audio_popover = Gtk.Popover()
        self._audio_btn.set_popover(self._audio_popover)
        self._audio_btn.connect(
            "notify::active",
            lambda b, _p: self._populate_track_picker("audio") if b.get_active() else None,
        )
        controls.append(self._audio_btn)

        self._speed_btn = Gtk.MenuButton(label="1×")
        self._speed_btn.add_css_class("circular")
        self._speed_btn.set_tooltip_text("Playback speed")
        self._speed_popover = Gtk.Popover()
        self._speed_btn.set_popover(self._speed_popover)
        self._speed_btn.connect(
            "notify::active",
            lambda b, _p: self._populate_speed_picker() if b.get_active() else None,
        )
        controls.append(self._speed_btn)

        self._sleep_btn = Gtk.MenuButton(
            icon_name="alarm-symbolic",
        )
        self._sleep_btn.add_css_class("circular")
        self._sleep_btn.set_tooltip_text("Sleep timer")
        self._sleep_popover = Gtk.Popover()
        self._sleep_btn.set_popover(self._sleep_popover)
        self._sleep_btn.connect(
            "notify::active",
            lambda b, _p: self._populate_sleep_picker() if b.get_active() else None,
        )
        controls.append(self._sleep_btn)

        self._subs_btn = Gtk.MenuButton(
            icon_name="media-view-subtitles-symbolic",
        )
        self._subs_btn.add_css_class("circular")
        self._subs_btn.set_tooltip_text("Subtitles")
        self._subs_popover = Gtk.Popover()
        self._subs_btn.set_popover(self._subs_popover)
        self._subs_btn.connect(
            "notify::active",
            lambda b, _p: self._populate_subs_popover() if b.get_active() else None,
        )
        controls.append(self._subs_btn)

        exit_btn = Gtk.Button(icon_name="window-close-symbolic")
        exit_btn.add_css_class("circular")
        exit_btn.connect("clicked", lambda *_: self._exit())
        controls.append(exit_btn)

        # Transient volume indicator overlaid above the bar; only visible
        # for ~1.5s after a volume key press.
        self._volume_label = Gtk.Label()
        self._volume_label.add_css_class("couch-osd-volume")
        self._volume_label.set_visible(False)
        outer.append(self._volume_label)
        self._volume_timer: int = 0

        return outer

    def _show_osd(self) -> None:
        self._osd.set_visible(True)
        self._clock.set_visible(True)
        self._refresh_clock()
        if self._clock_timer == 0:
            self._clock_timer = GLib.timeout_add_seconds(
                30, self._refresh_clock,
            )
        if self._osd_timer:
            GLib.source_remove(self._osd_timer)
        self._osd_timer = GLib.timeout_add(
            self.OSD_TIMEOUT_MS, self._hide_osd,
        )

    def _hide_osd(self) -> bool:
        self._osd.set_visible(False)
        self._clock.set_visible(False)
        self._osd_timer = 0
        if self._clock_timer:
            GLib.source_remove(self._clock_timer)
            self._clock_timer = 0
        return False

    def _refresh_clock(self) -> bool:
        from datetime import datetime, timedelta
        now = datetime.now()
        text = now.strftime("%-I:%M %p")
        if self._duration:
            remaining = max(0.0, self._duration - self._position)
            ends_at = now + timedelta(seconds=remaining)
            text = f"{text} · ends {ends_at.strftime('%-I:%M %p')}"
        self._clock.set_label(text)
        return True

    # ------------------------------------------------------------------
    # mpv lifecycle
    # ------------------------------------------------------------------

    def _start(self) -> None:
        if self._stream is not None:
            return  # already started

        debug.log("playback: start for %s (provider=%s)",
                  self._item.title, self._item.provider_id)
        cfg = self._sources.config(self._item.provider_id)
        if cfg is None:
            debug.log("playback: no source config for %s", self._item.provider_id)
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
                debug.exception("playback: get_stream_url failed", exc),
                self._show_message(f"Couldn't start playback: {exc}"),
            ),
        )

    def _on_stream(self, stream: StreamInfo) -> None:
        debug.log("playback: got stream url=%s start_offset=%s",
                  stream.url, stream.start_offset)
        self._stream = stream
        if not self._init_mpv():
            return
        debug.log("playback: mpv ready, calling play()")
        # Set the resume offset BEFORE play() — mpv consumes `start`
        # as part of the file load, which is more reliable than a
        # post-play seek that races duration probing.
        if stream.start_offset:
            try:
                self._mpv["start"] = f"{stream.start_offset:.3f}"
            except Exception as exc:
                debug.exception("set mpv start failed", exc)
        try:
            self._mpv.play(stream.url)
            # Make sure we're not paused (defensive — focus handler
            # could have flipped pause before video-out came up).
            try:
                self._mpv.pause = False
            except Exception:
                pass
        except Exception as exc:
            debug.exception("mpv play failed", exc)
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
            debug.exception("python-mpv not available", exc)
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

        debug.log("playback: initializing mpv with opts=%r", opts)
        try:
            self._mpv = mpv.MPV(
                log_handler=self._on_mpv_log,
                loglevel="warn",
                **opts,
            )
        except Exception as exc:
            debug.exception("mpv init failed", exc)
            self._show_message(f"Couldn't start mpv: {exc}")
            return False
        debug.log("playback: mpv constructed")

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
        except Exception as exc:
            debug.exception("mpv end-file handler failed", exc)

        # Restore persisted volume + sub scale.
        saved_vol = db.get_setting("playback.volume")
        if saved_vol:
            try:
                self._mpv.volume = float(saved_vol)
            except Exception as exc:
                debug.exception("restore volume failed", exc)
        saved_sub = db.get_setting("playback.sub_scale")
        if saved_sub:
            try:
                self._mpv["sub-scale"] = float(saved_sub)
            except Exception as exc:
                debug.exception("restore sub scale failed", exc)
        saved_delay = db.get_setting("playback.sub_delay")
        if saved_delay:
            try:
                self._mpv["sub-delay"] = float(saved_delay)
            except Exception as exc:
                debug.exception("restore sub delay failed", exc)
        saved_speed = db.get_setting("playback.speed")
        if saved_speed:
            try:
                self._mpv.speed = float(saved_speed)
                self._speed_btn.set_label(f"{float(saved_speed):g}×")
            except Exception as exc:
                debug.exception("restore speed failed", exc)

        self._mpv.observe_property("time-pos", self._on_time_pos)
        self._mpv.observe_property("duration", self._on_duration)
        self._mpv.observe_property("pause", self._on_pause_changed)
        self._mpv.observe_property("eof-reached", self._on_eof)
        self._mpv.observe_property("video-out-params", self._on_video_out)

        self._show_osd()
        return True

    def _on_time_pos(self, _name, value) -> None:
        if value is None or self._scrubbing:
            return
        self._position = float(value)
        GLib.idle_add(self._update_position)
        GLib.idle_add(self._update_skip_intro)
        # First playback time event reliably means mpv is rolling,
        # which is more dependable than video-out-params on software
        # VOs that may not populate that struct.
        if self._loading.get_visible():
            GLib.idle_add(self._hide_loading)

    _INTRO_NAMES = ("intro", "opening", "theme", "openin", "previously on")
    _CREDIT_NAMES = ("credit", "end", "outro", "closing")

    def _update_skip_intro(self) -> bool:
        if not self._item.chapters:
            return False
        # Find the chapter the playhead is currently in.
        current_idx = -1
        for i, ch in enumerate(self._item.chapters):
            if ch["start_seconds"] <= self._position:
                current_idx = i
            else:
                break
        if current_idx < 0:
            self._skip_intro_btn.set_visible(False)
            return False
        ch = self._item.chapters[current_idx]
        name = (ch.get("name") or "").lower()
        is_intro = any(tag in name for tag in self._INTRO_NAMES)
        is_credit = any(tag in name for tag in self._CREDIT_NAMES)
        if is_intro and current_idx + 1 < len(self._item.chapters):
            self._skip_intro_target = float(
                self._item.chapters[current_idx + 1]["start_seconds"],
            )
            self._skip_intro_btn.set_label("Skip Intro")
            self._skip_intro_btn.set_visible(True)
            return False
        if is_credit:
            # End credits — let the user jump to the auto-play-next
            # flow early without waiting for actual EOF.
            self._skip_intro_target = None
            self._skip_intro_btn.set_label("Up Next")
            self._skip_intro_btn.set_visible(True)
            return False
        self._skip_intro_btn.set_visible(False)
        return False

    def _do_skip_intro(self) -> None:
        if self._mpv is None:
            return
        if self._skip_intro_target is not None:
            try:
                self._mpv.seek(self._skip_intro_target, "absolute")
            except Exception as exc:
                debug.exception("skip-intro seek failed", exc)
            self._skip_intro_btn.set_visible(False)
            return
        # Up-Next path: trigger the same flow as natural EOF.
        self._skip_intro_btn.set_visible(False)
        self._handle_eof()

    def _on_duration(self, _name, value) -> None:
        if value is None:
            return
        self._duration = float(value)
        GLib.idle_add(self._update_duration)

    def _on_duration_first(self, _name, value) -> None:
        if value and self._stream and self._stream.start_offset:
            try:
                self._mpv.seek(self._stream.start_offset, "absolute")
            except Exception as exc:
                debug.exception("seek to resume failed", exc)
        if self._mpv is not None:
            self._mpv.unobserve_property("duration", self._on_duration_first)

    def _on_pause_changed(self, _name, value) -> None:
        GLib.idle_add(self._refresh_play_icon, bool(value))

    def _on_eof(self, _name, value) -> None:
        if value:
            GLib.idle_add(self._handle_eof)

    def _on_mpv_log(self, level, prefix, text) -> None:
        debug.log("mpv[%s/%s]: %s", level, prefix, text.rstrip())
        # Codec / decoder failures don't always come back as
        # end-file=error; catch the fatal cplayer message that
        # signals "no decoders, giving up" and surface it.
        if level == "fatal" and "no video or audio streams" in text.lower():
            GLib.idle_add(
                self._on_load_failed,
                "No supported video or audio decoder.",
            )

    def _on_load_failed(self, detail: str) -> bool:
        msg = (
            f"Couldn't decode the stream.\n\n{detail}\n\n"
            "The host's FFmpeg may be missing H.264 / EAC3 / similar "
            "codecs. On Silverblue, swap ffmpeg-libs-free for full "
            "ffmpeg-libs from RPM Fusion, or install mozilla-openh264 "
            "for H.264 only."
        )
        self._show_message(msg)
        return False

    def _handle_eof(self) -> bool:
        # If this is an episode and the provider can find a next one,
        # offer auto-play with a cancellable countdown. Otherwise exit.
        if self._item.content_type is not ContentType.EPISODE:
            self._exit()
            return False
        # Respect the user's preference: when auto-play next is off,
        # exit to the previous screen rather than popping the overlay.
        if (db.get_setting("playback.autoplay_next") or "1") == "0":
            self._exit()
            return False
        cfg = self._sources.config(self._item.provider_id)
        if cfg is None:
            self._exit()
            return False
        provider = self._sources.provider(self._item.provider_id)
        creds = self._profiles.credentials_for(self._profile.id, cfg.id)

        async def _go():
            return await provider.get_next_episode(self._item, creds)

        async_loop.run_async(
            _go(),
            on_result=self._on_next_episode_ready,
            on_error=lambda *_: self._exit(),
        )
        return False

    def _on_next_episode_ready(self, next_item) -> None:
        if next_item is None:
            self._exit()
            return
        self._show_autoplay_overlay(next_item)

    def _show_autoplay_overlay(self, next_item: MediaItem) -> None:
        # Build the overlay lazily; small enough to construct each
        # time and keeps state cleaner than a hidden persistent widget.
        overlay = Adw.StatusPage(
            icon_name="media-playback-start-symbolic",
        )
        title_bits = []
        s = next_item.season_index
        e = next_item.episode_index
        if s is not None and e is not None:
            title_bits.append(f"S{s:02d}E{e:02d}")
        if next_item.title:
            title_bits.append(next_item.title)
        overlay.set_title("Up next: " + (" · ".join(title_bits) or "next episode"))
        overlay.set_description(f"Playing in {self.AUTOPLAY_COUNTDOWN_S}s")
        overlay.add_css_class("couch-autoplay-overlay")
        overlay.set_vexpand(True)

        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        actions.set_halign(Gtk.Align.CENTER)

        play_now = Gtk.Button(label="Play now")
        play_now.add_css_class("suggested-action")
        play_now.add_css_class("pill")
        play_now.connect("clicked",
                         lambda *_: self._fire_autoplay(next_item))
        actions.append(play_now)

        cancel = Gtk.Button(label="Cancel")
        cancel.add_css_class("pill")
        cancel.connect("clicked", lambda *_: self._cancel_autoplay())
        actions.append(cancel)
        overlay.set_child(actions)

        # Replace the video holder content with the overlay.
        child = self._video_holder.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self._video_holder.remove(child)
            child = nxt
        self._video_holder.append(overlay)
        self._loading.set_visible(False)
        self._osd.set_visible(False)

        self._autoplay_overlay = overlay
        self._autoplay_remaining = self.AUTOPLAY_COUNTDOWN_S
        self._autoplay_target = next_item
        self._autoplay_timer = GLib.timeout_add_seconds(
            1, self._autoplay_tick,
        )
        cancel.grab_focus()

    def _autoplay_tick(self) -> bool:
        self._autoplay_remaining -= 1
        if self._autoplay_remaining <= 0:
            self._autoplay_timer = 0
            self._fire_autoplay(self._autoplay_target)
            return False
        self._autoplay_overlay.set_description(
            f"Playing in {self._autoplay_remaining}s",
        )
        return True

    def _cancel_autoplay(self) -> None:
        if getattr(self, "_autoplay_timer", 0):
            GLib.source_remove(self._autoplay_timer)
            self._autoplay_timer = 0
        self._exit()

    def _fire_autoplay(self, next_item: MediaItem) -> None:
        if getattr(self, "_autoplay_timer", 0):
            GLib.source_remove(self._autoplay_timer)
            self._autoplay_timer = 0
        # Tear down current mpv before navigating; the new playback
        # page will spin up a fresh instance.
        if self._mpv is not None:
            try:
                self._mpv.terminate()
            except Exception as exc:
                debug.exception("autoplay teardown failed", exc)
            self._mpv = None
        self.emit("play-next", next_item)

    def _on_video_out(self, _name, value) -> None:
        if value:
            GLib.idle_add(self._hide_loading)

    def _hide_loading(self) -> bool:
        if self._loading.get_visible():
            self._loading.set_visible(False)
        return False

    def _refresh_play_icon(self, paused: bool) -> bool:
        icon = ("media-playback-start-symbolic"
                if paused else "media-playback-pause-symbolic")
        self._play_btn.set_icon_name(icon)
        return False

    def _update_duration(self) -> bool:
        self._time_total.set_text(_format_time(self._duration))
        return False

    def _update_position(self) -> bool:
        self._time_now.set_text(_format_time(self._position))
        if self._duration and self._duration > 0:
            self._scrubber.set_value(self._position / self._duration)
        if not self._progress_timer:
            self._progress_timer = GLib.timeout_add_seconds(
                10, self._maybe_report_progress,
            )
        return False

    # ------------------------------------------------------------------
    # control
    # ------------------------------------------------------------------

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
        except Exception as exc:
            debug.exception("focus pause toggle failed", exc)

    def _toggle_pause(self) -> None:
        if self._mpv is None:
            return
        try:
            self._mpv.pause = not self._mpv.pause
            now_paused = bool(self._mpv.pause)
        except Exception as exc:
            debug.exception("toggle pause failed", exc)
            now_paused = False
        # User-initiated pause; clear the auto flag so a focus change
        # doesn't unpause behind their back.
        self._auto_paused = False
        # Mirror state to Trakt.
        scrobble = trakt.scrobble_pause if now_paused else trakt.scrobble_start
        async_loop.run_async(
            scrobble(self._profile.id, self._item, self._progress_percent()),
            on_error=lambda *_: None,
        )
        self._show_osd()

    def _progress_percent(self) -> float:
        if self._duration and self._duration > 0:
            return 100.0 * (self._position / self._duration)
        return 0.0

    def _seek_relative(self, delta: float) -> None:
        if self._mpv is None:
            return
        try:
            self._mpv.seek(delta, "relative")
        except Exception as exc:
            debug.exception("seek failed", exc)
        self._show_osd()

    def _on_scrub(self, _scale, _scroll, value) -> bool:
        if not self._duration:
            return True
        self._scrubbing = True
        self._position = max(0.0, min(1.0, value)) * self._duration
        self._time_now.set_text(_format_time(self._position))

        def _commit():
            if self._mpv is not None:
                try:
                    self._mpv.seek(self._position, "absolute")
                except Exception as exc:
                    debug.exception("scrub commit failed", exc)
            self._scrubbing = False
            return False

        GLib.timeout_add(150, _commit)
        return True

    def _maybe_report_progress(self) -> bool:
        now = time.monotonic()
        if now - self._last_report < 9.5:
            return True
        self._last_report = now
        cfg = self._sources.config(self._item.provider_id)
        if cfg is None:
            return True
        provider = self._sources.provider(self._item.provider_id)
        creds = self._profiles.credentials_for(self._profile.id, cfg.id)
        completed = bool(self._duration and self._position >= 0.95 * self._duration)
        position = self._position

        async def _go():
            await provider.report_progress(self._item, position, creds,
                                           completed=completed)

        async_loop.run_async(_go())
        return True

    def _exit(self) -> None:
        if self._mpv is not None:
            # Final progress flush.
            self._maybe_report_progress()
            try:
                self._mpv.terminate()
            except Exception as exc:
                debug.exception("mpv terminate failed", exc)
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

    # ------------------------------------------------------------------
    # input
    # ------------------------------------------------------------------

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

    def _show_stream_info(self) -> None:
        if self._mpv is None:
            return
        # Pull a few interesting bits from mpv. Each access can fail
        # if mpv hasn't populated the property yet — degrade silently.
        def _safe(getter):
            try:
                return getter()
            except Exception:
                return None

        params = _safe(lambda: self._mpv["video-out-params"]) or {}
        w = params.get("w") if isinstance(params, dict) else None
        h = params.get("h") if isinstance(params, dict) else None
        v_codec = _safe(lambda: self._mpv["video-codec"])
        a_codec = _safe(lambda: self._mpv["audio-codec"])
        bitrate = _safe(lambda: self._mpv["video-bitrate"])
        file_size = _safe(lambda: self._mpv["file-size"])

        lines = []
        if w and h:
            lines.append(f"Resolution: {w}×{h}")
        if v_codec:
            lines.append(f"Video: {v_codec}")
        if a_codec:
            lines.append(f"Audio: {a_codec}")
        if bitrate:
            lines.append(f"Bitrate: {int(bitrate / 1000):,} kbps")
        if file_size:
            lines.append(f"File size: {file_size / 1024 / 1024:.0f} MB")
        if not lines:
            lines.append("No stream info yet")

        self._toast_volume("\n".join(lines))

    # ------------------------------------------------------------------
    # volume + tracks
    # ------------------------------------------------------------------

    def _adjust_volume(self, delta: int) -> None:
        if self._mpv is None:
            return
        try:
            current = float(self._mpv.volume or 100)
        except Exception:
            current = 100.0
        new_vol = max(0.0, min(150.0, current + delta))
        try:
            self._mpv.volume = new_vol
        except Exception as exc:
            debug.exception("set volume failed", exc)
            return
        db.set_setting("playback.volume", str(new_vol))
        self._show_volume(int(new_vol))

    def _toggle_mute(self) -> None:
        if self._mpv is None:
            return
        try:
            self._mpv.mute = not self._mpv.mute
            self._show_volume(0 if self._mpv.mute else int(self._mpv.volume or 100))
        except Exception as exc:
            debug.exception("toggle mute failed", exc)

    def _show_volume(self, value: int) -> None:
        self._volume_label.set_label(f"Volume: {value}%")
        self._volume_label.set_visible(True)
        if self._volume_timer:
            GLib.source_remove(self._volume_timer)

        def _hide():
            self._volume_label.set_visible(False)
            self._volume_timer = 0
            return False

        self._volume_timer = GLib.timeout_add(1500, _hide)
        self._show_osd()

    def _populate_subs_popover(self) -> None:
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)

        # Reuse the regular track picker for the track list.
        listbox = Gtk.ListBox()
        listbox.add_css_class("couch-track-picker")
        listbox.set_selection_mode(Gtk.SelectionMode.NONE)
        self._fill_track_list(listbox, "sub")
        outer.append(listbox)

        # Plus a subtitle-size slider at the bottom.
        sep = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL,
                            margin_top=4, margin_bottom=4)
        outer.append(sep)
        scale_label = Gtk.Label(label="Subtitle size", xalign=0.0,
                                margin_start=14, margin_end=14,
                                margin_top=6)
        scale_label.add_css_class("dim-label")
        outer.append(scale_label)

        scale = Gtk.Scale.new_with_range(
            Gtk.Orientation.HORIZONTAL, 0.5, 2.5, 0.05,
        )
        scale.set_margin_start(14)
        scale.set_margin_end(14)
        scale.set_margin_bottom(6)
        scale.set_size_request(220, -1)
        for v, label in [(0.75, "S"), (1.0, "M"), (1.5, "L"), (2.0, "XL")]:
            scale.add_mark(v, Gtk.PositionType.BOTTOM, label)
        try:
            current = float((self._mpv and self._mpv["sub-scale"]) or 1.0)
        except Exception:
            current = 1.0
        scale.set_value(current)
        scale.connect("value-changed", self._on_sub_scale_changed)
        outer.append(scale)

        # Subtitle delay slider — −5s to +5s, useful when subs are
        # nudged off the audio. Center mark at 0 for snap-to.
        delay_label = Gtk.Label(label="Subtitle delay (seconds)",
                                xalign=0.0,
                                margin_start=14, margin_end=14, margin_top=6)
        delay_label.add_css_class("dim-label")
        outer.append(delay_label)

        delay = Gtk.Scale.new_with_range(
            Gtk.Orientation.HORIZONTAL, -5.0, 5.0, 0.1,
        )
        delay.set_margin_start(14)
        delay.set_margin_end(14)
        delay.set_margin_bottom(8)
        delay.set_size_request(220, -1)
        for v, label in [(-3.0, "−3"), (0.0, "0"), (3.0, "+3")]:
            delay.add_mark(v, Gtk.PositionType.BOTTOM, label)
        try:
            current_d = float((self._mpv and self._mpv["sub-delay"]) or 0.0)
        except Exception:
            current_d = 0.0
        delay.set_value(current_d)
        delay.connect("value-changed", self._on_sub_delay_changed)
        outer.append(delay)

        self._subs_popover.set_child(outer)

    def _on_sub_delay_changed(self, scale: Gtk.Scale) -> None:
        if self._mpv is None:
            return
        value = scale.get_value()
        try:
            self._mpv["sub-delay"] = value
        except Exception as exc:
            debug.exception("set sub-delay failed", exc)
            return
        db.set_setting("playback.sub_delay", str(value))

    def _on_sub_scale_changed(self, scale: Gtk.Scale) -> None:
        if self._mpv is None:
            return
        value = scale.get_value()
        try:
            self._mpv["sub-scale"] = value
        except Exception as exc:
            debug.exception("set sub-scale failed", exc)
            return
        db.set_setting("playback.sub_scale", str(value))

    def _fill_track_list(self, listbox: Gtk.ListBox, kind: str) -> None:
        if self._mpv is None:
            row = Gtk.ListBoxRow()
            row.set_child(Gtk.Label(label="No tracks", margin_top=12,
                                    margin_bottom=12, margin_start=18,
                                    margin_end=18))
            row.set_activatable(False)
            listbox.append(row)
            return
        try:
            tracks = list(self._mpv.track_list or [])
        except Exception as exc:
            debug.exception("read track-list failed", exc)
            tracks = []
        if kind == "sub":
            self._append_track_row(listbox, "Off", -1, kind, selected=False)
        for t in tracks:
            if t.get("type") != kind:
                continue
            label_parts: list[str] = []
            if t.get("title"):
                label_parts.append(str(t["title"]))
            if t.get("lang"):
                label_parts.append(f"({t['lang']})")
            if not label_parts:
                label_parts.append(f"Track {t.get('id', '?')}")
            self._append_track_row(
                listbox, " ".join(label_parts), int(t.get("id", 0)),
                kind, selected=bool(t.get("selected")),
            )

    def _populate_track_picker(self, kind: str) -> None:
        """``kind`` is 'audio' or 'sub'."""
        popover = self._audio_popover if kind == "audio" else self._subs_popover
        listbox = Gtk.ListBox()
        listbox.add_css_class("couch-track-picker")
        listbox.set_selection_mode(Gtk.SelectionMode.NONE)

        if self._mpv is None:
            row = Gtk.ListBoxRow()
            row.set_child(Gtk.Label(label="No tracks", margin_top=12,
                                    margin_bottom=12, margin_start=18,
                                    margin_end=18))
            row.set_activatable(False)
            listbox.append(row)
            popover.set_child(listbox)
            return

        try:
            tracks = list(self._mpv.track_list or [])
        except Exception as exc:
            debug.exception("read track-list failed", exc)
            tracks = []

        # "Off" row for subtitles.
        if kind == "sub":
            self._append_track_row(listbox, "Off", -1, kind, selected=False)

        for t in tracks:
            if t.get("type") != kind:
                continue
            label_parts: list[str] = []
            if t.get("title"):
                label_parts.append(str(t["title"]))
            if t.get("lang"):
                label_parts.append(f"({t['lang']})")
            if not label_parts:
                label_parts.append(f"Track {t.get('id', '?')}")
            self._append_track_row(
                listbox, " ".join(label_parts), int(t.get("id", 0)),
                kind, selected=bool(t.get("selected")),
            )

        popover.set_child(listbox)

    def _append_track_row(self, listbox: Gtk.ListBox, label: str,
                          track_id: int, kind: str, *,
                          selected: bool) -> None:
        row = Gtk.ListBoxRow()
        row.add_css_class("couch-track-row")
        prefix = "● " if selected else "   "
        lbl = Gtk.Label(label=f"{prefix}{label}", xalign=0.0,
                        margin_top=10, margin_bottom=10,
                        margin_start=14, margin_end=14)
        row.set_child(lbl)

        def _activate():
            self._select_track(kind, track_id)

        click = Gtk.GestureClick()
        click.connect("released", lambda *_: _activate())
        row.add_controller(click)
        listbox.append(row)

    _SPEED_PRESETS = (0.5, 0.75, 1.0, 1.25, 1.5, 2.0)

    def _populate_speed_picker(self) -> None:
        listbox = Gtk.ListBox()
        listbox.add_css_class("couch-track-picker")
        listbox.set_selection_mode(Gtk.SelectionMode.NONE)
        try:
            current = float((self._mpv and self._mpv["speed"]) or 1.0)
        except Exception:
            current = 1.0
        for s in self._SPEED_PRESETS:
            row = Gtk.ListBoxRow()
            row.add_css_class("couch-track-row")
            label = f"● {s:g}×" if abs(s - current) < 0.01 else f"   {s:g}×"
            row.set_child(Gtk.Label(label=label, xalign=0.0,
                                    margin_top=10, margin_bottom=10,
                                    margin_start=14, margin_end=14))
            click = Gtk.GestureClick()
            click.connect("released", lambda *_, v=s: self._set_speed(v))
            row.add_controller(click)
            listbox.append(row)
        self._speed_popover.set_child(listbox)

    def _set_speed(self, value: float) -> None:
        if self._mpv is None:
            return
        try:
            self._mpv.speed = value
        except Exception as exc:
            debug.exception("set speed failed", exc)
            return
        db.set_setting("playback.speed", str(value))
        self._speed_btn.set_label(f"{value:g}×")
        self._speed_popover.popdown()

    def _populate_sleep_picker(self) -> None:
        listbox = Gtk.ListBox()
        listbox.add_css_class("couch-track-picker")
        listbox.set_selection_mode(Gtk.SelectionMode.NONE)

        if self._sleep_timer:
            self._append_sleep_row(listbox, "Cancel sleep timer", 0)
        for label, minutes in [
            ("End of episode/movie", -1),
            ("15 minutes", 15),
            ("30 minutes", 30),
            ("60 minutes", 60),
            ("90 minutes", 90),
        ]:
            self._append_sleep_row(listbox, label, minutes)

        self._sleep_popover.set_child(listbox)

    def _append_sleep_row(self, listbox: Gtk.ListBox, label: str,
                          minutes: int) -> None:
        row = Gtk.ListBoxRow()
        row.add_css_class("couch-track-row")
        lbl = Gtk.Label(label=label, xalign=0.0,
                        margin_top=10, margin_bottom=10,
                        margin_start=14, margin_end=14)
        row.set_child(lbl)
        click = Gtk.GestureClick()
        click.connect("released", lambda *_: self._set_sleep(minutes))
        row.add_controller(click)
        listbox.append(row)

    def _set_sleep(self, minutes: int) -> None:
        if self._sleep_timer:
            GLib.source_remove(self._sleep_timer)
            self._sleep_timer = 0
            self._sleep_at_monotonic = None
        if minutes == 0:
            self._toast_volume("Sleep timer cancelled")
            self._sleep_popover.popdown()
            return
        if minutes == -1:
            # End of file: handled by _on_eof natively, just nudge user.
            self._toast_volume("Sleep at end of program")
            self._sleep_popover.popdown()
            return
        self._sleep_at_monotonic = time.monotonic() + minutes * 60
        self._sleep_timer = GLib.timeout_add_seconds(
            minutes * 60, self._on_sleep_fired,
        )
        self._toast_volume(f"Sleep in {minutes} min")
        self._sleep_popover.popdown()

    def _on_sleep_fired(self) -> bool:
        self._sleep_timer = 0
        self._exit()
        return False

    def _toast_volume(self, msg: str) -> None:
        # Reuse the volume label as a generic transient toast.
        self._volume_label.set_label(msg)
        self._volume_label.set_visible(True)
        if self._volume_timer:
            GLib.source_remove(self._volume_timer)

        def _hide():
            self._volume_label.set_visible(False)
            self._volume_timer = 0
            return False

        self._volume_timer = GLib.timeout_add(2000, _hide)
        self._show_osd()

    def _select_track(self, kind: str, track_id: int) -> None:
        if self._mpv is None:
            return
        prop = "aid" if kind == "audio" else "sid"
        try:
            if track_id < 0:
                self._mpv[prop] = "no"
            else:
                self._mpv[prop] = str(track_id)
        except Exception as exc:
            debug.exception("set track failed", exc)
        # Close popover.
        popover = self._audio_popover if kind == "audio" else self._subs_popover
        popover.popdown()
