"""Main window — owns the navigation stack and wires pages together."""

from __future__ import annotations

import logging
from collections.abc import Callable

from gi.repository import Adw, Gio, GLib, Gtk

from . import db
from .aggregator import ContentAggregator
from .dialogs.add_source import AddSourceDialog
from .dialogs.edit_profile import EditProfileDialog
from .dialogs.pin_entry import PinEntryDialog
from . import providers
from .providers import AuthKind
from .dialogs.sign_in import SignInDialog
from .models import MediaItem
from .pages.detail import DetailPage
from .pages.home import HomePage
from .pages.library import LibraryPage
from .pages.playback import PlaybackPage
from .pages.profile_picker import ProfilePickerPage
from .pages.search import SearchPage
from .pages.settings import SettingsPage
from .pages.setup import SetupPage
from .profile import Profile, ProfileManager
from .source_manager import SourceManager
from .subscriptions import SubscriptionStore
from .watchlist import WatchlistStore

log = logging.getLogger(__name__)


class CouchWindow(Adw.ApplicationWindow):
    __gtype_name__ = "CouchWindow"

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.add_css_class("couch")
        self.set_default_size(1280, 720)
        self.set_title("Couch")
        # DB has to be open before we can read the persisted display
        # size; init is idempotent so calling it again below is a
        # no-op.
        db.init()
        self._apply_display_size(
            db.get_setting("display_size") or "default",
        )

        # Initialize state.
        db.init()
        self.profiles = ProfileManager()
        self.subscriptions = SubscriptionStore()
        self.sources = SourceManager()
        self.aggregator = ContentAggregator(self.sources, self.profiles)
        self.watchlist = WatchlistStore()

        # Top-level navigation view holds all pages.
        self.nav = Adw.NavigationView()
        self.set_content(self.nav)
        self.nav.connect("popped", self._on_page_popped)

        # Track the active home page so we can poke it after a sign-in.
        self._home_page: HomePage | None = None
        self._pin_dialog: PinEntryDialog | None = None

        # Window-level keyboard shortcuts.
        action = Gio.SimpleAction.new("show-help-overlay", None)
        action.connect("activate", self._show_help_overlay)
        self.add_action(action)

        settings_action = Gio.SimpleAction.new("open-settings", None)
        settings_action.connect(
            "activate",
            lambda *_: self._request_settings(self.profiles.active),
        )
        self.add_action(settings_action)

        # Top-of-stack: profile picker (or first-run setup).
        GLib.idle_add(self._present_initial)

    # ------------------------------------------------------------------
    # initial flow
    # ------------------------------------------------------------------

    def _present_initial(self) -> bool:
        if not self.sources.configs() and not self.profiles.has_any():
            self._push_setup()
            return False
        # Skip the picker for the last-active profile if it doesn't
        # need a PIN. Households where the same person watches most
        # nights benefit from one less screen between launch and
        # content; PIN-protected profiles still gate at the picker.
        last_id = db.get_setting("last_active_profile")
        if last_id:
            prof = self.profiles.get(last_id)
            if prof is not None and not self.profiles.needs_pin_to_enter(prof.id):
                self._enter_profile(prof)
                return False
        self._push_profile_picker()
        return False

    def _push_setup(self) -> None:
        page = SetupPage(self.sources, self.profiles)
        page.connect("add-jellyfin-requested",
                     lambda *_: self._open_add_source("jellyfin"))
        page.connect("create-profile-requested",
                     lambda *_: self._open_create_profile())
        page.connect("setup-complete",
                     lambda *_: self._after_setup())
        self.nav.replace([page])

    def _after_setup(self) -> None:
        self._push_profile_picker()

    # ------------------------------------------------------------------
    # profile flow
    # ------------------------------------------------------------------

    def _push_profile_picker(self) -> None:
        self._home_page = None
        page = ProfilePickerPage(self.profiles)
        page.connect("profile-chosen", self._on_profile_chosen)
        page.connect("manage-requested",
                     lambda *_: self._request_settings(None))
        page.connect("create-requested",
                     lambda *_: self._with_pin(
                         self.profiles.unlockers_to_manage(),
                         lambda _by: self._open_create_profile()))
        self.nav.replace([page])

    def _on_profile_chosen(self, _picker, profile: Profile) -> None:
        self._with_pin(self.profiles.unlockers_to_enter(profile.id),
                       lambda _by: self._enter_profile(profile))

    def _with_pin(self, unlockers: list[Profile],
                  then: Callable[[Profile | None], None]) -> None:
        """Run ``then`` once one of ``unlockers`` has entered their PIN,
        passing it who did; straight away with None if there are none."""
        if not unlockers:
            then(None)
            return
        if self._pin_dialog is not None:
            return      # e.g. the settings shortcut pressed twice
        dialog = PinEntryDialog(self.profiles, unlockers)
        self._pin_dialog = dialog

        def _on_closed(*_args) -> None:
            self._pin_dialog = None

        dialog.connect("closed", _on_closed)
        dialog.connect("verified", lambda _d, by: then(by))
        dialog.present(self)

    def _enter_profile(self, profile: Profile) -> None:
        self.profiles.set_active(profile.id)
        self._push_home(profile)

    # ------------------------------------------------------------------
    # main navigation
    # ------------------------------------------------------------------

    def _push_home(self, profile: Profile) -> None:
        home = HomePage(self.aggregator, self.sources, self.profiles,
                        self.watchlist, profile,
                        subscriptions=self.subscriptions)
        home.connect("item-activated", self._on_item_activated)
        home.connect("play-requested", lambda _h, it: self._open_playback(it))
        home.connect("search-requested",
                     lambda *_: self._push_search(profile))
        home.connect("library-requested",
                     lambda *_: self._push_library(profile))
        home.connect("switch-profile-requested",
                     lambda *_: self._switch_profile())
        home.connect("settings-requested",
                     lambda *_: self._request_settings(profile))
        home.connect("sign-in-requested",
                     lambda _h, sid: self._open_sign_in(sid))
        self._home_page = home
        self.nav.replace([home])

    def _push_search(self, profile: Profile) -> None:
        page = SearchPage(self.aggregator, profile)
        page.connect("item-activated", self._on_item_activated)
        self.nav.push(page)

    def _push_library(self, profile: Profile) -> None:
        page = LibraryPage(self.aggregator, profile)
        page.connect("item-activated", self._on_item_activated)
        self.nav.push(page)

    def _on_item_activated(self, _src, item: MediaItem) -> None:
        active = self.profiles.active
        if active is None or self._blocked(active, item):
            return
        # Tiles from Trending / Suggested / TMDB search have empty
        # provider_id but a canonical_id; if a local source actually
        # has the title, swap to that item so the Play button works
        # without the user picking a source.
        if not item.provider_id and item.canonical_id:
            async def _resolve():
                return await self.aggregator.all_matches(
                    active, item.canonical_id,
                )

            def _on_matches(matches):
                if matches:
                    self._push_detail_page(matches[0], active)
                else:
                    self._push_detail_page(item, active)

            from . import async_loop
            async_loop.run_async(
                _resolve(),
                on_result=_on_matches,
                on_error=lambda *_: self._push_detail_page(item, active),
            )
            return
        self._push_detail_page(item, active)

    def _push_detail_page(self, item: MediaItem, active: Profile) -> None:
        if self._home_page is not None:
            self._home_scroll = self._home_page.save_scroll()
        page = DetailPage(item, self.sources, self.profiles,
                          self.watchlist, active,
                          subscriptions=self.subscriptions)
        page.connect("play-requested",
                     lambda _p, it: self._open_playback(it))
        page.connect("item-activated",
                     lambda _p, it: self._on_item_activated(_p, it))
        page.connect("hidden",
                     lambda *_: self._restore_home_scroll())
        self.nav.push(page)

    def _restore_home_scroll(self) -> None:
        scroll = getattr(self, "_home_scroll", None)
        if self._home_page is not None and scroll is not None:
            self._home_page.restore_scroll(scroll)
            self._home_scroll = None

    def _blocked(self, profile: Profile, item: MediaItem) -> bool:
        """Last check before an item opens or plays. The lists are
        already filtered, but a page may be older than the cap."""
        if profile.allows(item):
            return False
        dialog = Adw.AlertDialog(
            heading="Not available on this profile",
            body=f"“{item.title}” isn't within {profile.name}'s "
                 "content rating.",
        )
        dialog.add_response("ok", "OK")
        dialog.present(self)
        return True

    def _open_playback(self, item: MediaItem,
                       sleep_deadline: float | None = None) -> None:
        active = self.profiles.active
        if active is None or self._blocked(active, item):
            return
        page = PlaybackPage(item, self.sources, self.profiles, active,
                            sleep_deadline=sleep_deadline)
        page.connect("exit-playback", self._exit_playback)
        page.connect("play-next", self._on_play_next)
        page.connect("progress-saved", self._on_progress_saved)
        self.nav.push(page)

    def _on_play_next(self, page, next_item: MediaItem) -> None:
        # Pop the finished playback page off the nav stack and push a
        # fresh one for the next episode.
        self.nav.pop()
        self._open_playback(next_item, sleep_deadline=page.sleep_deadline)

    def _exit_playback(self, _page) -> None:
        self.nav.pop()

    def _on_page_popped(self, _nav, page: Adw.NavigationPage) -> None:
        # The navigation view can pop by itself (mouse back button,
        # swipe); without this the player would keep running unseen.
        if isinstance(page, PlaybackPage):
            page.shutdown()

    def _on_progress_saved(self, _page) -> None:
        # Continue Watching / Up Next reflect new progress. Wait for
        # the provider to have it: reloading straight after the pop
        # raced the final report and could show the old position.
        if self._home_page is not None:
            self._home_page.reload_rails()
        visible = self.nav.get_visible_page()
        if isinstance(visible, DetailPage):
            visible.refresh_progress()

    def _switch_profile(self) -> None:
        self.profiles.clear_active()
        self._push_profile_picker()

    # ------------------------------------------------------------------
    # display size
    # ------------------------------------------------------------------

    DISPLAY_SIZES = ("small", "default", "large", "xl")

    def _apply_display_size(self, size: str) -> None:
        if size not in self.DISPLAY_SIZES:
            size = "default"
        for s in self.DISPLAY_SIZES:
            cls = f"couch-display-size-{s}"
            if s == size:
                self.add_css_class(cls)
            else:
                self.remove_css_class(cls)

    def set_display_size(self, size: str) -> None:
        if size not in self.DISPLAY_SIZES:
            return
        db.set_setting("display_size", size)
        self._apply_display_size(size)

    # ------------------------------------------------------------------
    # settings + dialogs
    # ------------------------------------------------------------------

    def _request_settings(self, profile: Profile | None) -> None:
        self._with_pin(
            self.profiles.unlockers_to_manage(),
            lambda by: self._open_settings(profile=profile, unlocked_by=by))

    def _open_settings(self, *, profile: Profile | None,
                       unlocked_by: Profile | None = None) -> None:
        page = SettingsPage(self.sources, self.profiles,
                            active_profile=profile)
        page.connect("add-source-requested",
                     lambda _p, pid: self._open_add_source(pid))
        page.connect("create-profile-requested",
                     lambda *_: self._open_create_profile())
        page.connect("edit-profile-requested",
                     lambda _p, prof: self._request_edit_profile(
                         prof, unlocked_by))
        page.connect("sign-in-requested",
                     lambda _p, sid: self._open_sign_in(sid))
        self.nav.push(page)

    def _open_add_source(self, provider_id: str) -> None:
        dialog = AddSourceDialog(provider_id, self.sources, self.profiles,
                                 self.profiles.active)
        dialog.connect(
            "source-added",
            lambda *_: self._after_credentials_change(
                "Source added — pulling content…",
            ),
        )
        dialog.present(self)

    def _open_sign_in(self, source_id: str) -> None:
        active = self.profiles.active
        if active is None:
            return
        cfg = self.sources.config(source_id)
        if cfg is not None and providers.auth_kind(
            cfg.provider
        ) is AuthKind.NONE:
            # Belt and braces: the UI no longer offers sign-in for
            # these, and the dialog is Jellyfin-specific, so never let
            # it be opened against another provider's config.
            log.debug("sign-in requested for account-less source %s",
                      source_id)
            return
        dialog = SignInDialog(self.sources, self.profiles, active, source_id)
        cfg = self.sources.config(source_id)
        name = cfg.display_name if cfg else "source"
        dialog.connect(
            "signed-in",
            lambda *_: self._after_credentials_change(
                f"Signed in to {name}",
            ),
        )
        dialog.present(self)

    def _after_credentials_change(self, toast: str | None = None) -> None:
        # Repopulate any visible home rails and refresh the banner.
        if self._home_page is not None:
            self._home_page.reload_rails()
            if toast:
                self._home_page.show_toast(toast)
        # Pop back to the home page if the user is staring at the settings
        # page after a successful sign-in — they probably want to go watch
        # something now.
        # (No-op if there's nothing to pop.)
        try:
            self.nav.pop()
        except Exception:
            pass

    def _open_create_profile(self) -> None:
        dialog = EditProfileDialog(self.profiles, None)
        dialog.connect("profile-saved", lambda *_: None)
        dialog.present(self)

    def _request_edit_profile(self, profile: Profile,
                              unlocked_by: Profile | None) -> None:
        # Don't ask twice for the PIN that just opened settings.
        unlockers = ([] if profile is unlocked_by
                     else self.profiles.unlockers_to_edit(profile.id))
        self._with_pin(unlockers,
                       lambda _by: self._open_edit_profile(profile))

    def _open_edit_profile(self, profile: Profile) -> None:
        dialog = EditProfileDialog(self.profiles, profile)
        dialog.connect("profile-saved", self._on_profile_edited)
        dialog.connect("profile-removed", self._on_profile_removed)
        dialog.present(self)

    def _on_profile_edited(self, _dialog, profile: Profile) -> None:
        if self._home_page is not None and profile is self.profiles.active:
            self._home_page.set_title(profile.name)
            self._home_page.reload_rails()

    def _on_profile_removed(self, _dialog, _profile_id: str) -> None:
        if self._home_page is not None and self.profiles.active is None:
            self._push_profile_picker()

    # ------------------------------------------------------------------
    # help overlay (keyboard shortcuts)
    # ------------------------------------------------------------------

    def _show_help_overlay(self, *_):
        try:
            builder = Gtk.Builder.new_from_resource(
                "/land/rob/couch/ui/help-overlay.ui")
            overlay = builder.get_object("help_overlay")
            overlay.set_transient_for(self)
            overlay.present()
        except Exception as exc:
            log.exception("help overlay failed")
