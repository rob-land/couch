"""PickersMixin — subtitle / audio-track / speed / sleep-timer
popovers plus the stream-info toast.

Mixed into PlaybackPage. The popover widgets themselves live on the
OSD (created in `_build_osd`); this mixin populates them lazily the
first time the user opens each one.
"""

import logging
import time

from gi.repository import GLib, Gtk

from ... import db

log = logging.getLogger(__name__)


class PickersMixin:
    _SPEED_PRESETS = (0.5, 0.75, 1.0, 1.25, 1.5, 2.0)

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

    # ── Subtitle popover ──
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
        except Exception:
            log.exception("read track-list failed")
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
        except Exception:
            log.exception("read track-list failed")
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
        # Close popover.
        popover = self._audio_popover if kind == "audio" else self._subs_popover
        popover.popdown()

    # ── Speed picker ──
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
        except Exception:
            log.exception("set speed failed")
            return
        db.set_setting("playback.speed", str(value))
        self._speed_btn.set_label(f"{value:g}×")
        self._speed_popover.popdown()

    # ── Sleep picker ──
    def _populate_sleep_picker(self) -> None:
        listbox = Gtk.ListBox()
        listbox.add_css_class("couch-track-picker")
        listbox.set_selection_mode(Gtk.SelectionMode.NONE)

        if self._sleep_timer or self._sleep_at_end:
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
        self._sleep_at_end = False
        if minutes == 0:
            self._toast_volume("Sleep timer cancelled")
            self._sleep_popover.popdown()
            return
        if minutes == -1:
            self._sleep_at_end = True  # honoured by _handle_eof
            self._toast_volume("Sleep at end of program")
            self._sleep_popover.popdown()
            return
        self._arm_sleep(time.monotonic() + minutes * 60)
        self._toast_volume(f"Sleep in {minutes} min")
        self._sleep_popover.popdown()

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
