"""ControlsMixin — pause / seek / scrub, volume + mute, progress
reporting, transient volume / message toast.

Mixed into PlaybackPage. Every method poking `self._mpv` defends
against `None` so commands fired before the player is ready don't
crash the UI.
"""

import logging
import time

from gi.repository import GLib

from ... import async_loop, db, trakt
from ._formatting import _format_time

log = logging.getLogger(__name__)


class ControlsMixin:
    def _toggle_pause(self) -> None:
        if self._mpv is None:
            return
        try:
            self._mpv.pause = not self._mpv.pause
            now_paused = bool(self._mpv.pause)
        except Exception:
            log.exception("toggle pause failed")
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
        except Exception:
            log.exception("seek failed")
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
                except Exception:
                    log.exception("scrub commit failed")
            self._scrubbing = False
            return False

        GLib.timeout_add(150, _commit)
        return True

    def _maybe_report_progress(self) -> bool:
        now = time.monotonic()
        if now - self._last_report >= 9.5:
            self._last_report = now
            self._report_progress()
        return True

    def _report_progress(self, on_done=None) -> bool:
        """Send the current position to the provider.

        ``on_done`` (zero-arg) runs on the GTK loop once the provider
        has answered or failed. Returns False when there is nothing to
        send, in which case ``on_done`` is not called.
        """
        # Until mpv reports a position, ours is a meaningless 0 —
        # sending it would erase the server's real resume point.
        if not self._has_played:
            return False
        cfg = self._sources.config(self._item.provider_id)
        if cfg is None:
            return False
        provider = self._sources.provider(self._item.provider_id)
        creds = self._profiles.credentials_for(self._profile.id, cfg.id)
        completed = bool(self._duration and self._position >= 0.95 * self._duration)
        position = self._position

        async def _go():
            await provider.report_progress(self._item, position, creds,
                                           completed=completed)

        def _done(_result) -> None:
            if on_done is not None:
                on_done()

        async_loop.run_async(_go(), on_result=_done, on_error=_done)
        return True

    def _store_progress_on_item(self) -> None:
        """Keep the shared MediaItem current, so the page underneath
        offers to resume from here and not from where we started."""
        if not self._has_played:
            return
        if self._duration and self._position >= 0.95 * self._duration:
            self._item.progress_seconds = None
            self._item.progress_fraction = 1.0
            return
        self._item.progress_seconds = self._position
        if self._duration:
            self._item.progress_fraction = self._position / self._duration

    # ── Volume ──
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
        except Exception:
            log.exception("set volume failed")
            return
        db.set_setting("playback.volume", str(new_vol))
        self._show_volume(int(new_vol))

    def _toggle_mute(self) -> None:
        if self._mpv is None:
            return
        try:
            self._mpv.mute = not self._mpv.mute
            self._show_volume(0 if self._mpv.mute else int(self._mpv.volume or 100))
        except Exception:
            log.exception("toggle mute failed")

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
