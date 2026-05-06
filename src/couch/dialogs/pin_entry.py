"""On-screen 4-digit PIN keypad.

D-pad navigable, OK to enter digits. Three wrong attempts => 60 second
cooldown surfaced via ``ProfileManager.cooldown_remaining``.
"""

from __future__ import annotations

from typing import Callable

from gi.repository import Adw, GLib, GObject, Gtk

from ..profile import Profile, ProfileManager


class PinEntryDialog(Adw.Dialog):
    __gtype_name__ = "CouchPinEntryDialog"

    __gsignals__ = {
        "verified":  (GObject.SignalFlags.RUN_FIRST, None, ()),
        "cancelled": (GObject.SignalFlags.RUN_FIRST, None, ()),
    }

    def __init__(self, profiles: ProfileManager, profile: Profile) -> None:
        super().__init__()
        self._profiles = profiles
        self._profile = profile
        self._pin: list[str] = []
        self._cooldown_source: int = 0

        self.set_title(f"PIN for {profile.name}")
        self.set_content_width(420)
        self.set_content_height(640)

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,
                        margin_top=24, margin_bottom=24,
                        margin_start=24, margin_end=24,
                        spacing=12)
        outer.set_halign(Gtk.Align.CENTER)
        self.set_child(outer)

        title = Gtk.Label(label=f"Enter {profile.name}'s PIN")
        title.add_css_class("title-2")
        outer.append(title)

        self._dots = Gtk.Label(label="    ")
        self._dots.add_css_class("couch-pin-dots")
        self._dots.set_halign(Gtk.Align.CENTER)
        outer.append(self._dots)

        self._error = Gtk.Label(label="")
        self._error.add_css_class("couch-pin-error")
        self._error.set_halign(Gtk.Align.CENTER)
        outer.append(self._error)

        keypad = Gtk.Grid(column_spacing=0, row_spacing=0)
        keypad.set_halign(Gtk.Align.CENTER)
        outer.append(keypad)

        layout = [
            ("1", 0, 0), ("2", 1, 0), ("3", 2, 0),
            ("4", 0, 1), ("5", 1, 1), ("6", 2, 1),
            ("7", 0, 2), ("8", 1, 2), ("9", 2, 2),
            ("⌫", 0, 3), ("0", 1, 3), ("OK", 2, 3),
        ]
        for label, col, row in layout:
            btn = Gtk.Button(label=label)
            btn.add_css_class("couch-pin-key")
            if label == "⌫":
                btn.connect("clicked", lambda *_: self._backspace())
            elif label == "OK":
                btn.connect("clicked", lambda *_: self._submit())
            else:
                btn.connect("clicked",
                            lambda _b, d=label: self._press_digit(d))
            keypad.attach(btn, col, row, 1, 1)

        cancel = Gtk.Button(label="Cancel")
        cancel.add_css_class("pill")
        cancel.set_halign(Gtk.Align.CENTER)
        cancel.connect("clicked", lambda *_: self._cancel())
        outer.append(cancel)

        # Tick the cooldown label when the profile is locked.
        self._update_for_cooldown()

    # ------------------------------------------------------------------
    # input
    # ------------------------------------------------------------------

    def _press_digit(self, digit: str) -> None:
        if self._profiles.cooldown_remaining(self._profile.id) > 0:
            return
        if len(self._pin) >= 4:
            return
        self._pin.append(digit)
        self._refresh_dots()
        if len(self._pin) == 4:
            self._submit()

    def _backspace(self) -> None:
        if self._profiles.cooldown_remaining(self._profile.id) > 0:
            return
        if self._pin:
            self._pin.pop()
            self._refresh_dots()

    def _submit(self) -> None:
        if len(self._pin) != 4:
            self._error.set_text("PIN must be 4 digits.")
            return
        pin = "".join(self._pin)
        self._pin.clear()
        self._refresh_dots()

        if self._profiles.try_pin(self._profile.id, pin):
            self.emit("verified")
            self.close()
            return

        cooldown = self._profiles.cooldown_remaining(self._profile.id)
        if cooldown > 0:
            self._update_for_cooldown()
        else:
            self._error.set_text("Wrong PIN. Try again.")
        self._shake()

    def _cancel(self) -> None:
        self.emit("cancelled")
        self.close()

    def _refresh_dots(self) -> None:
        filled = "● " * len(self._pin)
        empty = "○ " * (4 - len(self._pin))
        self._dots.set_text(filled + empty)

    def _shake(self) -> None:
        # GTK4 doesn't expose CSS shake out-of-the-box; emulate cheaply
        # by setting & clearing a class.
        self._dots.add_css_class("couch-pin-shake")
        GLib.timeout_add(180,
                         lambda: (self._dots.remove_css_class("couch-pin-shake"),
                                  False)[1])

    def _update_for_cooldown(self) -> None:
        seconds = int(self._profiles.cooldown_remaining(self._profile.id))
        if seconds <= 0:
            self._error.set_text("")
            if self._cooldown_source:
                GLib.source_remove(self._cooldown_source)
                self._cooldown_source = 0
            return
        self._error.set_text(
            f"Too many wrong PINs. Try again in {seconds}s."
        )
        if not self._cooldown_source:
            self._cooldown_source = GLib.timeout_add_seconds(
                1, self._tick_cooldown,
            )

    def _tick_cooldown(self) -> bool:
        seconds = int(self._profiles.cooldown_remaining(self._profile.id))
        if seconds <= 0:
            self._error.set_text("")
            self._cooldown_source = 0
            return False
        self._error.set_text(
            f"Too many wrong PINs. Try again in {seconds}s."
        )
        return True
