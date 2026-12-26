"""On-screen 4-digit PIN keypad.

D-pad navigable, OK to enter digits. Three wrong attempts => 60 second
cooldown surfaced via ``ProfileManager.cooldown_remaining``.

The dialog takes the profiles whose PIN will do: one to enter that
profile, or every protected adult when any grown-up can approve.
"""

from __future__ import annotations

from collections.abc import Callable

from gi.repository import Adw, GLib, GObject, Gtk

from ..profile import Profile, ProfileManager, is_valid_pin


def show_recovery_code(parent: Gtk.Widget, profile: Profile, code: str,
                       on_done: Callable[[], None]) -> None:
    """Show a new recovery code, once, then call ``on_done``."""
    dlg = Adw.AlertDialog(heading=f"Recovery code for {profile.name}")
    dlg.set_body(
        "Save this code in your password manager. It's the only "
        "way to reset the PIN if it's forgotten.\n\n"
        f"<b><big>{code}</big></b>\n\n"
        "It won't be shown again."
    )
    dlg.set_body_use_markup(True)
    dlg.add_response("ok", "I've saved it")
    dlg.set_default_response("ok")
    dlg.set_close_response("ok")
    dlg.connect("response", lambda *_: on_done())
    dlg.present(parent)


class PinEntryDialog(Adw.Dialog):
    __gtype_name__ = "CouchPinEntryDialog"

    __gsignals__ = {
        # Carries the Profile whose PIN was entered.
        "verified":  (GObject.SignalFlags.RUN_FIRST, None, (object,)),
        "cancelled": (GObject.SignalFlags.RUN_FIRST, None, ()),
    }

    def __init__(self, profiles: ProfileManager,
                 unlockers: list[Profile]) -> None:
        super().__init__()
        self._profiles = profiles
        self._unlockers = unlockers
        whose = (f"{unlockers[0].name}'s" if len(unlockers) == 1
                 else "a grown-up's")
        self._pin: list[str] = []
        self._cooldown_source: int = 0

        self.set_title("PIN")
        self.set_content_width(420)
        self.set_content_height(640)

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,
                        margin_top=24, margin_bottom=24,
                        margin_start=24, margin_end=24,
                        spacing=12)
        outer.set_halign(Gtk.Align.CENTER)
        self.set_child(outer)

        title = Gtk.Label(label=f"Enter {whose} PIN")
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

        forgot = Gtk.Button(label="Forgot PIN — use recovery code")
        forgot.add_css_class("flat")
        forgot.set_halign(Gtk.Align.CENTER)
        forgot.connect("clicked", lambda *_: self._open_recovery())
        outer.append(forgot)

        # Tick the cooldown label when the profile is locked.
        self._update_for_cooldown()

    # ------------------------------------------------------------------
    # input
    # ------------------------------------------------------------------

    def _press_digit(self, digit: str) -> None:
        if self._cooldown() > 0:
            return
        if len(self._pin) >= 4:
            return
        self._pin.append(digit)
        self._refresh_dots()
        if len(self._pin) == 4:
            self._submit()

    def _backspace(self) -> None:
        if self._cooldown() > 0:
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

        unlocker = self._profiles.try_any_pin(self._unlockers, pin)
        if unlocker is not None:
            self._verified(unlocker)
            return

        cooldown = self._cooldown()
        if cooldown > 0:
            self._update_for_cooldown()
        else:
            self._error.set_text("Wrong PIN. Try again.")
        self._shake()

    def _verified(self, unlocker: Profile) -> None:
        # Close first: the handler may open another dialog.
        self.close()
        self.emit("verified", unlocker)

    def _cooldown(self) -> float:
        return max(self._profiles.cooldown_remaining(p.id)
                   for p in self._unlockers)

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
        seconds = int(self._cooldown())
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

    def _open_recovery(self) -> None:
        # Two sequential dialogs: verify, then set new PIN. Adw.AlertDialog
        # auto-closes on response, so chaining is cleaner than juggling
        # state inside a single open dialog.
        verify = Adw.AlertDialog(
            heading="Reset PIN with recovery code",
            body=(
                "Enter the recovery code shown when the PIN was set. "
                "If you can't find it, sign out and reset the device."
            ),
        )
        code_entry = Adw.EntryRow(title="Recovery code")
        verify.set_extra_child(code_entry)
        verify.add_response("cancel", "Cancel")
        verify.add_response("verify", "Verify")
        verify.set_default_response("verify")
        verify.set_close_response("cancel")

        def _on_verify(_d, response):
            if response != "verify":
                return
            code = code_entry.get_text().strip().upper()
            for profile in self._unlockers:
                if self._profiles.try_recovery_code(profile.id, code):
                    self._open_set_new_pin(profile)
                    return
            self._error.set_text("Recovery code didn't match.")

        verify.connect("response", _on_verify)
        verify.present(self.get_root())

    def _open_set_new_pin(self, profile: Profile) -> None:
        dlg = Adw.AlertDialog(
            heading="Set a new PIN",
            body=f"Choose a new 4-digit PIN for {profile.name}.",
        )
        pin_entry = Adw.PasswordEntryRow(title="New PIN")
        dlg.set_extra_child(pin_entry)
        dlg.add_response("cancel", "Cancel")
        dlg.add_response("save", "Save")
        dlg.set_default_response("save")
        dlg.set_close_response("cancel")
        dlg.set_response_appearance(
            "save", Adw.ResponseAppearance.SUGGESTED,
        )

        def _on_save(_d, response):
            if response != "save":
                return
            new_pin = pin_entry.get_text().strip()
            if not is_valid_pin(new_pin):
                self._error.set_text("PIN must be 4 digits.")
                return
            # The old recovery code stops working here, so the new one
            # has to be shown.
            code = self._profiles.set_pin(profile.id, new_pin)
            show_recovery_code(self.get_root(), profile, code,
                               lambda: self._verified(profile))

        dlg.connect("response", _on_save)
        dlg.present(self.get_root())

    def _tick_cooldown(self) -> bool:
        seconds = int(self._cooldown())
        if seconds <= 0:
            self._error.set_text("")
            self._cooldown_source = 0
            return False
        self._error.set_text(
            f"Too many wrong PINs. Try again in {seconds}s."
        )
        return True
