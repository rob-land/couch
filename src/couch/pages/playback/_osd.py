"""OSDMixin — the on-screen-display: title, scrubber, controls, clock,
volume toast.

Mixed into PlaybackPage. The OSD is built lazily by `_build_osd` and
shown/hidden via timers; the clock label tucked in the corner shows
the wall time and a projected "ends-at" stamp derived from
playback duration.
"""

from datetime import datetime, timedelta

from gi.repository import GLib, Gtk

from ...widgets.choice_popover import ChoicePopover


class OSDMixin:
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
        # Mouse only: Left/Right already seek while watching.
        self._scrubber.set_focusable(False)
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
        self._controls = controls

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
        audio_popover = ChoicePopover(
            self._audio_btn, lambda: self._track_choices("audio"))
        controls.append(self._audio_btn)

        self._speed_btn = Gtk.MenuButton(label="1×")
        self._speed_btn.add_css_class("circular")
        self._speed_btn.set_tooltip_text("Playback speed")
        speed_popover = ChoicePopover(self._speed_btn, self._speed_choices)
        controls.append(self._speed_btn)

        self._sleep_btn = Gtk.MenuButton(
            icon_name="alarm-symbolic",
        )
        self._sleep_btn.add_css_class("circular")
        self._sleep_btn.set_tooltip_text("Sleep timer")
        sleep_popover = ChoicePopover(self._sleep_btn, self._sleep_choices)
        controls.append(self._sleep_btn)

        self._subs_btn = Gtk.MenuButton(
            icon_name="media-view-subtitles-symbolic",
        )
        self._subs_btn.add_css_class("circular")
        self._subs_btn.set_tooltip_text("Subtitles")
        subs_popover = ChoicePopover(
            self._subs_btn, lambda: self._track_choices("sub"),
            extra=self._build_sub_sliders)
        controls.append(self._subs_btn)

        exit_btn = Gtk.Button(icon_name="window-close-symbolic")
        exit_btn.add_css_class("circular")
        exit_btn.connect("clicked", lambda *_: self._exit())
        controls.append(exit_btn)

        self._popovers = (audio_popover, speed_popover, sleep_popover,
                          subs_popover)
        for popover in self._popovers:
            popover.connect("closed", lambda *_: self._show_osd())

        # Transient volume indicator overlaid above the bar; only visible
        # for ~1.5s after a volume key press.
        self._volume_label = Gtk.Label()
        self._volume_label.add_css_class("couch-osd-volume")
        self._volume_label.set_visible(False)
        outer.append(self._volume_label)
        self._volume_timer: int = 0

        return outer

    # ── Remote focus ──
    # While watching, focus rests on the video and Left/Right seek.
    # Down moves it onto the control buttons, where Left/Right walk
    # along them; Up, Back or the OSD timing out returns it.

    def _in_controls(self) -> bool:
        root = self.get_root()
        focus = root.get_focus() if root is not None else None
        return focus is not None and focus.is_ancestor(self._osd)

    def _enter_controls(self) -> None:
        self._show_osd()
        self._play_btn.grab_focus()

    def _leave_controls(self) -> None:
        for popover in self._popovers:
            popover.popdown()
        self._focus_rest.grab_focus()

    def _open_popover(self) -> ChoicePopover | None:
        return next((p for p in self._popovers if p.get_visible()), None)

    def _show_osd(self) -> None:
        if self._closed:
            return      # a popover closing as the page goes away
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
        if self._open_popover() is not None:
            return True     # still choosing; look again next time
        if self._in_controls():
            self._leave_controls()
        self._osd.set_visible(False)
        self._clock.set_visible(False)
        self._osd_timer = 0
        if self._clock_timer:
            GLib.source_remove(self._clock_timer)
            self._clock_timer = 0
        return False

    def _refresh_clock(self) -> bool:
        now = datetime.now()
        text = now.strftime("%-I:%M %p")
        if self._duration:
            remaining = max(0.0, self._duration - self._position)
            ends_at = now + timedelta(seconds=remaining)
            text = f"{text} · ends {ends_at.strftime('%-I:%M %p')}"
        self._clock.set_label(text)
        return True
