"""MPVMixin — mpv property observers + skip-intro affordance.

Mixed into PlaybackPage. The host's `_init_mpv` registers
`observe_property` on time-pos / duration / pause / eof-reached /
video-out-params; this mixin holds the handlers and the small
helpers they idle_add back to.
"""

import logging

from gi.repository import GLib

from ._formatting import _format_time

log = logging.getLogger(__name__)


class MPVMixin:
    _INTRO_NAMES = ("intro", "opening", "theme", "openin", "previously on")
    _CREDIT_NAMES = ("credit", "end", "outro", "closing")

    # ── property observers ──
    def _on_time_pos(self, _name, value) -> None:
        if value is None or self._scrubbing:
            return
        self._position = float(value)
        self._has_played = True
        GLib.idle_add(self._update_position)
        GLib.idle_add(self._update_skip_intro)
        # First playback time event reliably means mpv is rolling,
        # which is more dependable than video-out-params on software
        # VOs that may not populate that struct.
        if self._loading.get_visible():
            GLib.idle_add(self._hide_loading)

    def _on_duration(self, _name, value) -> None:
        if value is None:
            return
        self._duration = float(value)
        GLib.idle_add(self._update_duration)

    def _on_duration_first(self, _name, value) -> None:
        if value and self._stream and self._stream.start_offset:
            try:
                self._mpv.seek(self._stream.start_offset, "absolute")
            except Exception:
                log.exception("seek to resume failed")
        if self._mpv is not None:
            self._mpv.unobserve_property("duration", self._on_duration_first)

    def _on_pause_changed(self, _name, value) -> None:
        GLib.idle_add(self._refresh_play_icon, bool(value))

    def _on_eof(self, _name, value) -> None:
        if value:
            GLib.idle_add(self._handle_eof)

    def _on_mpv_log(self, level, prefix, text) -> None:
        log.debug("mpv[%s/%s]: %s", level, prefix, text.rstrip())
        # Codec / decoder failures don't always come back as
        # end-file=error; catch the fatal cplayer message that
        # signals "no decoders, giving up" and surface it.
        if level == "fatal" and "no video or audio streams" in text.lower():
            GLib.idle_add(
                self._on_load_failed,
                "No supported video or audio decoder.",
                True,
            )

    def _on_end_file(self, event) -> None:
        """mpv finished with the file; only failures matter here (a
        natural end arrives through ``eof-reached``)."""
        data = event.data
        if data is None or data.reason != data.ERROR:
            return
        from mpv import ErrorCode  # already loaded: it called us
        GLib.idle_add(self._on_load_failed,
                      ErrorCode.human_readable(data.error), False)

    def _on_load_failed(self, detail: str, missing_codec: bool) -> bool:
        # A decoder failure is reported twice (log line, then
        # end-file); keep the first, more specific message.
        if self._closed or self._load_failed:
            return False
        self._load_failed = True
        if missing_codec:
            msg = (
                f"Couldn't decode the stream.\n\n{detail}\n\n"
                "The host's FFmpeg may be missing H.264 / EAC3 / similar "
                "codecs. On Silverblue, swap ffmpeg-libs-free for full "
                "ffmpeg-libs from RPM Fusion, or install mozilla-openh264 "
                "for H.264 only."
            )
        else:
            msg = (
                "Couldn't play this stream. The source may be offline or "
                f"the file unreadable.\n\n{detail}"
            )
        self._show_message(msg)
        return False

    def _on_video_out(self, _name, value) -> None:
        if value:
            GLib.idle_add(self._hide_loading)

    # ── small UI updates fired from the observers ──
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
        if self._closed:
            return False  # queued by mpv's thread before teardown
        self._time_now.set_text(_format_time(self._position))
        if self._duration and self._duration > 0:
            self._scrubber.set_value(self._position / self._duration)
        if not self._progress_timer:
            self._progress_timer = GLib.timeout_add_seconds(
                10, self._maybe_report_progress,
            )
        return False

    # ── Skip intro / Up Next button ──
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
            except Exception:
                log.exception("skip-intro seek failed")
            self._skip_intro_btn.set_visible(False)
            return
        # Up-Next path: trigger the same flow as natural EOF.
        self._skip_intro_btn.set_visible(False)
        self._handle_eof()
