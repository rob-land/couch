"""First-run setup wizard.

Three steps: name your household, add a Jellyfin source, create the
first profile. Designed to be cleared in 15 minutes by a non-developer
operating with a remote.
"""

from __future__ import annotations

from gi.repository import Adw, GObject, Gtk

from .. import async_loop, trakt
from .. import input as input_
from ..profile import ProfileManager
from ..source_manager import SourceManager


class SetupPage(Adw.NavigationPage):
    __gtype_name__ = "CouchSetupPage"

    __gsignals__ = {
        "setup-complete": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "add-jellyfin-requested":
            (GObject.SignalFlags.RUN_FIRST, None, ()),
        "create-profile-requested":
            (GObject.SignalFlags.RUN_FIRST, None, ()),
    }

    def __init__(self, sources: SourceManager,
                 profiles: ProfileManager) -> None:
        super().__init__(title="Welcome")
        input_.ensure_page_focus(self)
        self._sources = sources
        self._profiles = profiles

        toolbar = Adw.ToolbarView()
        self.set_child(toolbar)

        outer = Adw.StatusPage()
        outer.set_icon_name("video-display-symbolic")
        outer.set_title("Welcome to Couch")
        outer.set_description(
            "An open source 10-foot streaming shell. Two quick steps "
            "and you're watching."
        )
        outer.set_vexpand(True)
        toolbar.set_content(outer)

        actions = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        actions.set_halign(Gtk.Align.CENTER)

        self._add_source_btn = Gtk.Button(label="1. Connect a Jellyfin server")
        self._add_source_btn.add_css_class("suggested-action")
        self._add_source_btn.add_css_class("pill")
        self._add_source_btn.connect(
            "clicked",
            lambda *_: self.emit("add-jellyfin-requested"))
        actions.append(self._add_source_btn)

        self._create_profile_btn = Gtk.Button(label="2. Create a profile")
        self._create_profile_btn.add_css_class("pill")
        self._create_profile_btn.connect(
            "clicked",
            lambda *_: self.emit("create-profile-requested"))
        actions.append(self._create_profile_btn)

        # Optional Trakt connect step — only visible when creds are
        # configured AND a profile exists (need an id to attach the
        # token to).
        self._trakt_btn = Gtk.Button(label="Connect Trakt (optional)")
        self._trakt_btn.add_css_class("pill")
        self._trakt_btn.set_visible(False)
        self._trakt_btn.connect(
            "clicked", lambda *_: self._open_trakt_pair())
        actions.append(self._trakt_btn)

        self._finish_btn = Gtk.Button(label="Done")
        self._finish_btn.add_css_class("pill")
        self._finish_btn.connect(
            "clicked",
            lambda *_: self.emit("setup-complete"))
        actions.append(self._finish_btn)

        # Lower-key "skip the source step" link. Profile is still
        # required (the home page needs an active one), but a user
        # might want to add their server later — the home page shows
        # a sign-in banner when no source is configured.
        self._skip_source_btn = Gtk.Button(label="Skip — set up sources later")
        self._skip_source_btn.add_css_class("flat")
        self._skip_source_btn.set_margin_top(12)
        self._skip_source_btn.connect(
            "clicked",
            lambda *_: self.emit("setup-complete"))
        actions.append(self._skip_source_btn)

        outer.set_child(actions)

        sources.connect("sources-changed", lambda *_: self._refresh())
        profiles.connect("profiles-changed", lambda *_: self._refresh())
        self._refresh()

    def _refresh(self) -> None:
        has_source = bool(self._sources.configs())
        has_profile = self._profiles.has_any()
        # Reflect progress through enabled state and a checkmark.
        if has_source:
            self._add_source_btn.set_label("✓ Jellyfin connected")
        if has_profile:
            self._create_profile_btn.set_label("✓ Profile created")
        # Done lights up once a profile exists; source is optional
        # and can be added later via the home banner / settings.
        self._finish_btn.set_sensitive(has_profile)
        # Hide the skip link once they've set up a source — at that
        # point Done is the obvious primary action.
        self._skip_source_btn.set_visible(not has_source and has_profile)
        # Trakt step: visible when client creds AND we have a
        # profile to attach the token to AND that profile isn't
        # already connected.
        if has_profile and trakt.is_configured():
            first_profile = self._profiles.all_profiles()[0]
            already = trakt.stored_token(first_profile.id)
            self._trakt_btn.set_visible(not already)
            if already:
                self._trakt_btn.set_label("Trakt connected ✓")
        else:
            self._trakt_btn.set_visible(False)

    def _open_trakt_pair(self) -> None:
        if not self._profiles.has_any():
            return
        target = self._profiles.all_profiles()[0]

        dlg = Adw.AlertDialog(heading="Connect Trakt")
        dlg.set_body("Requesting a code…")
        dlg.add_response("cancel", "Cancel")
        dlg.set_default_response("cancel")
        dlg.set_close_response("cancel")
        state: dict = {"cancelled": False}
        dlg.connect("response", lambda *_: state.update(cancelled=True))
        dlg.present(self.get_root())

        async def _go():
            return await trakt.request_device_code()

        def _on_code(code: dict) -> None:
            if state["cancelled"]:
                return
            url = code.get("verification_url", "")
            user_code = code.get("user_code", "")
            dlg.set_body(
                f"Open {url} on any device and enter:\n\n"
                f"<b><big>{user_code}</big></b>"
            )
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
                trakt.store_token(target.id, token)
                self._refresh()
                dlg.close()

            async_loop.run_async(_poll(), on_result=_on_token,
                                 on_error=lambda exc: dlg.set_body(
                                     f"Couldn't connect: {exc}"))

        async_loop.run_async(_go(), on_result=_on_code,
                             on_error=lambda exc: dlg.set_body(
                                 f"Couldn't request a code: {exc}"))
