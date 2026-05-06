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

from .. import async_loop, debug, input as input_
from ..models import MediaItem, StreamInfo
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
    }

    OSD_TIMEOUT_MS = 3500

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

        self._osd = self._build_osd()
        overlay.add_overlay(self._osd)

        # Mouse-motion / key-press wakes the OSD.
        motion = Gtk.EventControllerMotion()
        motion.connect("motion", lambda *_: self._show_osd())
        overlay.add_controller(motion)

        input_.attach(self, self._on_action)

        # Kick off stream resolution + mpv embed once we're realized.
        self.connect("showing", lambda *_: self._start())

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

        back_btn = Gtk.Button(icon_name="media-seek-backward-symbolic")
        back_btn.add_css_class("circular")
        back_btn.connect("clicked", lambda *_: self._seek_relative(-10))
        controls.append(back_btn)

        forward_btn = Gtk.Button(icon_name="media-seek-forward-symbolic")
        forward_btn.add_css_class("circular")
        forward_btn.connect("clicked", lambda *_: self._seek_relative(30))
        controls.append(forward_btn)

        exit_btn = Gtk.Button(icon_name="window-close-symbolic")
        exit_btn.add_css_class("circular")
        exit_btn.connect("clicked", lambda *_: self._exit())
        controls.append(exit_btn)

        return outer

    def _show_osd(self) -> None:
        self._osd.set_visible(True)
        if self._osd_timer:
            GLib.source_remove(self._osd_timer)
        self._osd_timer = GLib.timeout_add(
            self.OSD_TIMEOUT_MS, self._hide_osd,
        )

    def _hide_osd(self) -> bool:
        self._osd.set_visible(False)
        self._osd_timer = 0
        return False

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
        try:
            self._mpv.play(stream.url)
            if stream.start_offset:
                # Seek lazily once mpv knows the duration.
                self._mpv.observe_property("duration", self._on_duration_first)
        except Exception as exc:
            debug.exception("mpv play failed", exc)
            self._show_message(f"Playback error: {exc}")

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

        debug.log("playback: initializing mpv with opts=%r", opts)
        try:
            self._mpv = mpv.MPV(**opts)
        except Exception as exc:
            debug.exception("mpv init failed", exc)
            self._show_message(f"Couldn't start mpv: {exc}")
            return False
        debug.log("playback: mpv constructed")

        self._mpv.observe_property("time-pos", self._on_time_pos)
        self._mpv.observe_property("duration", self._on_duration)
        self._mpv.observe_property("pause", self._on_pause_changed)
        self._mpv.observe_property("eof-reached", self._on_eof)

        self._show_osd()
        return True

    def _on_time_pos(self, _name, value) -> None:
        if value is None or self._scrubbing:
            return
        self._position = float(value)
        GLib.idle_add(self._update_position)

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
            GLib.idle_add(self._exit)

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

    def _toggle_pause(self) -> None:
        if self._mpv is None:
            return
        try:
            self._mpv.pause = not self._mpv.pause
        except Exception as exc:
            debug.exception("toggle pause failed", exc)
        self._show_osd()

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
        self.emit("exit-playback")

    def _show_message(self, message: str) -> None:
        # Empty the video holder, drop a nice big message in the middle.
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
        if action is input_.Action.BACK:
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
        return False
