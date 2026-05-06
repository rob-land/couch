"""Sign in to an existing source for the active profile.

Defaults to Quick Connect (no typing). Falls back to username/password
on demand. Both views are remote-friendly: focusable buttons, big text,
no header-bar dependencies.
"""

from __future__ import annotations

from gi.repository import Adw, GObject, Gtk

from .. import async_loop
from ..models import AuthStatus
from ..profile import Profile, ProfileManager
from ..providers.jellyfin import JellyfinProvider
from ..source_manager import SourceManager
from ..widgets.quick_connect import QuickConnectView


class SignInDialog(Adw.Dialog):
    __gtype_name__ = "CouchSignInDialog"

    __gsignals__ = {
        "signed-in": (GObject.SignalFlags.RUN_FIRST, None, (str,)),
    }

    def __init__(self, sources: SourceManager,
                 profiles: ProfileManager,
                 profile: Profile,
                 source_id: str) -> None:
        super().__init__()
        self._sources = sources
        self._profiles = profiles
        self._profile = profile
        self._source_id = source_id

        cfg = sources.config(source_id)
        if cfg is None:
            raise KeyError(source_id)
        self._cfg = cfg

        self._provider = JellyfinProvider()
        self._provider.configure(cfg)

        self.set_title(f"Sign in to {cfg.display_name}")
        self.set_content_width(560)
        self.set_content_height(620)
        # Dialog stays open until QC succeeds or the user cancels;
        # disabling close-on-escape would be nicer but Adw.Dialog
        # doesn't expose that, so we just trap closes from our buttons.

        toolbar = Adw.ToolbarView()
        self.set_child(toolbar)
        toolbar.add_top_bar(Adw.HeaderBar())

        self._stack = Gtk.Stack()
        self._stack.set_transition_type(Gtk.StackTransitionType.SLIDE_LEFT_RIGHT)
        toolbar.set_content(self._stack)

        # Quick Connect lives in its own page so we can swap to a
        # password page without rebuilding state.
        server_label = (
            f"As {profile.name} on {cfg.config.get('server_url', '')}"
        )
        self._qc_view = QuickConnectView(self._provider,
                                         server_label=server_label)
        self._qc_view.connect("authenticated", self._on_authenticated)
        self._qc_view.connect("use-password",
                              lambda *_: self._stack.set_visible_child_name("password"))
        self._qc_view.connect("cancelled", lambda *_: self.close())
        self._stack.add_named(self._qc_view, "quick_connect")

        self._password_view = self._build_password_view()
        self._stack.add_named(self._password_view, "password")

        # Default to Quick Connect.
        self._stack.set_visible_child_name("quick_connect")

        # Make sure the provider's HTTP client is closed on dialog close.
        self.connect("closed", self._on_closed)

    # ------------------------------------------------------------------
    # password fallback
    # ------------------------------------------------------------------

    def _build_password_view(self) -> Gtk.Widget:
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        outer.set_margin_top(24)
        outer.set_margin_bottom(24)
        outer.set_margin_start(36)
        outer.set_margin_end(36)

        title = Gtk.Label(label="Sign in with a password")
        title.add_css_class("title-2")
        title.set_halign(Gtk.Align.CENTER)
        outer.append(title)

        creds = self._profiles.credentials_for(
            self._profile.id, self._source_id) or {}

        page = Adw.PreferencesPage()
        page.set_vexpand(True)
        outer.append(page)
        group = Adw.PreferencesGroup()
        page.add(group)

        self._user_row = Adw.EntryRow(title="Username")
        self._user_row.set_text(creds.get("username", ""))
        group.add(self._user_row)

        self._pw_row = Adw.PasswordEntryRow(title="Password")
        group.add(self._pw_row)

        self._pw_status = Gtk.Label(label="")
        self._pw_status.set_wrap(True)
        self._pw_status.set_halign(Gtk.Align.CENTER)
        outer.append(self._pw_status)

        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL,
                          spacing=12)
        actions.set_halign(Gtk.Align.CENTER)
        outer.append(actions)

        back = Gtk.Button(label="Back to Quick Connect")
        back.add_css_class("pill")
        back.connect("clicked", lambda *_:
                     self._stack.set_visible_child_name("quick_connect"))
        actions.append(back)

        self._submit_btn = Gtk.Button(label="Sign in")
        self._submit_btn.add_css_class("suggested-action")
        self._submit_btn.add_css_class("pill")
        self._submit_btn.connect("clicked", lambda *_: self._submit_password())
        actions.append(self._submit_btn)

        return outer

    def _submit_password(self) -> None:
        username = self._user_row.get_text().strip()
        password = self._pw_row.get_text()
        if not username:
            self._pw_status.set_text("Username is required.")
            return
        self._pw_status.set_text("Signing in…")
        self._submit_btn.set_sensitive(False)

        async def _go():
            return await self._provider.authenticate_password(username, password)

        async_loop.run_async(
            _go(),
            on_result=self._on_password_result,
            on_error=lambda exc: self._on_password_error(exc),
        )

    def _on_password_result(self, result: AuthStatus) -> None:
        self._submit_btn.set_sensitive(True)
        if not result.ok:
            self._pw_status.set_text(result.message or "Sign-in failed.")
            return
        self._on_authenticated(None, result)

    def _on_password_error(self, exc: BaseException) -> None:
        self._submit_btn.set_sensitive(True)
        self._pw_status.set_text(f"Error: {exc}")

    # ------------------------------------------------------------------
    # success
    # ------------------------------------------------------------------

    def _on_authenticated(self, _source, status: AuthStatus) -> None:
        if not status.ok or not status.credentials:
            return
        self._profiles.set_credentials(
            self._profile.id, self._source_id, status.credentials,
        )
        self.emit("signed-in", self._source_id)
        self.close()

    def _on_closed(self, *_a) -> None:
        async def _go():
            await self._provider.close()
        async_loop.run_async(_go())
