"""Home screen — vertical scroll of horizontal rails.

Top of the stack: Continue Watching. Then library rails per content
type per source. Bottom: a small Apps row stub for external services
(populated later).

If the active profile has zero credentials across configured sources,
we surface an Adw.Banner at the top with a one-click jump into Sign In.
"""

from __future__ import annotations

from gi.repository import Adw, Gdk, GLib, GObject, Gtk

from .. import input as input_
from .. import providers
from ..providers import AuthKind
from ..aggregator import ContentAggregator
from ..models import ContentType, MediaItem
from ..profile import Profile, ProfileManager
from ..source_manager import SourceManager
from ..watchlist import WatchlistStore
from ..widgets.rail import CouchRail


class HomePage(Adw.NavigationPage):
    __gtype_name__ = "CouchHomePage"

    __gsignals__ = {
        "item-activated":   (GObject.SignalFlags.RUN_FIRST, None, (object,)),
        # Continue Watching plays straight away — see _on_resume.
        "play-requested":   (GObject.SignalFlags.RUN_FIRST, None, (object,)),
        "search-requested": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "library-requested": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "switch-profile-requested":
            (GObject.SignalFlags.RUN_FIRST, None, ()),
        "settings-requested":
            (GObject.SignalFlags.RUN_FIRST, None, ()),
        "sign-in-requested":
            (GObject.SignalFlags.RUN_FIRST, None, (str,)),
    }

    def __init__(self, aggregator: ContentAggregator,
                 sources: SourceManager,
                 profiles: ProfileManager,
                 watchlist: WatchlistStore,
                 profile: Profile,
                 subscriptions=None) -> None:
        super().__init__(title=profile.name or "Home")
        self._agg = aggregator
        self._sources = sources
        self._profiles = profiles
        self._watchlist = watchlist
        self._profile = profile
        self._subscriptions = subscriptions

        self._toasts = Adw.ToastOverlay()
        self.set_child(self._toasts)

        toolbar = Adw.ToolbarView()
        self._toasts.set_child(toolbar)

        # No Adw.HeaderBar on home — TV doesn't need a window chrome
        # bar. Action buttons live as a slim row above the rails.
        action_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL,
                             spacing=8)
        action_row.add_css_class("couch-home-actions")
        action_row.set_margin_top(12)
        action_row.set_margin_start(48)
        action_row.set_margin_end(48)
        action_row.set_margin_bottom(8)

        search_btn = Gtk.Button(icon_name="system-search-symbolic")
        search_btn.add_css_class("flat")
        search_btn.add_css_class("circular")
        search_btn.set_tooltip_text("Search (/)")
        search_btn.connect("clicked",
                           lambda *_: self.emit("search-requested"))
        action_row.append(search_btn)

        library_btn = Gtk.Button()
        library_btn.set_child(Adw.ButtonContent(
            label="Library",
            icon_name="view-grid-symbolic",
        ))
        library_btn.add_css_class("pill")
        library_btn.connect("clicked",
                            lambda *_: self.emit("library-requested"))
        action_row.append(library_btn)

        refresh_btn = Gtk.Button(icon_name="view-refresh-symbolic")
        refresh_btn.add_css_class("flat")
        refresh_btn.add_css_class("circular")
        refresh_btn.set_tooltip_text("Refresh rails")
        refresh_btn.connect("clicked", lambda *_: self.reload_rails())
        action_row.append(refresh_btn)

        # Spacer pushes the right-side buttons to the edge.
        spacer = Gtk.Box()
        spacer.set_hexpand(True)
        action_row.append(spacer)

        switch_btn = Gtk.Button(icon_name="system-users-symbolic")
        switch_btn.add_css_class("flat")
        switch_btn.add_css_class("circular")
        switch_btn.set_tooltip_text("Switch profile")
        switch_btn.connect("clicked",
                           lambda *_: self.emit("switch-profile-requested"))
        action_row.append(switch_btn)

        settings_btn = Gtk.Button(icon_name="emblem-system-symbolic")
        settings_btn.add_css_class("flat")
        settings_btn.add_css_class("circular")
        settings_btn.set_tooltip_text("Settings")
        settings_btn.connect("clicked",
                             lambda *_: self.emit("settings-requested"))
        action_row.append(settings_btn)

        toolbar.add_top_bar(action_row)
        self._topbar_keys(action_row)

        # Banner for sign-in needed; sits between the action row and content.
        self._banner = Adw.Banner()
        self._banner.set_revealed(False)
        toolbar.add_top_bar(self._banner)

        # Separate banner for source-reachability errors (network down,
        # server unreachable). Distinct from the sign-in banner so the
        # two messages don't fight for the slot.
        self._error_banner = Adw.Banner()
        self._error_banner.set_revealed(False)
        self._error_banner.set_button_label("Retry")
        #: ("retry", None) or ("sign-in", source_id) — set by
        #: _maybe_show_empty when it picks the banner's message.
        self._error_banner_action: tuple[str, str | None] = ("retry", None)
        self._error_banner.connect(
            "button-clicked", self._on_error_banner_clicked,
        )
        toolbar.add_top_bar(self._error_banner)
        self._topbar_keys(self._banner)
        self._topbar_keys(self._error_banner)

        # Stack toggles between the rails (when at least one populates)
        # and a friendly empty state for fresh setups.
        self._content_stack = Gtk.Stack()
        toolbar.set_content(self._content_stack)

        self._scroller = Gtk.ScrolledWindow()
        self._scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self._content_stack.add_named(self._scroller, "rails")
        scroller = self._scroller

        self._rails_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,
                                  spacing=8)
        self._rails_box.set_margin_top(16)
        self._rails_box.set_margin_bottom(48)
        scroller.set_child(self._rails_box)
        # CouchRail.align_focus owns vertical positioning (rail
        # centered, heading visible, neighbours peeking); the
        # viewport's scroll-just-enough default fights it and strands
        # rail headings offscreen (QA 2026-08-01 findings 2-4).
        vp = scroller.get_first_child()
        if isinstance(vp, Gtk.Viewport):
            vp.set_scroll_to_focus(False)
        # At the bottom-most focusable rail, a further Down has nowhere
        # to go; the scroller's keynav-failed fallback then grabs focus
        # for itself (tile ring swaps to the default focus style) and
        # tries to scroll. Trap it: Down past the end is a clean no-op.
        # Up is NOT trapped — that's the route into the header bar.
        scroller.connect(
            "keynav-failed",
            lambda _w, direction: direction == Gtk.DirectionType.DOWN,
        )
        # Belt-and-suspenders for the same class of bug (QA 2026-08-01
        # finding 5): if focus ever lands on a scroller/viewport — a
        # widget with no visible focus indicator, leaving the user
        # lost — hand it straight back to the last focused tile.
        self._last_tile: Gtk.Widget | None = None

        def _watch_focus(win, _pspec):
            fw = win.get_focus()
            from ..widgets.tile import CouchTile
            if isinstance(fw, CouchTile) and fw.is_ancestor(self):
                self._last_tile = fw
            elif (isinstance(fw, (Gtk.ScrolledWindow, Gtk.Viewport))
                  or fw is None) and self._last_tile is not None:
                # Reclaim ONLY while home is the visible page: during a
                # push, focus goes None transiently and reclaiming here
                # yanked it back to a hidden tile — typed text vanished
                # and Return re-activated the covered tile.
                nav = self.get_ancestor(Adw.NavigationView)
                if nav is None or nav.get_visible_page() is self:
                    from gi.repository import GLib as _glib
                    _glib.idle_add(self._reclaim_focus, win)

        def _on_root(*_a):
            root = self.get_root()
            if root is not None and not getattr(self, "_focus_watched", False):
                self._focus_watched = True
                root.connect("notify::focus-widget", _watch_focus)

        self.connect("map", _on_root)

        self._empty = Adw.StatusPage(
            icon_name="video-display-symbolic",
            title="Nothing here yet",
            description=(
                "Sign in to a source from Settings, or use the banner "
                "above when one's available."
            ),
        )
        self._empty.set_vexpand(True)
        empty_btn = Gtk.Button(label="Open Settings")
        empty_btn.add_css_class("pill")
        empty_btn.add_css_class("suggested-action")
        empty_btn.set_halign(Gtk.Align.CENTER)
        empty_btn.connect("clicked",
                          lambda *_: self.emit("settings-requested"))
        self._empty.set_child(empty_btn)
        self._content_stack.add_named(self._empty, "empty")

        self._content_stack.set_visible_child_name("rails")

        self._build_rails()
        self._refresh_banner()

        # When credentials change (e.g. user signs in from settings),
        # reload the rails and re-evaluate the banner.
        profiles.connect("profiles-changed", lambda *_: self._refresh_banner())
        sources.connect("sources-changed", lambda *_: self._refresh_banner())
        watchlist.connect(
            "watchlist-changed",
            lambda _s, pid: self._on_watchlist_changed(pid),
        )

        input_.attach(self, self._on_action)

    # ------------------------------------------------------------------
    # banner
    # ------------------------------------------------------------------

    def _refresh_banner(self) -> None:
        configs = self._sources.enabled_configs()
        if not configs:
            self._banner.set_revealed(False)
            return
        # Find the first source the active profile is NOT signed into.
        unauth: str | None = None
        unauth_name: str | None = None
        any_signed_in = False
        for cfg in configs:
            if providers.auth_kind(cfg.provider) is AuthKind.NONE:
                continue        # nothing to sign in to
            creds = self._profiles.credentials_for(
                self._profile.id, cfg.id) or {}
            if creds.get("access_token"):
                any_signed_in = True
            elif unauth is None:
                unauth = cfg.id
                unauth_name = cfg.display_name

        if any_signed_in or unauth is None:
            self._banner.set_revealed(False)
            return

        self._banner.set_title(
            f"Sign in to {unauth_name} to see content for {self._profile.name}."
        )
        self._banner.set_button_label("Sign in")
        # Reset the existing handler, if any, before reconnecting.
        try:
            self._banner.disconnect_by_func(self._on_banner_clicked)
        except TypeError:
            pass
        self._banner_target = unauth
        self._banner.connect("button-clicked", self._on_banner_clicked)
        self._banner.set_revealed(True)

    def _on_banner_clicked(self, _banner) -> None:
        if getattr(self, "_banner_target", None):
            self.emit("sign-in-requested", self._banner_target)

    def _reclaim_focus(self, win) -> bool:
        """Restore focus to the last tile — but only if focus is still
        nowhere useful. grab_focus() drops focus to None for an instant,
        so an unconditional restore raced every deliberate focus move
        and snapped the selection back to where it came from (the
        "stuck selection" field report, 2026-08-02)."""
        current = win.get_focus()
        if current is None or isinstance(
            current, (Gtk.ScrolledWindow, Gtk.Viewport)
        ):
            tile = self._last_tile
            if tile is None or tile.get_root() is None:
                # A rail repopulating drops the focused tile out of the
                # tree; restoring it then focuses nothing and the whole
                # UI goes dead. Fall back to a tile that still exists.
                tile = self._first_rail_tile()
            if tile is not None:
                tile.grab_focus()
        return False

    def _on_resume(self, _rail, item: MediaItem) -> None:
        """Continue Watching plays immediately.

        "Resume should be sacred": the most-used action on a TV is
        picking up what you were watching, and a detail page in the way
        costs an extra press every single time. Everything else on the
        home screen still goes to the detail page, where choosing is
        the point.
        """
        self.emit("play-requested", item)

    def _on_rail_key(self, _ctrl, keyval, _keycode, _state,
                     rail: CouchRail) -> bool:
        """Up/Down moves between rails, landing on each rail's
        remembered tile.

        Geometric focus movement only considers what is currently on
        screen, so once a rail was scrolled along, its neighbours had
        no candidate at that horizontal position and Up/Down simply
        stopped working — the selection appeared stuck (field report
        2026-08-02). Leaving the rail stack (up from the first rail) is
        still left to GTK so the top bars stay reachable.
        """
        if keyval in (Gdk.KEY_Up, Gdk.KEY_KP_Up):
            step = -1
        elif keyval in (Gdk.KEY_Down, Gdk.KEY_KP_Down):
            step = 1
        else:
            return False
        visible = [r for r in getattr(self, "_rails", []) if r.get_visible()]
        if rail not in visible:
            return False
        index = visible.index(rail) + step
        if index >= len(visible):
            apps = getattr(self, "_apps_first_tile", None)
            return bool(apps is not None and apps.grab_focus())
        if index < 0:
            return False
        target = visible[index].focus_memory() or visible[index].first_tile()
        return bool(target is not None and target.grab_focus())

    def _topbar_keys(self, widget: Gtk.Widget) -> None:
        """Down out of a top bar enters the rails at a known place.

        Geometric focus movement picked whatever happened to sit under
        the pressed button — from the "Couldn't reach …" banner's Retry
        that was a tile partway into some lower rail (field report
        2026-08-02).
        """
        ctrl = Gtk.EventControllerKey()
        ctrl.connect("key-pressed", self._on_topbar_key)
        widget.add_controller(ctrl)

    def _on_topbar_key(self, _ctrl, keyval, _keycode, _state) -> bool:
        if keyval not in (Gdk.KEY_Down, Gdk.KEY_KP_Down):
            return False
        tile = self._first_rail_tile()
        return bool(tile is not None and tile.grab_focus())

    def _first_rail_tile(self) -> Gtk.Widget | None:
        for rail in getattr(self, "_rails", []):
            if not rail.get_visible():
                continue
            tile = rail.first_tile()
            if tile is not None:
                return tile
        return None

    def reload_rails(self) -> None:
        """Re-fetch rail content (e.g. after sign-in)."""
        for rail in self._rails:
            rail.reload()
        self._refresh_banner()

    def show_toast(self, message: str, *, timeout: int = 4) -> None:
        self._toasts.add_toast(Adw.Toast(title=message, timeout=timeout))

    def save_scroll(self) -> float:
        adj = self._scroller.get_vadjustment()
        return adj.get_value() if adj else 0.0

    def restore_scroll(self, value: float) -> None:
        from gi.repository import GLib
        # Defer until after the layout has settled; rails populate
        # asynchronously so the adjustment's upper limit may still be
        # growing.
        def _apply():
            adj = self._scroller.get_vadjustment()
            if adj is not None:
                adj.set_value(min(value, max(0.0, adj.get_upper() - adj.get_page_size())))
            return False
        GLib.timeout_add(100, _apply)

    def _on_error_banner_clicked(self, _banner) -> None:
        action, source_id = self._error_banner_action
        if action == "sign-in" and source_id:
            self.emit("sign-in-requested", source_id)
        else:
            self.reload_rails()

    def _maybe_show_empty(self) -> None:
        # Rails hide themselves when empty; if every rail is invisible,
        # the user is staring at a blank page — show an Adw.StatusPage
        # pointing them at Settings.
        any_visible = any(r.get_visible() for r in self._rails)
        self._content_stack.set_visible_child_name(
            "rails" if any_visible else "empty",
        )
        # Surface any source errors collected during the rail loaders.
        errs = getattr(self._agg, "source_errors", {}) or {}
        kinds = getattr(self._agg, "source_error_kinds", {}) or {}

        def _name(sid: str) -> str:
            cfg = self._sources.config(sid)
            return cfg.display_name if cfg else sid

        # A rejected token is not an unreachable server. Saying
        # "Couldn't reach X" sends the user to check their network and
        # hammer a Retry that can never succeed; what they need is to
        # sign in again.
        expired = [sid for sid in errs if kinds.get(sid) == "auth"]
        unreachable = [sid for sid in errs if kinds.get(sid) != "auth"]
        if expired:
            names = ", ".join(_name(sid) for sid in expired)
            self._error_banner.set_title(
                f"{names} needs you to sign in again")
            self._error_banner.set_button_label("Sign in")
            self._error_banner_action = ("sign-in", expired[0])
            self._error_banner.set_revealed(True)
        elif unreachable:
            names = ", ".join(_name(sid) for sid in unreachable)
            self._error_banner.set_title("Couldn't reach " + names)
            self._error_banner.set_button_label("Retry")
            self._error_banner_action = ("retry", None)
            self._error_banner.set_revealed(True)
        else:
            self._error_banner.set_revealed(False)

    # ------------------------------------------------------------------
    # rails
    # ------------------------------------------------------------------

    _RAIL_LOAD_SETTLE_MS = 1500

    _APP_PLACEHOLDERS = (
        ("Netflix", "applications-multimedia-symbolic"),
        ("Hulu", "applications-multimedia-symbolic"),
        ("Disney+", "applications-multimedia-symbolic"),
        ("Max", "applications-multimedia-symbolic"),
        ("Prime Video", "applications-multimedia-symbolic"),
        ("Apple TV+", "applications-multimedia-symbolic"),
        ("Paramount+", "applications-multimedia-symbolic"),
        ("Peacock", "applications-multimedia-symbolic"),
    )

    def _rail_enabled(self, key: str) -> bool:
        from .. import db as _db
        return (_db.get_setting(f"home.rail.{key}") or "1") != "0"

    def _build_rails(self) -> None:
        self._rails: list[CouchRail] = []

        cw = CouchRail(
            "Continue Watching",
            orientation="backdrop",
            loader=lambda: self._agg.continue_watching(self._profile),
        )
        cw.connect("item-activated", self._on_resume)
        self._rails_box.append(cw)
        self._rails.append(cw)

        # The rail that justifies subscriptions: one merged, newest-first
        # shelf across every plugin source, because you follow creators
        # rather than sources (docs/subscriptions.md).
        async def _load_subscriptions():
            subs = self._subscriptions.list(self._profile.id)
            if not subs:
                return []
            return await self._agg.subscription_feed(
                self._profile, subs, limit=24)

        if self._subscriptions is not None:
            self._subs_rail = CouchRail(
                "New from your subscriptions",
                orientation="backdrop",
                loader=_load_subscriptions,
            )
            self._subs_rail.connect("item-activated", self._forward)
            self._rails_box.append(self._subs_rail)
            self._rails.append(self._subs_rail)
            self._subscriptions.connect(
                "subscriptions-changed",
                lambda _s, pid: (self._subs_rail.reload()
                                 if pid == self._profile.id else None))
        else:
            self._subs_rail = None

        async def _load_watchlist():
            # Saved before a cap was set or lowered; check again.
            return [it for it in self._watchlist.list(self._profile.id)
                    if self._profile.allows(it)]

        if self._rail_enabled("watchlist"):
            self._watchlist_rail = CouchRail(
                "Watchlist",
                orientation="poster",
                loader=_load_watchlist,
            )
            self._watchlist_rail.connect("item-activated", self._forward)
            self._rails_box.append(self._watchlist_rail)
            self._rails.append(self._watchlist_rail)
        else:
            self._watchlist_rail = None

        if self._rail_enabled("recently_added"):
            recently_added = CouchRail(
                "Recently Added",
                orientation="poster",
                loader=lambda: self._agg.recently_added(self._profile, limit=24),
            )
            recently_added.connect("item-activated", self._forward)
            self._rails_box.append(recently_added)
            self._rails.append(recently_added)

        if self._rail_enabled("trending"):
            trending = CouchRail(
                "Trending This Week",
                orientation="poster",
                loader=lambda: self._agg.trending(self._profile, limit=24),
            )
            trending.connect("item-activated", self._on_trending_activated)
            self._rails_box.append(trending)
            self._rails.append(trending)

        if self._rail_enabled("suggested"):
            suggested = CouchRail(
                "Suggested for You",
                orientation="poster",
                loader=lambda: self._agg.trakt_recommendations(
                    self._profile, limit=24,
                ),
            )
            suggested.connect("item-activated", self._on_trending_activated)
            self._rails_box.append(suggested)
            self._rails.append(suggested)

        if self._rail_enabled("trakt_watchlist"):
            trakt_wl = CouchRail(
                "Your Trakt Watchlist",
                orientation="poster",
                loader=lambda: self._agg.trakt_watchlist(
                    self._profile, limit=24,
                ),
            )
            trakt_wl.connect("item-activated", self._on_trending_activated)
            self._rails_box.append(trakt_wl)
            self._rails.append(trakt_wl)

        if self._rail_enabled("trakt_history"):
            trakt_history = CouchRail(
                "Recently Watched on Trakt",
                orientation="poster",
                loader=lambda: self._agg.trakt_history(
                    self._profile, limit=24,
                ),
            )
            trakt_history.connect("item-activated", self._on_trending_activated)
            self._rails_box.append(trakt_history)
            self._rails.append(trakt_history)

        if self._rail_enabled("taste"):
            self._taste_rail = CouchRail(
                "More like what you watch",
                orientation="poster",
                loader=self._load_taste,
            )
            self._taste_rail.connect("item-activated", self._forward)
            self._rails_box.append(self._taste_rail)
            self._rails.append(self._taste_rail)
        else:
            self._taste_rail = None

        for ctype, title in [
            (ContentType.MOVIE, "Movies"),
            (ContentType.SHOW, "Shows"),
            (ContentType.MUSIC_ALBUM, "Music"),
        ]:
            rail = CouchRail(
                title,
                orientation="poster",
                loader=lambda t=ctype: self._agg.list_library(
                    self._profile, t, limit=24,
                ),
            )
            rail.connect("item-activated", self._forward)
            self._rails_box.append(rail)
            self._rails.append(rail)

        # One rail per feed source (Grayjay plugins: PeerTube, Odysee,
        # …), named after the source. They sit below the library rails:
        # what you own comes first, then what each source is showing.
        # Merging them into one rail would lose both each source's
        # ordering and the attribution.
        for source_id, name in self._agg.feed_sources(self._profile):
            feed_rail = CouchRail(
                name,
                orientation="poster",
                loader=lambda sid=source_id: self._agg.feed(
                    self._profile, sid, limit=24,
                ),
            )
            feed_rail.connect("item-activated", self._forward)
            self._rails_box.append(feed_rail)
            self._rails.append(feed_rail)

        # Wire visibility tracking so we can flip to the empty state
        # when every rail comes back empty.
        for rail in self._rails:
            rail.connect("notify::visible", self._on_rail_visibility)
            ctrl = Gtk.EventControllerKey()
            ctrl.connect("key-pressed", self._on_rail_key, rail)
            rail.add_controller(ctrl)
        from gi.repository import GLib
        GLib.timeout_add(self._RAIL_LOAD_SETTLE_MS,
                         lambda: (self._maybe_show_empty(), False)[1])

        # Apps row: placeholders for commercial streaming services that
        # can't be integrated as native sources (DRM-bound). Wiring to
        # browser/Waydroid happens in Phase 6. User can hide via
        # Settings → Appearance.
        from .. import db as _db
        if (_db.get_setting("home.show_apps_row") or "1") != "0":
            self._build_apps_row()

    def _build_apps_row(self) -> None:
        section = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        title = Gtk.Label(label="Apps", xalign=0.0)
        title.add_css_class("couch-rail-title")
        section.append(title)

        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.NEVER)
        scroller.add_css_class("couch-rail-scroller")
        scroller.set_propagate_natural_height(True)
        scroller.set_min_content_height(180)
        section.append(scroller)

        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        scroller.set_child(row)

        self._apps_first_tile: Gtk.Widget | None = None
        for name, icon in self._APP_PLACEHOLDERS:
            tile = Gtk.Button()
            tile.add_css_class("couch-app-tile")
            # Insensitive tiles can't take focus, so the whole row was
            # visible but unreachable by D-pad (field report
            # 2026-08-03). Keep them focusable and say what's going on
            # when one is picked.
            tile.set_tooltip_text(f"{name} — coming soon")
            tile.connect(
                "clicked",
                lambda _b, n=name: self.show_toast(
                    f"{n} isn't available yet."),
            )

            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            box.set_halign(Gtk.Align.CENTER)
            box.set_valign(Gtk.Align.CENTER)
            box.set_margin_top(16)
            box.set_margin_bottom(16)
            box.set_margin_start(16)
            box.set_margin_end(16)
            tile.set_child(box)

            img = Gtk.Image.new_from_icon_name(icon)
            img.set_pixel_size(56)
            box.append(img)

            label = Gtk.Label(label=name)
            label.add_css_class("couch-app-name")
            box.append(label)

            row.append(tile)
            if self._apps_first_tile is None:
                self._apps_first_tile = tile

        # Up out of the apps row goes back to the last rail.
        ctrl = Gtk.EventControllerKey()
        ctrl.connect("key-pressed", self._on_apps_key)
        section.add_controller(ctrl)
        # Rails scroll themselves into view (CouchRail.align_focus) and
        # the viewport's automatic scroll-to-focus is off, so this row
        # needs to ask as well — otherwise focus lands on a tile that
        # is still below the fold.
        focus_ctrl = Gtk.EventControllerFocus()
        focus_ctrl.connect(
            "enter",
            lambda *_: GLib.timeout_add(
                50, lambda: (self._scroll_into_view(section), False)[1]),
        )
        section.add_controller(focus_ctrl)
        self._rails_box.append(section)

    def _scroll_into_view(self, widget: Gtk.Widget) -> None:
        adj = self._scroller.get_vadjustment()
        if adj is None:
            return
        ok, bounds = widget.compute_bounds(
            self._scroller.get_child() or self._scroller)
        if not ok:
            return
        # compute_bounds is view-relative; shift into content coords.
        y = bounds.get_y() + adj.get_value()
        adj.clamp_page(max(0.0, y - 8), y + bounds.get_height() + 8)

    def _on_apps_key(self, _ctrl, keyval, _keycode, _state) -> bool:
        if keyval not in (Gdk.KEY_Up, Gdk.KEY_KP_Up):
            return False
        visible = [r for r in getattr(self, "_rails", []) if r.get_visible()]
        if not visible:
            return False
        last = visible[-1]
        target = last.focus_memory() or last.first_tile()
        return bool(target is not None and target.grab_focus())

    def _on_watchlist_changed(self, profile_id: str) -> None:
        if profile_id == self._profile.id and self._watchlist_rail is not None:
            self._watchlist_rail.reload()

    async def _load_taste(self) -> list[MediaItem]:
        genre = await self._agg.top_genre(self._profile)
        if not genre:
            return []
        # Update the rail's title to reflect the genre on success.
        self._taste_rail._title_label.set_label(f"More {genre}")
        return await self._agg.by_genre(self._profile, genre, limit=24)

    def _on_trending_activated(self, _rail, tmdb_item: MediaItem) -> None:
        # Trending tiles are TMDB-only; resolve to a local source
        # before navigating. If no source has the title, surface a
        # toast — playing requires the item being in the user's
        # library.
        from .. import async_loop

        async def _resolve():
            return await self._agg.search(self._profile, tmdb_item.title)

        def _on_results(matches):
            for m in matches:
                if m.canonical_id and m.canonical_id == tmdb_item.canonical_id:
                    self.emit("item-activated", m)
                    return
            # Fall back: same year + same title.
            for m in matches:
                if (m.title.lower() == tmdb_item.title.lower()
                        and (not tmdb_item.year or m.year == tmdb_item.year)):
                    self.emit("item-activated", m)
                    return
            self.show_toast(
                f"“{tmdb_item.title}” isn't in your library yet."
            )

        async_loop.run_async(
            _resolve(),
            on_result=_on_results,
            on_error=lambda *_: self.show_toast(
                f"Couldn't search for “{tmdb_item.title}”"
            ),
        )

    def _on_rail_visibility(self, *_a) -> None:
        self._maybe_show_empty()

    def _forward(self, _rail, item: MediaItem) -> None:
        self.emit("item-activated", item)

    def _on_action(self, action: input_.Action) -> bool:
        if action is input_.Action.SEARCH:
            self.emit("search-requested")
            return True
        if action is input_.Action.INFO:
            # OK on Continue Watching plays immediately, so Info is how
            # you reach the detail page for the focused tile — the
            # usual 10-foot split between "play it" and "tell me about
            # it". Works on every rail, not just Continue Watching.
            tile = self._focused_tile()
            if tile is not None:
                self.emit("item-activated", tile.item)
                return True
            return False
        if action is input_.Action.HOME:
            return True
        return False

    def _focused_tile(self):
        from ..widgets.tile import CouchTile
        root = self.get_root()
        focus = root.get_focus() if root is not None else None
        while focus is not None:
            if isinstance(focus, CouchTile):
                return focus
            focus = focus.get_parent()
        return None
