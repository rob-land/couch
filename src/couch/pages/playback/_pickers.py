"""PickersMixin — subtitle / audio-track / speed / sleep-timer
choices plus the stream-info toast.

Mixed into PlaybackPage. The popovers themselves live on the OSD
(created in `_build_osd`) and ask this mixin for their rows each time
they open.
"""

import logging
import time

from gi.repository import GLib, Gtk

from ... import db
from ...widgets.choice_popover import Choice

log = logging.getLogger(__name__)


class PickersMixin:
    _SPEED_PRESETS = (0.5, 0.75, 1.0, 1.25, 1.5, 2.0)

    def _show_stream_info(self) -> None:
        if self._mpv is None:
            return
        # Pull a few interesting bits from mpv. Each access can fail
        # if mpv hasn't populated the property yet — degrade silently.
        # (Attributes, not mpv["…"]: indexing reads options, and these
        # aren't options.)
        def _safe(getter):
            try:
                return getter()
            except Exception:
                return None

        params = _safe(lambda: self._mpv.video_out_params) or {}
        w = params.get("w") if isinstance(params, dict) else None
        h = params.get("h") if isinstance(params, dict) else None
        v_codec = _safe(lambda: self._mpv.video_codec)
        a_codec = _safe(lambda: self._mpv.audio_codec)
        bitrate = _safe(lambda: self._mpv.video_bitrate)
        file_size = _safe(lambda: self._mpv.file_size)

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

    # ── Subtitle popover ──
    def _build_sub_sliders(self) -> tuple[Gtk.Widget, list[Gtk.Widget]]:
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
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
        return outer, [scale, delay]

    def _on_sub_delay_changed(self, scale: Gtk.Scale) -> None:
        if self._mpv is None:
            return
        value = scale.get_value()
        try:
            self._mpv["sub-delay"] = value
        except Exception:
            log.exception("set sub-delay failed")
            return
        db.set_setting("playback.sub_delay", str(value))

    def _on_sub_scale_changed(self, scale: Gtk.Scale) -> None:
        if self._mpv is None:
            return
        value = scale.get_value()
        try:
            self._mpv["sub-scale"] = value
        except Exception:
            log.exception("set sub-scale failed")
            return
        db.set_setting("playback.sub_scale", str(value))

    # ── Track picker (audio + sub) ──
    def _track_choices(self, kind: str) -> list[Choice]:
        """``kind`` is 'audio' or 'sub'."""
        tracks = []
        if self._mpv is not None:
            try:
                tracks = [t for t in self._mpv.track_list or []
                          if t.get("type") == kind]
            except Exception:
                log.exception("read track-list failed")
        if not tracks:
            return [Choice("No tracks", None)]

        def _choice(label: str, track_id: int, selected: bool) -> Choice:
            return Choice(label, lambda: self._select_track(kind, track_id),
                          selected)

        choices = []
        if kind == "sub":
            choices.append(_choice(
                "Off", -1, not any(t.get("selected") for t in tracks)))
        for t in tracks:
            parts = []
            if t.get("title"):
                parts.append(str(t["title"]))
            if t.get("lang"):
                parts.append(f"({t['lang']})")
            label = " ".join(parts) or f"Track {t.get('id', '?')}"
            choices.append(_choice(label, int(t.get("id", 0)),
                                   bool(t.get("selected"))))
        return choices

    def _select_track(self, kind: str, track_id: int) -> None:
        if self._mpv is None:
            return
        prop = "aid" if kind == "audio" else "sid"
        try:
            if track_id < 0:
                self._mpv[prop] = "no"
            else:
                self._mpv[prop] = str(track_id)
        except Exception:
            log.exception("set track failed")

    # ── Speed picker ──
    def _speed_choices(self) -> list[Choice]:
        try:
            current = float((self._mpv and self._mpv["speed"]) or 1.0)
        except Exception:
            current = 1.0
        return [
            Choice(f"{s:g}×", lambda s=s: self._set_speed(s),
                   abs(s - current) < 0.01)
            for s in self._SPEED_PRESETS
        ]

    def _set_speed(self, value: float) -> None:
        if self._mpv is None:
            return
        try:
            self._mpv.speed = value
        except Exception:
            log.exception("set speed failed")
            return
        db.set_setting("playback.speed", str(value))
        self._speed_btn.set_label(f"{value:g}×")

    # ── Sleep picker ──
    def _sleep_choices(self) -> list[Choice]:
        options = [("End of episode/movie", -1), ("15 minutes", 15),
                   ("30 minutes", 30), ("60 minutes", 60),
                   ("90 minutes", 90)]
        if self._sleep_timer or self._sleep_at_end:
            options.insert(0, ("Cancel sleep timer", 0))
        return [Choice(label, lambda m=minutes: self._set_sleep(m))
                for label, minutes in options]

    def _set_sleep(self, minutes: int) -> None:
        if self._sleep_timer:
            GLib.source_remove(self._sleep_timer)
            self._sleep_timer = 0
        self._sleep_at_monotonic = None
        self._sleep_at_end = False
        if minutes == 0:
            self._toast_volume("Sleep timer cancelled")
            return
        if minutes == -1:
            self._sleep_at_end = True  # honoured by _handle_eof
            self._toast_volume("Sleep at end of program")
            return
        self._arm_sleep(time.monotonic() + minutes * 60)
        self._toast_volume(f"Sleep in {minutes} min")

    def _arm_sleep(self, deadline: float) -> None:
        """Sleep at ``deadline`` (monotonic). Also used to carry a
        running timer over to the next auto-played episode."""
        self._sleep_at_monotonic = deadline
        self._sleep_timer = GLib.timeout_add_seconds(
            max(1, round(deadline - time.monotonic())), self._on_sleep_fired,
        )

    def _on_sleep_fired(self) -> bool:
        self._sleep_timer = 0
        self._exit()
        return False
