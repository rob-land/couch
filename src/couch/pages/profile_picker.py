"""Profile-picker page — first thing the user sees on boot.

Big tiles with avatars and names. D-pad navigates; OK enters. Locked
profiles trigger the PIN dialog. A trailing "Manage" tile pushes the
settings page even when no profile is signed in.
"""

from __future__ import annotations

from gi.repository import Adw, Gdk, GObject, Gtk

from .. import db  # noqa: A005 — module name shadow is fine
from .. import input as input_
from ..profile import Profile, ProfileManager
from ..widgets.tile import attach_grid_keynav
from ..widgets.profile_avatar import CouchProfileAvatar

_DIGIT_KEYS = {
    Gdk.KEY_1: 0, Gdk.KEY_KP_1: 0,
    Gdk.KEY_2: 1, Gdk.KEY_KP_2: 1,
    Gdk.KEY_3: 2, Gdk.KEY_KP_3: 2,
    Gdk.KEY_4: 3, Gdk.KEY_KP_4: 3,
    Gdk.KEY_5: 4, Gdk.KEY_KP_5: 4,
    Gdk.KEY_6: 5, Gdk.KEY_KP_6: 5,
    Gdk.KEY_7: 6, Gdk.KEY_KP_7: 6,
    Gdk.KEY_8: 7, Gdk.KEY_KP_8: 7,
    Gdk.KEY_9: 8, Gdk.KEY_KP_9: 8,
}


class ProfilePickerPage(Adw.NavigationPage):
    __gtype_name__ = "CouchProfilePickerPage"

    __gsignals__ = {
        "profile-chosen": (GObject.SignalFlags.RUN_FIRST, None, (object,)),
        "manage-requested": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "create-requested": (GObject.SignalFlags.RUN_FIRST, None, ()),
    }

    def __init__(self, profiles: ProfileManager) -> None:
        super().__init__(title="Who's Watching?")
        self._profiles = profiles

        toolbar = Adw.ToolbarView()
        self.set_child(toolbar)

        header = Adw.HeaderBar()
        header.set_show_end_title_buttons(False)
        header.set_show_start_title_buttons(False)
        header.set_title_widget(Adw.WindowTitle.new("Couch", ""))
        toolbar.add_top_bar(header)

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        outer.set_valign(Gtk.Align.CENTER)
        outer.set_halign(Gtk.Align.CENTER)
        outer.set_vexpand(True)
        outer.set_hexpand(True)
        toolbar.set_content(outer)

        prompt = Gtk.Label(label="Who's watching?")
        prompt.add_css_class("title-1")
        outer.append(prompt)

        self._row = Gtk.FlowBox()
        self._row.set_max_children_per_line(6)
        self._row.set_min_children_per_line(1)
        self._row.set_valign(Gtk.Align.CENTER)
        self._row.set_halign(Gtk.Align.CENTER)
        self._row.set_selection_mode(Gtk.SelectionMode.NONE)
        self._row.set_homogeneous(True)
        self._row.set_row_spacing(8)
        self._row.set_column_spacing(8)
        attach_grid_keynav(self._row)
        outer.append(self._row)

        manage_btn = Gtk.Button(label="Manage Profiles")
        manage_btn.set_halign(Gtk.Align.CENTER)
        manage_btn.add_css_class("pill")
        manage_btn.set_margin_top(24)
        manage_btn.connect("clicked",
                           lambda *_: self.emit("manage-requested"))
        outer.append(manage_btn)

        profiles.connect("profiles-changed", lambda *_: self._rebuild())

        input_.attach(self, self._on_action)
        # The tiles are rebuilt asynchronously-ish and grab_focus()
        # before map silently fails, so hand the target to the helper.
        self._focus_target: Gtk.Widget | None = None
        input_.ensure_page_focus(self, lambda: self._focus_target)

        digit_ctrl = Gtk.EventControllerKey()
        digit_ctrl.connect("key-pressed", self._on_digit_pressed)
        self.add_controller(digit_ctrl)

        self._rebuild()

    def _on_digit_pressed(self, _ctrl, keyval, _kc, _state) -> bool:
        idx = _DIGIT_KEYS.get(keyval)
        if idx is None:
            return False
        profiles = self._profiles.all_profiles()
        if idx >= len(profiles):
            return False
        self.emit("profile-chosen", profiles[idx])
        return True

    def _rebuild(self) -> None:
        child = self._row.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self._row.remove(child)
            child = nxt
        last_id = db.get_setting("last_active_profile")
        focus_target: Gtk.Widget | None = None
        for prof in self._profiles.all_profiles():
            tile = self._make_tile(prof)
            self._row.append(tile)
            if focus_target is None and (
                last_id == prof.id or last_id is None
            ):
                # Inner button — the FlowBox wraps each child in its own
                # FlowBoxChild, so focus must land on the actual button.
                focus_target = tile
        # Trailing "Add" tile.
        self._row.append(self._make_add_tile())
        self._focus_target = focus_target
        if focus_target is not None and self.get_mapped():
            focus_target.grab_focus()

    def _make_tile(self, prof: Profile) -> Gtk.Widget:
        btn = Gtk.Button()
        btn.add_css_class("couch-profile-tile")
        btn.set_has_frame(False)
        btn.set_can_focus(True)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,
                      spacing=8)
        box.set_halign(Gtk.Align.CENTER)
        btn.set_child(box)

        avatar = CouchProfileAvatar(prof.name, avatar=prof.avatar)
        box.append(avatar)

        name = Gtk.Label(label=prof.name)
        name.add_css_class("couch-profile-name")
        box.append(name)

        if prof.is_kid:
            tag = Gtk.Label(label="Kid Profile")
            tag.add_css_class("couch-profile-badge")
            box.append(tag)
        elif prof.is_protected:
            tag = Gtk.Label(label="Protected")
            tag.add_css_class("couch-profile-badge")
            box.append(tag)

        last_id = db.get_setting("last_active_profile")
        if last_id == prof.id:
            tag = Gtk.Label(label="Last used")
            tag.add_css_class("couch-profile-badge")
            tag.add_css_class("couch-profile-last-used")
            box.append(tag)

        btn.connect("clicked", lambda *_: self.emit("profile-chosen", prof))
        return btn

    def _make_add_tile(self) -> Gtk.Widget:
        btn = Gtk.Button()
        btn.add_css_class("couch-profile-tile")
        btn.set_has_frame(False)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_halign(Gtk.Align.CENTER)
        btn.set_child(box)

        plus = Gtk.Label(label="+")
        plus.add_css_class("couch-profile-avatar")
        plus.set_size_request(160, 160)
        plus.set_halign(Gtk.Align.CENTER)
        plus.set_valign(Gtk.Align.CENTER)
        box.append(plus)

        name = Gtk.Label(label="Add Profile")
        name.add_css_class("couch-profile-name")
        box.append(name)

        btn.connect("clicked", lambda *_: self.emit("create-requested"))
        return btn

    def _on_action(self, action: input_.Action) -> bool:
        # Defer to GTK focus traversal for movement; only short-circuit
        # the "back" key (no-op on the picker — there's nothing behind).
        if action is input_.Action.BACK:
            return True
        return False
