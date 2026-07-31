"""Add a new source. Two-step: server URL → sign in (Quick Connect by default).

The remote-friendly path skips text entry entirely after step 1 by
defaulting to Jellyfin's Quick Connect flow. Username/password lives
behind a "Use password instead" button on the second step.
"""

from __future__ import annotations

from gi.repository import Adw, GObject, Gtk

from .. import async_loop
from ..discovery import DiscoveredServer, JellyfinDiscovery
from ..models import AuthStatus, SourceConfig
from ..profile import Profile, ProfileManager
from ..providers import REGISTRY
from ..providers.jellyfin import JellyfinProvider
from ..source_manager import SourceManager
from ..widgets.quick_connect import QuickConnectView


class AddSourceDialog(Adw.Dialog):
    __gtype_name__ = "CouchAddSourceDialog"

    __gsignals__ = {
        "source-added": (GObject.SignalFlags.RUN_FIRST, None, (str,)),
    }

    def __init__(self, provider_id: str,
                 sources: SourceManager,
                 profiles: ProfileManager,
                 active_profile: Profile | None) -> None:
        super().__init__()
        self._provider_id = provider_id
        self._sources = sources
        self._profiles = profiles
        self._active_profile = active_profile
        self._provider: JellyfinProvider | None = None
        self._display_name = ""
        self._server_url = ""

        cls = REGISTRY[provider_id]
        self.set_title(f"Add {cls.display_name}")
        self.set_content_width(560)
        self.set_content_height(660)

        toolbar = Adw.ToolbarView()
        self.set_child(toolbar)
        toolbar.add_top_bar(Adw.HeaderBar())

        self._stack = Gtk.Stack()
        self._stack.set_transition_type(Gtk.StackTransitionType.SLIDE_LEFT_RIGHT)
        toolbar.set_content(self._stack)

        if provider_id == "jellyfin":
            self._stack.add_named(self._build_server_step(), "server")
            # Quick Connect + password steps are added on demand once
            # we have a server URL.
            self._stack.set_visible_child_name("server")
        elif provider_id == "grayjay":
            self._stack.add_named(self._build_plugin_step(), "plugin")
            self._stack.set_visible_child_name("plugin")
        else:
            page = Adw.PreferencesPage()
            group = Adw.PreferencesGroup()
            page.add(group)
            group.add(Adw.ActionRow(
                title="Not implemented yet",
                subtitle="This provider's setup flow is coming.",
            ))
            self._stack.add_named(page, "noop")

        self.connect("closed", self._on_closed)

    # ------------------------------------------------------------------
    # grayjay: pick a plugin
    # ------------------------------------------------------------------
    def _build_plugin_step(self) -> Adw.PreferencesPage:
        """Offer the first-party plugin list, plus any config URL.

        Plugins are fetched at runtime, never bundled; each carries its
        own license, so the row states it before the user commits.
        """
        from suite_providers.grayjay import OFFICIAL_SOURCES

        page = Adw.PreferencesPage()
        group = Adw.PreferencesGroup(
            title="Choose a plugin",
            description="Plugins are downloaded from the publisher when "
                        "you add them. FUTO's plugins are AGPL-3.0.",
        )
        page.add(group)
        for name, url in OFFICIAL_SOURCES.items():
            row = Adw.ActionRow(title=name, subtitle=url, activatable=True)
            row.connect("activated",
                        lambda _r, n=name, u=url: self._add_plugin(n, u))
            group.add(row)

        custom = Adw.PreferencesGroup(
            title="Or a plugin URL",
            description="Any Grayjay plugin config (.json) URL.")
        page.add(custom)
        self._plugin_url_row = Adw.EntryRow(title="Config URL")
        self._plugin_url_row.connect(
            "entry-activated",
            lambda r: self._add_plugin(r.get_text().strip().rsplit("/", 1)[-1],
                                       r.get_text().strip()))
        custom.add(self._plugin_url_row)
        return page

    def _add_plugin(self, name: str, url: str) -> None:
        """Install-on-first-use: record the source now, fetch when the
        aggregator first asks it for content."""
        if not url:
            return
        cfg = self._sources.add_source(
            "grayjay", display_name=name,
            config={"plugin_url": url, "plugin_name": name},
        )
        self.emit("source-added", cfg.id)
        self.close()

    # ------------------------------------------------------------------
    # step 1: server URL
    # ------------------------------------------------------------------

    def _build_server_step(self) -> Gtk.Widget:
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        outer.set_margin_top(24)
        outer.set_margin_bottom(24)
        outer.set_margin_start(36)
        outer.set_margin_end(36)

        title = Gtk.Label(label="Connect a Jellyfin Server")
        title.add_css_class("title-2")
        title.set_halign(Gtk.Align.CENTER)
        outer.append(title)

        explainer = Gtk.Label(
            label=(
                "Enter your Jellyfin server's address. We'll pair "
                "without typing your password using Quick Connect."
            ),
            xalign=0.5,
        )
        explainer.set_wrap(True)
        explainer.set_max_width_chars(50)
        explainer.add_css_class("dim-label")
        outer.append(explainer)

        page = Adw.PreferencesPage()
        page.set_vexpand(True)
        outer.append(page)

        group = Adw.PreferencesGroup()
        page.add(group)

        self._name_row = Adw.EntryRow(title="Display name")
        self._name_row.set_text("Home Jellyfin")
        group.add(self._name_row)

        self._url_row = Adw.EntryRow(title="Server URL (https://…)")
        group.add(self._url_row)

        # Discovered servers via mDNS appear here as one-tap pills so
        # the user doesn't have to type the URL.
        self._discovery_group = Adw.PreferencesGroup(
            title="Found on this network",
        )
        self._discovery_group.set_visible(False)
        page.add(self._discovery_group)
        self._discovery_rows: list[Adw.ActionRow] = []
        self._discovery = JellyfinDiscovery(self._on_server_found)
        self._discovery.start()

        self._server_status = Gtk.Label(label="")
        self._server_status.set_wrap(True)
        self._server_status.set_halign(Gtk.Align.CENTER)
        outer.append(self._server_status)

        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL,
                          spacing=12)
        actions.set_halign(Gtk.Align.CENTER)
        outer.append(actions)

        cancel = Gtk.Button(label="Cancel")
        cancel.add_css_class("pill")
        cancel.connect("clicked", lambda *_: self.close())
        actions.append(cancel)

        self._next_btn = Gtk.Button(label="Continue")
        self._next_btn.add_css_class("suggested-action")
        self._next_btn.add_css_class("pill")
        self._next_btn.connect("clicked", lambda *_: self._on_continue())
        actions.append(self._next_btn)

        return outer

    def _on_server_found(self, server: DiscoveredServer) -> None:
        # mDNS callbacks land here on the GLib loop. Render a pill row
        # the user can tap to fill the URL field.
        row = Adw.ActionRow(title=server.name, subtitle=server.url)
        row.set_activatable(True)
        row.add_suffix(Gtk.Image.new_from_icon_name("go-next-symbolic"))
        row.connect(
            "activated",
            lambda *_: self._url_row.set_text(server.url),
        )
        self._discovery_group.add(row)
        self._discovery_rows.append(row)
        self._discovery_group.set_visible(True)

    def _on_continue(self) -> None:
        name = self._name_row.get_text().strip() or "Jellyfin"
        url = self._url_row.get_text().strip().rstrip("/")
        if not url:
            self._server_status.set_text("Enter a server URL.")
            return
        if not (url.startswith("http://") or url.startswith("https://")):
            url = f"http://{url}"

        self._display_name = name
        self._server_url = url

        # Spin up a probe provider so QuickConnectView has something
        # to call. We won't persist this until the auth completes.
        self._provider = JellyfinProvider()
        self._provider.configure(SourceConfig(
            id="probe", provider="jellyfin",
            display_name=name, config={"server_url": url},
        ))

        self._next_btn.set_sensitive(False)
        self._server_status.set_text("Reaching the server…")

        async def _go():
            return await self._provider.quick_connect_enabled()

        async_loop.run_async(
            _go(),
            on_result=self._on_qc_status,
            on_error=lambda exc: self._on_server_error(exc),
        )

    def _on_qc_status(self, enabled: bool) -> None:
        self._next_btn.set_sensitive(True)
        self._server_status.set_text("")
        if enabled:
            self._enter_quick_connect()
        else:
            # QC isn't available; jump straight to password.
            self._enter_password()

    def _on_server_error(self, exc: BaseException) -> None:
        self._next_btn.set_sensitive(True)
        self._server_status.set_text(f"Couldn't reach the server: {exc}")

    # ------------------------------------------------------------------
    # step 2a: Quick Connect
    # ------------------------------------------------------------------

    def _enter_quick_connect(self) -> None:
        if self._stack.get_child_by_name("quick_connect") is None:
            assert self._provider is not None
            view = QuickConnectView(
                self._provider,
                server_label=self._server_url,
            )
            view.connect("authenticated", self._on_authenticated)
            view.connect("use-password",
                         lambda *_: self._enter_password())
            view.connect("cancelled", lambda *_: self.close())
            self._stack.add_named(view, "quick_connect")
        self._stack.set_visible_child_name("quick_connect")

    # ------------------------------------------------------------------
    # step 2b: password fallback
    # ------------------------------------------------------------------

    def _enter_password(self) -> None:
        if self._stack.get_child_by_name("password") is None:
            self._stack.add_named(self._build_password_view(), "password")
        self._stack.set_visible_child_name("password")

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

        page = Adw.PreferencesPage()
        page.set_vexpand(True)
        outer.append(page)
        group = Adw.PreferencesGroup()
        page.add(group)

        self._user_row = Adw.EntryRow(title="Username")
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
        back.connect("clicked", lambda *_: self._enter_quick_connect())
        actions.append(back)

        self._submit_btn = Gtk.Button(label="Sign in")
        self._submit_btn.add_css_class("suggested-action")
        self._submit_btn.add_css_class("pill")
        self._submit_btn.connect("clicked", lambda *_: self._submit_password())
        actions.append(self._submit_btn)

        return outer

    def _submit_password(self) -> None:
        if self._provider is None:
            return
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
        cfg = self._sources.add_source(
            "jellyfin", display_name=self._display_name,
            config={"server_url": self._server_url},
        )
        if self._active_profile is not None:
            self._profiles.set_credentials(
                self._active_profile.id, cfg.id, status.credentials,
            )
        else:
            # First-run: no profile exists yet. Hold the sign-in so the
            # profile the user creates next owns it — without this the
            # user is asked to sign in twice (setup, then again after
            # picking their new profile).
            self._profiles.stash_pending_credentials(
                cfg.id, status.credentials,
            )
        self.emit("source-added", cfg.id)
        self.close()

    def _on_closed(self, *_a) -> None:
        if getattr(self, "_discovery", None) is not None:
            self._discovery.stop()
            self._discovery = None
        if self._provider is not None:
            provider = self._provider
            self._provider = None
            async def _go():
                await provider.close()
            async_loop.run_async(_go())
