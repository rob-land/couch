"""Dialog: create or edit a profile."""

from __future__ import annotations

from gi.repository import Adw, GObject, Gtk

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

        if self._profile is None:
            prof = self._profiles.create_profile(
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
                self._profiles.set_pin(self._profile.id,
                                       pin if protect else None)
            prof = self._profiles.get(self._profile.id)
        self.emit("profile-saved", prof)
        self.close()

    def _remove(self) -> None:
        if self._profile is None:
            return
        pid = self._profile.id
        self._profiles.remove_profile(pid)
        self.emit("profile-removed", pid)
        self.close()
