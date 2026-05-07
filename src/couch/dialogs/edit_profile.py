"""Dialog: create or edit a profile."""

from __future__ import annotations

from gi.repository import Adw, GLib, GObject, Gtk

from .. import async_loop, trakt
from ..models import ContentRating
from ..profile import Profile, ProfileManager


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

        self._protect_switch = Adw.SwitchRow(title="Require PIN to enter")
        self._protect_switch.set_active(bool(profile and profile.is_protected))
        group.add(self._protect_switch)

        self._pin_row = Adw.PasswordEntryRow(title="PIN (4 digits)")
        group.add(self._pin_row)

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

    def _save(self) -> None:
        name = self._name.get_text().strip()
        if not name:
            return
        is_kid = self._kid_switch.get_active()
        protect = self._protect_switch.get_active()
        rating_index = self._rating_combo.get_selected()
        rating = _RATING_CHOICES[rating_index][1]
        pin = self._pin_row.get_text().strip() or None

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
            self._show_recovery_code(prof, recovery)
        else:
            self.close()

    def _show_recovery_code(self, profile: Profile, code: str) -> None:
        dlg = Adw.AlertDialog(heading=f"Recovery code for {profile.name}")
        dlg.set_body(
            "Save this code in your password manager. It's the only "
            "way to reset the PIN if it's forgotten.\n\n"
            f"<b><big>{code}</big></b>\n\n"
            "It won't be shown again."
        )
        try:
            dlg.set_body_use_markup(True)
        except Exception:
            pass
        dlg.add_response("ok", "I've saved it")
        dlg.set_default_response("ok")
        dlg.set_close_response("ok")
        dlg.connect("response", lambda *_: self.close())
        dlg.present(self.get_root())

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
