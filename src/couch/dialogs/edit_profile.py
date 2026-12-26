"""Dialog: create or edit a profile."""

from __future__ import annotations

from gi.repository import Adw, GObject, Gtk

from .. import async_loop, trakt
from ..models import ContentRating
from ..profile import Profile, ProfileManager, is_valid_pin
from .pin_entry import show_recovery_code

_RATING_CHOICES = [
    ("None — show everything", None),
    ("TV-Y / G", ContentRating.TV_Y),
    ("TV-Y7", ContentRating.TV_Y7),
    ("TV-G", ContentRating.TV_G),
    ("PG", ContentRating.PG),
    ("TV-PG", ContentRating.TV_PG),
    ("PG-13", ContentRating.PG_13),
    ("TV-14", ContentRating.TV_14),
]
# Offered when "Kid profile" is switched on: a kid profile that quietly
# showed everything would be a trap.
_DEFAULT_KID_RATING = ContentRating.PG


class EditProfileDialog(Adw.Dialog):
    __gtype_name__ = "CouchEditProfileDialog"

    __gsignals__ = {
        "profile-saved":   (GObject.SignalFlags.RUN_FIRST, None, (object,)),
        "profile-removed": (GObject.SignalFlags.RUN_FIRST, None, (str,)),
    }

    def __init__(self, profiles: ProfileManager,
                 profile: Profile | None) -> None:
        super().__init__()
        self._profiles = profiles
        self._profile = profile

        title = "Edit Profile" if profile else "New Profile"
        self.set_title(title)
        self.set_content_width(520)
        self.set_content_height(620)

        toolbar = Adw.ToolbarView()
        self.set_child(toolbar)
        toolbar.add_top_bar(Adw.HeaderBar())

        page = Adw.PreferencesPage()
        toolbar.set_content(page)

        group = Adw.PreferencesGroup(title=title)
        page.add(group)

        self._name = Adw.EntryRow(title="Name")
        self._name.set_text(profile.name if profile else "")
        group.add(self._name)

        self._kid_switch = Adw.SwitchRow(title="Kid profile")
        self._kid_switch.set_active(bool(profile and profile.is_kid))
        if not profiles.adults_with_pin():
            self._kid_switch.set_subtitle(
                "Set a PIN on a grown-up profile too, or kids can "
                "switch out of theirs")
        group.add(self._kid_switch)

        self._rating_combo = Adw.ComboRow(title="Maximum content rating")
        rating_model = Gtk.StringList()
        for label, _ in _RATING_CHOICES:
            rating_model.append(label)
        self._rating_combo.set_model(rating_model)
        # Pick current.
        cur_index = 0
        if profile and profile.max_content_rating:
            for i, (_, r) in enumerate(_RATING_CHOICES):
                if r == profile.max_content_rating:
                    cur_index = i
                    break
        self._rating_combo.set_selected(cur_index)
        group.add(self._rating_combo)
        self._kid_switch.bind_property(
            "active", self._rating_combo, "sensitive",
            GObject.BindingFlags.SYNC_CREATE)
        self._kid_switch.connect("notify::active", self._on_kid_toggled)

        self._protect_switch = Adw.SwitchRow(title="Require PIN to enter")
        self._protect_switch.set_active(bool(profile and profile.is_protected))
        group.add(self._protect_switch)

        self._pin_row = Adw.PasswordEntryRow(title="PIN (4 digits)")
        group.add(self._pin_row)
        self._protect_switch.bind_property(
            "active", self._pin_row, "sensitive",
            GObject.BindingFlags.SYNC_CREATE)

        # Trakt connect row — visible only when client creds are
        # configured AND we're editing an existing profile (need an
        # id to attach the token to).
        if profile is not None and trakt.is_configured():
            self._trakt_row = Adw.ActionRow(
                title="Trakt",
                subtitle=self._trakt_subtitle(profile),
            )
            self._trakt_btn = Gtk.Button()
            self._trakt_btn.add_css_class("flat")
            self._trakt_btn.set_valign(Gtk.Align.CENTER)
            self._update_trakt_btn(profile)
            self._trakt_btn.connect(
                "clicked", lambda *_: self._on_trakt_clicked())
            self._trakt_row.add_suffix(self._trakt_btn)
            group.add(self._trakt_row)

        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL,
                          spacing=8)
        actions.set_halign(Gtk.Align.CENTER)
        actions.set_margin_top(16)
        group.add(actions)

        save = Gtk.Button(label="Save")
        save.add_css_class("suggested-action")
        save.connect("clicked", lambda *_: self._save())
        actions.append(save)

        if profile is not None:
            remove = Gtk.Button(label="Delete")
            remove.add_css_class("destructive-action")
            remove.connect("clicked", lambda *_: self._remove())
            actions.append(remove)

        cancel = Gtk.Button(label="Cancel")
        cancel.connect("clicked", lambda *_: self.close())
        actions.append(cancel)

    def _on_kid_toggled(self, *_args) -> None:
        if (self._kid_switch.get_active()
                and self._rating_combo.get_selected() == 0):
            self._rating_combo.set_selected(next(
                i for i, (_, r) in enumerate(_RATING_CHOICES)
                if r is _DEFAULT_KID_RATING))

    def _pin_ok(self, protect: bool, pin: str | None) -> bool:
        """Whether the PIN fields can be saved; marks the row if not."""
        has_pin = self._profile is not None and self._profile.pin_hash
        if not protect or (pin is None and has_pin):
            return True     # no PIN, or keeping the current one
        if pin is not None and is_valid_pin(pin):
            return True
        self._pin_row.set_title("PIN must be exactly 4 digits")
        self._pin_row.add_css_class("error")
        self._pin_row.grab_focus()
        return False

    def _save(self) -> None:
        name = self._name.get_text().strip()
        if not name:
            return
        is_kid = self._kid_switch.get_active()
        protect = self._protect_switch.get_active()
        rating_index = self._rating_combo.get_selected()
        rating = _RATING_CHOICES[rating_index][1]
        pin = self._pin_row.get_text().strip() or None
        if not self._pin_ok(protect, pin):
            return

        recovery: str | None = None
        if self._profile is None:
            prof, recovery = self._profiles.create_profile(
                name, is_kid=is_kid, is_protected=protect, pin=pin,
                max_content_rating=rating,
            )
        else:
            self._profiles.update_profile(
                self._profile.id,
                name=name, is_kid=is_kid,
                max_content_rating=rating.value if rating else None,
            )
            if pin or not protect:
                recovery = self._profiles.set_pin(
                    self._profile.id,
                    pin if protect else None,
                )
            prof = self._profiles.get(self._profile.id)
        self.emit("profile-saved", prof)
        if recovery:
            show_recovery_code(self.get_root(), prof, recovery, self.close)
        else:
            self.close()

    def _trakt_subtitle(self, profile: Profile) -> str:
        return ("Connected" if trakt.stored_token(profile.id)
                else "Not connected")

    def _update_trakt_btn(self, profile: Profile) -> None:
        if trakt.stored_token(profile.id):
            self._trakt_btn.set_label("Disconnect")
        else:
            self._trakt_btn.set_label("Connect")

    def _on_trakt_clicked(self) -> None:
        assert self._profile is not None
        if trakt.stored_token(self._profile.id):
            trakt.clear_token(self._profile.id)
            self._trakt_row.set_subtitle("Not connected")
            self._update_trakt_btn(self._profile)
            return
        self._open_trakt_pair_dialog()

    def _open_trakt_pair_dialog(self) -> None:
        dlg = Adw.AlertDialog(heading="Connect Trakt")
        dlg.set_body("Requesting a code…")
        dlg.add_response("cancel", "Cancel")
        dlg.set_default_response("cancel")
        dlg.set_close_response("cancel")

        # Local mutable state for the polling task.
        state: dict = {"cancelled": False, "dialog": dlg}

        def _on_response(_d, response):
            state["cancelled"] = True
        dlg.connect("response", _on_response)
        dlg.present(self.get_root())

        async def _go():
            code = await trakt.request_device_code()
            return code

        def _on_code(code: dict) -> None:
            if state["cancelled"]:
                return
            url = code.get("verification_url", "")
            user_code = code.get("user_code", "")
            dlg.set_body(
                f"Open {url} on any device and enter:\n\n"
                f"<b><big>{user_code}</big></b>\n\n"
                f"This window will update once you've authorized."
            )
            # Adw.AlertDialog body is plain by default; mark up via
            # set_body_use_markup if available (Adw 1.6+).
            try:
                dlg.set_body_use_markup(True)
            except Exception:
                pass

            async def _poll():
                return await trakt.poll_for_token(
                    code["device_code"],
                    int(code.get("expires_in", 600)),
                    int(code.get("interval", 5)),
                )

            def _on_token(token: dict) -> None:
                if state["cancelled"]:
                    return
                trakt.store_token(self._profile.id, token)
                self._trakt_row.set_subtitle("Connected")
                self._update_trakt_btn(self._profile)
                dlg.close()

            def _on_poll_err(exc: BaseException) -> None:
                if state["cancelled"]:
                    return
                dlg.set_body(f"Couldn't connect: {exc}")

            async_loop.run_async(_poll(), on_result=_on_token,
                                 on_error=_on_poll_err)

        def _on_code_err(exc: BaseException) -> None:
            dlg.set_body(f"Couldn't request a code: {exc}")

        async_loop.run_async(_go(), on_result=_on_code,
                             on_error=_on_code_err)

    def _remove(self) -> None:
        if self._profile is None:
            return
        pid = self._profile.id
        self._profiles.remove_profile(pid)
        self.emit("profile-removed", pid)
        self.close()
