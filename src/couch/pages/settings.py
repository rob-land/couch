"""Settings page — profiles + sources management.

When invoked with an active profile we show per-source sign-in state
for that profile and offer a "Sign in" / "Sign out" affordance. With
no active profile (e.g. opened from the profile picker's "Manage"
button) we just list the source rows for housekeeping.
"""

from __future__ import annotations

from gi.repository import Adw, GObject, Gtk

from .. import db, providers, trakt
from ..providers import AuthKind
from .. import input as input_
from ..profile import Profile, ProfileManager
from ..providers import REGISTRY
from ..source_manager import SourceManager

_SIZE_LABELS = [
    ("small", "Small"),
    ("default", "Default"),
    ("large", "Large"),
    ("xl", "Extra Large"),
]


_COLOR_SCHEMES = [
    ("dark", "Dark"),
    ("light", "Light"),
    ("system", "Follow system"),
]


class SettingsPage(Adw.NavigationPage):
    __gtype_name__ = "CouchSettingsPage"

    __gsignals__ = {
        "add-source-requested":
            (GObject.SignalFlags.RUN_FIRST, None, (str,)),
        "edit-profile-requested":
            (GObject.SignalFlags.RUN_FIRST, None, (object,)),
        "create-profile-requested":
            (GObject.SignalFlags.RUN_FIRST, None, ()),
        "sign-in-requested":
            (GObject.SignalFlags.RUN_FIRST, None, (str,)),
    }

    def __init__(self, sources: SourceManager,
                 profiles: ProfileManager,
                 active_profile: Profile | None = None) -> None:
        super().__init__(title="Settings")
        input_.ensure_page_focus(self)
        self._sources = sources
        self._profiles = profiles
        self._active = active_profile

        # Rows we own per group, so we can remove them cleanly on refresh.
        self._profile_rows: list[Gtk.Widget] = []
        self._source_rows: list[Gtk.Widget] = []

        toolbar = Adw.ToolbarView()
        self.set_child(toolbar)
        header = Adw.HeaderBar()
        header.set_show_end_title_buttons(False)
        header.set_show_start_title_buttons(False)
        toolbar.add_top_bar(header)

        self._page = Adw.PreferencesPage()
        toolbar.set_content(self._page)

        self._profiles_group = Adw.PreferencesGroup(title="Profiles")
        self._page.add(self._profiles_group)

        title = "Sources"
        if active_profile is not None:
            title = f"Sources for {active_profile.name}"
        self._sources_group = Adw.PreferencesGroup(title=title)
        self._page.add(self._sources_group)

        appearance_group = Adw.PreferencesGroup(title="Appearance")
        self._page.add(appearance_group)

        size_row = Adw.ComboRow(title="Display Size",
                                subtitle="Adjusts global font and spacing")
        size_model = Gtk.StringList.new([label for _, label in _SIZE_LABELS])
        size_row.set_model(size_model)
        current_size = db.get_setting("display_size") or "default"
        for i, (key, _) in enumerate(_SIZE_LABELS):
            if key == current_size:
                size_row.set_selected(i)
                break
        size_row.connect(
            "notify::selected",
            lambda r, _p: self._on_display_size(_SIZE_LABELS[r.get_selected()][0]),
        )
        appearance_group.add(size_row)

        scheme_row = Adw.ComboRow(title="Color Scheme")
        scheme_model = Gtk.StringList.new(
            [label for _, label in _COLOR_SCHEMES]
        )
        scheme_row.set_model(scheme_model)
        current_scheme = db.get_setting("appearance.color_scheme") or "dark"
        for i, (key, _) in enumerate(_COLOR_SCHEMES):
            if key == current_scheme:
                scheme_row.set_selected(i)
                break
        scheme_row.connect(
            "notify::selected",
            lambda r, _p: self._on_color_scheme(_COLOR_SCHEMES[r.get_selected()][0]),
        )
        appearance_group.add(scheme_row)

        apps_row = Adw.SwitchRow(
            title="Show Apps row on home",
            subtitle="Placeholders for commercial streaming services",
        )
        apps_row.set_active(
            (db.get_setting("home.show_apps_row") or "1") != "0",
        )
        apps_row.connect(
            "notify::active",
            lambda r, _p: db.set_setting(
                "home.show_apps_row",
                "1" if r.get_active() else "0",
            ),
        )
        appearance_group.add(apps_row)

        rails_group = Adw.PreferencesGroup(
            title="Home rails",
            description=(
                "Hide discovery rails you don't use. Library type "
                "rails (Movies / Shows / Music) and Continue "
                "Watching are always shown."
            ),
        )
        self._page.add(rails_group)
        for rail_key, rail_label in [
            ("watchlist",  "Watchlist"),
            ("recently_added", "Recently Added"),
            ("trending",   "Trending This Week (TMDB)"),
            ("suggested",  "Suggested for You (Trakt)"),
            ("trakt_watchlist", "Your Trakt Watchlist"),
            ("trakt_history",   "Recently Watched on Trakt"),
            ("taste",      "More like what you watch"),
        ]:
            row = Adw.SwitchRow(title=rail_label)
            row.set_active(
                (db.get_setting(f"home.rail.{rail_key}") or "1") != "0",
            )
            row.connect(
                "notify::active",
                lambda r, _p, k=rail_key: db.set_setting(
                    f"home.rail.{k}",
                    "1" if r.get_active() else "0",
                ),
            )
            rails_group.add(row)

        playback_group = Adw.PreferencesGroup(title="Playback")
        self._page.add(playback_group)

        autoplay_row = Adw.SwitchRow(
            title="Auto-play next episode",
            subtitle="Show an Up Next overlay at the end of an episode",
        )
        autoplay_row.set_active(
            (db.get_setting("playback.autoplay_next") or "1") != "0"
        )
        autoplay_row.connect(
            "notify::active",
            lambda r, _p: db.set_setting(
                "playback.autoplay_next",
                "1" if r.get_active() else "0",
            ),
        )
        playback_group.add(autoplay_row)

        slang_row = Adw.EntryRow(title="Auto-load subtitles (language)")
        slang_row.set_text(db.get_setting("playback.slang") or "")
        slang_row.connect(
            "changed",
            lambda r: db.set_setting("playback.slang", r.get_text().strip()),
        )
        playback_group.add(slang_row)
        slang_hint = Adw.ActionRow(
            subtitle=(
                "Two- or three-letter code (eng, spa, jpn). Leave blank to "
                "use whatever the file defaults to."
            ),
        )
        slang_hint.add_css_class("dim-label")
        playback_group.add(slang_hint)

        integrations_group = Adw.PreferencesGroup(
            title="Integrations (advanced override)",
            description=(
                "Optional API keys for richer metadata and scrobbling. "
                "Distribution builds ship with these baked in — leave "
                "blank to use the bundled values. Set here only to "
                "override for development or key rotation. Nothing "
                "leaves the device unless these are configured."
            ),
        )
        self._page.add(integrations_group)

        tmdb_row = Adw.PasswordEntryRow(
            title="TMDB API Read Access Token (Bearer)",
        )
        tmdb_row.set_text(db.get_setting("api.tmdb_token") or "")
        tmdb_row.connect(
            "changed",
            lambda r: db.set_setting("api.tmdb_token", r.get_text().strip()),
        )
        integrations_group.add(tmdb_row)

        trakt_id_row = Adw.PasswordEntryRow(title="Trakt client ID")
        trakt_id_row.set_text(db.get_setting("api.trakt_client_id") or "")
        trakt_id_row.connect(
            "changed",
            lambda r: db.set_setting("api.trakt_client_id", r.get_text().strip()),
        )
        integrations_group.add(trakt_id_row)

        trakt_secret_row = Adw.PasswordEntryRow(title="Trakt client secret")
        trakt_secret_row.set_text(db.get_setting("api.trakt_client_secret") or "")
        trakt_secret_row.connect(
            "changed",
            lambda r: db.set_setting("api.trakt_client_secret", r.get_text().strip()),
        )
        integrations_group.add(trakt_secret_row)

        privacy_group = Adw.PreferencesGroup(title="Privacy")
        self._page.add(privacy_group)
        clear_search_row = Adw.ActionRow(
            title="Clear search history",
            subtitle="Forgets recent search queries for the active profile",
        )
        clear_search_row.set_activatable(active_profile is not None)
        clear_search_btn = Gtk.Button(label="Clear")
        clear_search_btn.add_css_class("flat")
        clear_search_btn.set_valign(Gtk.Align.CENTER)
        clear_search_btn.set_sensitive(active_profile is not None)
        clear_search_btn.connect(
            "clicked",
            lambda *_: self._clear_search_history(),
        )
        clear_search_row.add_suffix(clear_search_btn)
        privacy_group.add(clear_search_row)

        clear_history_row = Adw.ActionRow(
            title="Clear local watch history",
            subtitle="Resets resume positions cached on this device",
        )
        clear_history_row.set_activatable(active_profile is not None)
        clear_history_btn = Gtk.Button(label="Clear")
        clear_history_btn.add_css_class("flat")
        clear_history_btn.set_valign(Gtk.Align.CENTER)
        clear_history_btn.set_sensitive(active_profile is not None)
        clear_history_btn.connect(
            "clicked",
            lambda *_: self._clear_local_watch_history(),
        )
        clear_history_row.add_suffix(clear_history_btn)
        privacy_group.add(clear_history_row)

        refresh_idx_row = Adw.ActionRow(
            title="Refresh source index",
            subtitle=(
                "Re-scans configured sources for newly-added items. "
                "Useful after adding things on the server."
            ),
        )
        refresh_idx_row.set_activatable(True)
        refresh_idx_btn = Gtk.Button(label="Refresh")
        refresh_idx_btn.add_css_class("flat")
        refresh_idx_btn.set_valign(Gtk.Align.CENTER)
        refresh_idx_btn.connect(
            "clicked",
            lambda *_: self._refresh_source_index(),
        )
        refresh_idx_row.add_suffix(refresh_idx_btn)
        privacy_group.add(refresh_idx_row)

        about_group = Adw.PreferencesGroup(title="About")
        self._page.add(about_group)
        about_row = Adw.ActionRow(
            title="Couch",
            subtitle="Open source 10-foot TV streaming shell · No telemetry",
        )
        about_row.set_activatable(True)
        about_row.add_suffix(Gtk.Image.new_from_icon_name(
            "go-next-symbolic"))
        about_row.connect(
            "activated",
            lambda *_: self.activate_action("app.about", None),
        )
        about_group.add(about_row)

        shortcuts_row = Adw.ActionRow(
            title="Keyboard shortcuts",
            subtitle="Press F1 or ? anywhere",
        )
        shortcuts_row.set_activatable(True)
        shortcuts_row.add_suffix(Gtk.Image.new_from_icon_name(
            "go-next-symbolic"))
        shortcuts_row.connect(
            "activated",
            lambda *_: self.activate_action("win.show-help-overlay", None),
        )
        about_group.add(shortcuts_row)

        quit_row = Adw.ActionRow(
            title="Quit",
            subtitle="Closes Couch",
        )
        quit_row.set_activatable(True)
        quit_row.add_suffix(Gtk.Image.new_from_icon_name(
            "application-exit-symbolic"))
        quit_row.connect(
            "activated",
            lambda *_: self.activate_action("app.quit", None),
        )
        about_group.add(quit_row)

        sources.connect("sources-changed", lambda *_: self._refresh_sources())
        profiles.connect("profiles-changed", lambda *_: self._refresh_profiles())
        self._refresh_sources()
        self._refresh_profiles()

    # ------------------------------------------------------------------
    # profiles
    # ------------------------------------------------------------------

    def _refresh_profiles(self) -> None:
        for row in self._profile_rows:
            self._profiles_group.remove(row)
        self._profile_rows.clear()

        for prof in self._profiles.all_profiles():
            row = Adw.ActionRow()
            row.set_title(prof.name)
            sub = []
            if prof.is_kid:
                sub.append("Kid")
                if prof.max_content_rating:
                    sub.append(f"≤ {prof.max_content_rating.value}")
            if prof.is_protected:
                sub.append("PIN-protected")
            if trakt.stored_token(prof.id):
                sub.append("Trakt ✓")
            if sub:
                row.set_subtitle(" · ".join(sub))
            edit = Gtk.Button(label="Edit")
            edit.add_css_class("flat")
            edit.set_valign(Gtk.Align.CENTER)
            edit.connect("clicked",
                         lambda _b, p=prof:
                             self.emit("edit-profile-requested", p))
            row.add_suffix(edit)
            self._profiles_group.add(row)
            self._profile_rows.append(row)

        add_row = Adw.ActionRow(title="Add Profile",
                                subtitle="Create another household member")
        add_btn = Gtk.Button(icon_name="list-add-symbolic")
        add_btn.add_css_class("flat")
        add_btn.set_valign(Gtk.Align.CENTER)
        add_btn.connect("clicked",
                        lambda *_: self.emit("create-profile-requested"))
        add_row.add_suffix(add_btn)
        add_row.set_activatable_widget(add_btn)
        self._profiles_group.add(add_row)
        self._profile_rows.append(add_row)

    # ------------------------------------------------------------------
    # sources
    # ------------------------------------------------------------------

    def _refresh_sources(self) -> None:
        for row in self._source_rows:
            self._sources_group.remove(row)
        self._source_rows.clear()

        for cfg in self._sources.configs():
            row = Adw.ActionRow()
            row.set_title(cfg.display_name)

            sub_parts = [cfg.provider.title()]
            url = cfg.config.get("server_url")
            if url:
                sub_parts.append(url)
            # Providers with no account (plugin feeds like PeerTube via
            # Grayjay) have nothing to sign in to: reporting them as
            # "Not signed in" forever and offering a sign-in button was
            # a dead end, and the button opened Jellyfin's Quick
            # Connect dialog regardless of provider.
            signs_in = providers.auth_kind(cfg.provider) is not AuthKind.NONE
            if self._active is not None and signs_in:
                creds = self._profiles.credentials_for(
                    self._active.id, cfg.id)
                if creds and creds.get("access_token"):
                    sub_parts.append(
                        f"Signed in as {creds.get('username', '?')}")
                else:
                    sub_parts.append("Not signed in")
            row.set_subtitle(" · ".join(sub_parts))

            # Sign-in button when an active profile is missing creds.
            if self._active is not None and signs_in:
                creds = self._profiles.credentials_for(
                    self._active.id, cfg.id) or {}
                if not creds.get("access_token"):
                    sign_in = Gtk.Button(label="Sign in")
                    sign_in.add_css_class("suggested-action")
                    sign_in.set_valign(Gtk.Align.CENTER)
                    sign_in.connect(
                        "clicked",
                        lambda _b, sid=cfg.id:
                            self.emit("sign-in-requested", sid))
                    row.add_suffix(sign_in)
                else:
                    sign_out = Gtk.Button(label="Sign out")
                    sign_out.add_css_class("flat")
                    sign_out.set_valign(Gtk.Align.CENTER)
                    sign_out.connect(
                        "clicked",
                        lambda _b, sid=cfg.id: self._sign_out(sid))
                    row.add_suffix(sign_out)

            switch = Gtk.Switch()
            switch.set_valign(Gtk.Align.CENTER)
            switch.set_active(cfg.enabled)
            switch.connect(
                "state-set",
                lambda _s, state, sid=cfg.id: (
                    self._sources.update_source(sid, enabled=state),
                    False)[1],
            )
            row.add_suffix(switch)

            up_btn = Gtk.Button(icon_name="go-up-symbolic")
            up_btn.add_css_class("flat")
            up_btn.set_valign(Gtk.Align.CENTER)
            up_btn.set_tooltip_text("Move up")
            up_btn.connect(
                "clicked",
                lambda _b, sid=cfg.id: self._sources.move_source(sid, -1),
            )
            row.add_suffix(up_btn)

            down_btn = Gtk.Button(icon_name="go-down-symbolic")
            down_btn.add_css_class("flat")
            down_btn.set_valign(Gtk.Align.CENTER)
            down_btn.set_tooltip_text("Move down")
            down_btn.connect(
                "clicked",
                lambda _b, sid=cfg.id: self._sources.move_source(sid, +1),
            )
            row.add_suffix(down_btn)

            remove_btn = Gtk.Button(icon_name="user-trash-symbolic")
            remove_btn.add_css_class("flat")
            remove_btn.set_valign(Gtk.Align.CENTER)
            remove_btn.set_tooltip_text("Remove this source")
            remove_btn.connect(
                "clicked",
                lambda _b, sid=cfg.id, name=cfg.display_name:
                    self._confirm_remove_source(sid, name),
            )
            row.add_suffix(remove_btn)

            self._sources_group.add(row)
            self._source_rows.append(row)

        for provider_id, provider_cls in REGISTRY.items():
            row = Adw.ActionRow(
                title=f"Add {provider_cls.display_name}",
                subtitle="New source instance",
            )
            btn = Gtk.Button(icon_name="list-add-symbolic")
            btn.add_css_class("flat")
            btn.set_valign(Gtk.Align.CENTER)
            btn.connect("clicked",
                        lambda _b, pid=provider_id:
                            self.emit("add-source-requested", pid))
            row.add_suffix(btn)
            row.set_activatable_widget(btn)
            self._sources_group.add(row)
            self._source_rows.append(row)

    def _confirm_remove_source(self, source_id: str, name: str) -> None:
        # Removing a source drops the SourceConfig and all per-profile
        # credentials for it (FK cascade in the schema). Confirm
        # explicitly because there's no undo.
        dlg = Adw.AlertDialog(
            heading=f"Remove {name}?",
            body=(
                "Deletes the source from this device, including any "
                "saved credentials. Content on the server is untouched."
            ),
        )
        dlg.add_response("cancel", "Cancel")
        dlg.add_response("remove", "Remove")
        dlg.set_response_appearance(
            "remove", Adw.ResponseAppearance.DESTRUCTIVE,
        )
        dlg.set_default_response("cancel")
        dlg.set_close_response("cancel")

        def _on_response(_d, response):
            if response == "remove":
                self._sources.remove_source(source_id)

        dlg.connect("response", _on_response)
        dlg.present(self.get_root())

    def _on_color_scheme(self, scheme: str) -> None:
        db.set_setting("appearance.color_scheme", scheme)
        sm = Adw.StyleManager.get_default()
        if scheme == "dark":
            sm.set_color_scheme(Adw.ColorScheme.FORCE_DARK)
        elif scheme == "light":
            sm.set_color_scheme(Adw.ColorScheme.FORCE_LIGHT)
        else:
            sm.set_color_scheme(Adw.ColorScheme.PREFER_DARK)

    def _refresh_source_index(self) -> None:
        # Walk every configured source and tell its provider to drop
        # cached state. Next probe rebuilds.
        for cfg in self._sources.configs():
            try:
                prov = self._sources.provider(cfg.id)
            except Exception:
                continue
            try:
                prov.invalidate_caches()
            except Exception:
                pass

    def _clear_local_watch_history(self) -> None:
        if self._active is None:
            return
        with db.transaction() as c:
            c.execute("DELETE FROM watch_state WHERE profile_id = ?",
                      (self._active.id,))

    def _clear_search_history(self) -> None:
        if self._active is None:
            return
        # The setting is stored as JSON; a missing key reads as empty,
        # so writing "[]" effectively clears it without a delete API.
        from .. import db
        db.set_setting(f"search.recent.{self._active.id}", db.to_json([]))

    def _on_display_size(self, size: str) -> None:
        win = self.get_root()
        if win is not None and hasattr(win, "set_display_size"):
            win.set_display_size(size)
        else:
            db.set_setting("display_size", size)

    def _sign_out(self, source_id: str) -> None:
        if self._active is None:
            return
        self._profiles.clear_credentials(self._active.id, source_id)
        self._refresh_sources()
