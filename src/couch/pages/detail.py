"""Content detail page.

Compact hero (poster + meta + actions side-by-side) so Play and
Watchlist are visible without scrolling on a 720p+ display. The
description is collapsed to a few lines with a "More" toggle; the
backdrop fades behind the hero for atmosphere. An episode rail
appears below for shows.
"""

from __future__ import annotations

from gi.repository import Adw, Gdk, GObject, Gtk

from .. import async_loop, metadata
from .. import input as input_
from ..models import ContentType, MediaItem
from ..profile import Profile, ProfileManager
from ..subscriptions import channel_from_item
from ..source_manager import SourceManager
from ..watchlist import WatchlistStore
from ..widgets import image_loader
from ..widgets.rail import CouchRail
from ..widgets.tile import CouchTile

# Description-truncation threshold. Roughly three to four lines at the
# detail-overview font size + page width.
_OVERVIEW_PREVIEW_CHARS = 280


_STEREO_LABELS = {
    "sbs-full": "3D · Full SBS",
    "sbs-half": "3D · Half SBS",
    "tab-full": "3D · Full Top-Bottom",
    "tab-half": "3D · Half Top-Bottom",
    "mvc": "3D · Blu-ray (MVC)",
    "mvhevc": "3D · MV-HEVC",
}


def _format_stereo(item: MediaItem) -> str:
    """Meta-line chip for stereoscopic items ('' when the item is 2D)."""
    if not item.stereo.format.is_stereo:
        return ""
    return _STEREO_LABELS.get(item.stereo.format.value, "3D")


def _format_runtime(seconds: int | None) -> str:
    if not seconds:
        return ""
    minutes, _ = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours}h {minutes}m"
    return f"{minutes}m"


class DetailPage(Adw.NavigationPage):
    __gtype_name__ = "CouchDetailPage"

    __gsignals__ = {
        "play-requested": (GObject.SignalFlags.RUN_FIRST, None, (object,)),
        "item-activated": (GObject.SignalFlags.RUN_FIRST, None, (object,)),
    }

    def __init__(self, item: MediaItem,
                 sources: SourceManager,
                 profiles: ProfileManager,
                 watchlist: WatchlistStore,
                 profile: Profile,
                 subscriptions=None) -> None:
        super().__init__(title=item.title)
        self._item = item
        self._sources = sources
        self._profiles = profiles
        self._watchlist = watchlist
        self._profile = profile
        self._subscriptions = subscriptions

        # ToastOverlay wraps the toolbar so add/remove watchlist
        # actions can surface a transient confirmation.
        self._toasts = Adw.ToastOverlay()
        self.set_child(self._toasts)

        toolbar = Adw.ToolbarView()
        self._toasts.set_child(toolbar)
        header = Adw.HeaderBar()
        header.set_show_end_title_buttons(False)
        header.set_show_start_title_buttons(False)
        toolbar.add_top_bar(header)

        scroller = Gtk.ScrolledWindow()
        toolbar.set_content(scroller)

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        outer.set_margin_bottom(48)
        scroller.set_child(outer)

        # Backdrop sits behind the hero as an atmospheric backdrop.
        # We use an overlay so the hero (poster + content) draws on
        # top of the backdrop without forcing a tall scroll region.
        hero_overlay = Gtk.Overlay()
        hero_overlay.set_size_request(-1, 520)
        outer.append(hero_overlay)

        self._backdrop = Gtk.Picture()
        self._backdrop.set_can_shrink(True)
        self._backdrop.set_content_fit(Gtk.ContentFit.COVER)
        self._backdrop.add_css_class("couch-detail-backdrop")
        self._backdrop.set_hexpand(True)
        self._backdrop.set_vexpand(True)
        hero_overlay.set_child(self._backdrop)

        # Darkening scrim improves text legibility over the backdrop.
        scrim = Gtk.Box()
        scrim.add_css_class("couch-detail-scrim")
        scrim.set_hexpand(True)
        scrim.set_vexpand(True)
        hero_overlay.add_overlay(scrim)

        hero = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=32)
        hero.set_margin_start(48)
        hero.set_margin_end(48)
        hero.set_margin_top(40)
        hero.set_margin_bottom(40)
        hero.set_valign(Gtk.Align.CENTER)
        hero_overlay.add_overlay(hero)

        # Poster card on the left.
        self._poster = Gtk.Picture()
        self._poster.set_can_shrink(True)
        self._poster.set_content_fit(Gtk.ContentFit.COVER)
        self._poster.add_css_class("couch-detail-poster")
        self._poster.set_size_request(280, 420)
        hero.append(self._poster)
        image_loader.fetch(item.poster_url or item.backdrop_url,
                           self._on_poster)
        image_loader.fetch(item.backdrop_url or item.poster_url,
                           self._on_backdrop)

        # Content column: title, meta, description, actions.
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        content.set_hexpand(True)
        content.set_valign(Gtk.Align.CENTER)
        hero.append(content)

        title_label = Gtk.Label(label=item.title, xalign=0.0)
        title_label.add_css_class("couch-detail-title")
        title_label.set_wrap(True)
        content.append(title_label)

        # TMDB-driven tagline (populated asynchronously when a token
        # is configured). Hidden until something arrives.
        self._tagline_label = Gtk.Label(label="", xalign=0.0)
        self._tagline_label.add_css_class("couch-detail-tagline")
        self._tagline_label.set_wrap(True)
        self._tagline_label.set_visible(False)
        content.append(self._tagline_label)

        self._meta_parts: list[str] = []
        if item.year:
            self._meta_parts.append(str(item.year))
        if item.rating:
            self._meta_parts.append(item.rating.value)
        runtime = _format_runtime(item.runtime_seconds)
        if runtime:
            self._meta_parts.append(runtime)
        stereo = _format_stereo(item)
        if stereo:
            self._meta_parts.append(stereo)
        self._meta_label = Gtk.Label(
            label=" · ".join(self._meta_parts) if self._meta_parts else "",
            xalign=0.0,
        )
        self._meta_label.add_css_class("couch-detail-meta")
        self._meta_label.set_visible(bool(self._meta_parts))
        content.append(self._meta_label)

        if item.genres:
            genre_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL,
                                spacing=8)
            genre_row.set_margin_bottom(4)
            for g in item.genres[:6]:  # cap visible
                tag = Gtk.Label(label=g)
                tag.add_css_class("couch-genre-tag")
                genre_row.append(tag)
            content.append(genre_row)

        if item.description:
            self._build_overview(content, item.description)

        # Cast / director line. Tucked below the overview where it
        # doesn't fight for attention; useful for "wait, who plays X?"
        cast_directors_text = self._cast_line()
        if cast_directors_text:
            cd_label = Gtk.Label(label=cast_directors_text, xalign=0.0)
            cd_label.add_css_class("couch-detail-cast")
            cd_label.set_wrap(True)
            cd_label.set_max_width_chars(80)
            content.append(cd_label)

        # FlowBox so buttons wrap to a second row at narrower content
        # widths instead of being clipped on the right edge.
        actions = Gtk.FlowBox()
        actions.set_max_children_per_line(8)
        actions.set_min_children_per_line(1)
        actions.set_selection_mode(Gtk.SelectionMode.NONE)
        actions.set_homogeneous(False)
        actions.set_column_spacing(12)
        actions.set_row_spacing(8)
        actions.set_margin_top(8)
        actions.add_css_class("couch-detail-actions")
        content.append(actions)

        # Active item for playback. Defaults to the item we were
        # constructed with; the multi-source picker (built lazily
        # below) can swap to a different source's MediaItem.
        self._active_item = item
        self._all_matches: list[MediaItem] = []

        play_label = self._play_label()
        self._play_btn = Gtk.Button(label=play_label)
        self._play_btn.add_css_class("suggested-action")
        self._play_btn.add_css_class("couch-play-button")
        self._play_btn.connect(
            "clicked",
            lambda *_: self.emit("play-requested", self._active_item),
        )
        actions.append(self._play_btn)
        input_.ensure_page_focus(self, lambda: self._play_btn)

        # Source picker — built lazily once aggregator returns
        # multiple matches for this canonical_id. Hidden by default.
        self._source_picker = Gtk.MenuButton()
        self._source_picker.add_css_class("pill")
        self._source_picker.set_visible(False)
        actions.append(self._source_picker)
        # Hide its FlowBoxChild in lockstep: a visible-but-empty cell
        # swallowed the first Right press out of the play button.
        _picker_cell = self._source_picker.get_parent()
        _picker_cell.set_visible(False)
        self._source_picker.bind_property(
            "visible", _picker_cell, "visible",
            GObject.BindingFlags.SYNC_CREATE)

        self._watchlist_btn = Gtk.Button()
        self._watchlist_btn.add_css_class("pill")
        self._watchlist_btn.connect("clicked",
                                    lambda *_: self._toggle_watchlist())
        actions.append(self._watchlist_btn)
        self._refresh_watchlist_btn()

        # Trailer slot — lights up when TMDB returns a YouTube key.
        self._trailer_btn = Gtk.Button(label="Trailer")
        self._trailer_btn.add_css_class("pill")
        self._trailer_btn.set_sensitive(False)
        self._trailer_btn.set_tooltip_text(
            "No trailer found (configure a TMDB token in Settings)"
        )
        self._trailer_btn.connect(
            "clicked", lambda *_: self._open_trailer())
        self._trailer_url: str | None = None
        actions.append(self._trailer_btn)
        # An insensitive button still occupies a grid cell and stops
        # rightward traversal dead, so "Watched" became unreachable.
        # Hide the whole cell until a trailer actually turns up.
        _trailer_cell = self._trailer_btn.get_parent()
        _trailer_cell.set_visible(False)
        self._trailer_btn.bind_property(
            "sensitive", _trailer_cell, "visible",
            GObject.BindingFlags.SYNC_CREATE)

        # Following a creator belongs where you meet their work, not in
        # a separate "add subscription" mode (docs/subscriptions.md).
        self._subscribe_btn: Gtk.Button | None = None
        self._channel = channel_from_item(item)
        if self._channel is not None and self._subscriptions is not None:
            self._subscribe_btn = Gtk.Button()
            self._subscribe_btn.add_css_class("pill")
            self._subscribe_btn.connect(
                "clicked", lambda *_: self._toggle_subscription())
            actions.append(self._subscribe_btn)
            self._refresh_subscribe_btn()

        self._watched_btn = Gtk.Button()
        self._watched_btn.add_css_class("pill")
        self._watched_btn.connect("clicked",
                                  lambda *_: self._toggle_watched())
        actions.append(self._watched_btn)

        # Focus the buttons directly: the FlowBoxChild wrappers draw no
        # focus ring (suppressed globally for the tile grids), so focus
        # landing on a wrapper here would be invisible.
        wrapper = actions.get_first_child()
        while wrapper is not None:
            wrapper.set_focusable(False)
            wrapper = wrapper.get_next_sibling()
        self._refresh_watched_btn()

        # "More like this" rail — provider-side similar items, hidden
        # when the provider returns nothing.
        async def _load_similar():
            cfg = self._sources.config(self._item.provider_id)
            if cfg is None:
                return []
            provider = self._sources.provider(self._item.provider_id)
            creds = self._profiles.credentials_for(self._profile.id, cfg.id)
            items = await provider.get_similar(self._item, creds, limit=12)
            return [i for i in items if self._profile.allows(i)]

        similar_section = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,
                                  spacing=4)
        similar_section.set_margin_start(48)
        similar_section.set_margin_end(48)
        similar_section.set_margin_top(24)
        outer.append(similar_section)
        similar_rail = CouchRail(
            "More like this",
            orientation="poster",
            loader=_load_similar,
        )
        similar_rail.connect(
            "item-activated",
            lambda _r, it: self.emit("item-activated", it),
        )
        similar_section.append(similar_rail)

        # More from this creator (plugin items only). Seeing someone
        # else's work is the reason you'd follow them, so it belongs
        # next to the Follow control rather than behind another screen.
        if self._channel is not None and self._channel.url:
            channel = self._channel

            async def _load_channel():
                try:
                    prov = self._sources.provider(channel.source_id)
                except KeyError:
                    return []
                fetch = getattr(prov, "get_channel_contents", None)
                if fetch is None:
                    return []
                items = await fetch(channel.url, limit=24)
                # Drop the video we're already looking at.
                return [i for i in items if i.key != self._item.key
                        and self._profile.allows(i)]

            creator_section = Gtk.Box(
                orientation=Gtk.Orientation.VERTICAL, spacing=8)
            creator_section.set_margin_start(48)
            creator_section.set_margin_end(48)
            creator_section.set_margin_top(24)
            outer.append(creator_section)
            creator_rail = CouchRail(
                f"More from {channel.name}",
                orientation="backdrop",
                loader=_load_channel,
            )
            creator_rail.connect(
                "item-activated",
                lambda _r, it: self.emit("item-activated", it),
            )
            creator_section.append(creator_rail)

        # Episode rail (TV shows only).
        if item.content_type is ContentType.SHOW:
            self._episodes_section = Gtk.Box(
                orientation=Gtk.Orientation.VERTICAL, spacing=8,
            )
            self._episodes_section.set_margin_start(48)
            self._episodes_section.set_margin_end(48)
            self._episodes_section.set_margin_top(24)
            outer.append(self._episodes_section)
            self._episodes_section.append(
                Gtk.Label(label="Episodes", xalign=0.0,
                          css_classes=["couch-rail-title"]),
            )
            self._episode_row = Gtk.Box(spacing=0)
            scroller2 = Gtk.ScrolledWindow()
            scroller2.set_policy(Gtk.PolicyType.AUTOMATIC,
                                 Gtk.PolicyType.NEVER)
            scroller2.add_css_class("couch-rail-scroller")
            scroller2.set_min_content_height(260)
            scroller2.set_child(self._episode_row)
            self._episodes_section.append(scroller2)
            self._load_episodes()

        input_.attach(self, self._on_action)

        # "+" toggles watchlist for keyboard users.
        plus_ctrl = Gtk.EventControllerKey()
        plus_ctrl.connect("key-pressed", self._on_key_pressed)
        self.add_controller(plus_ctrl)

        # Async TMDB enrichment — populates tagline, rating, trailer.
        async def _enrich():
            return await metadata.enrich(self._item)

        async_loop.run_async(
            _enrich(),
            on_result=self._apply_enrichment,
            on_error=lambda *_: None,  # silent, integration is optional
        )

        # Multi-source check: if the same canonical_id is on more
        # than one source, light up a "Play from: ▾" picker. Defer
        # until the page is mapped so get_root() returns the window.
        if self._item.canonical_id:
            self.connect("map", lambda *_: self._kick_multi_source())

        # Show items: resolve the next-to-watch episode and rewrite
        # the Play button so it plays *that* episode rather than the
        # show abstraction.
        if item.content_type is ContentType.SHOW:
            self._kick_next_up()

    # ------------------------------------------------------------------

    def _build_overview(self, parent: Gtk.Box, text: str) -> None:
        truncated = len(text) > _OVERVIEW_PREVIEW_CHARS
        self._overview_full = text
        self._overview_preview = (
            text[:_OVERVIEW_PREVIEW_CHARS].rstrip() + "…"
            if truncated else text
        )
        self._overview_expanded = not truncated

        self._overview_label = Gtk.Label(label=self._overview_preview,
                                         xalign=0.0)
        self._overview_label.set_wrap(True)
        self._overview_label.add_css_class("couch-detail-overview")
        self._overview_label.set_max_width_chars(80)
        parent.append(self._overview_label)

        if truncated:
            self._more_btn = Gtk.Button(label="More")
            self._more_btn.add_css_class("flat")
            self._more_btn.add_css_class("couch-detail-more")
            self._more_btn.set_halign(Gtk.Align.START)
            self._more_btn.connect("clicked",
                                   lambda *_: self._toggle_overview())
            parent.append(self._more_btn)

    def _toggle_overview(self) -> None:
        self._overview_expanded = not self._overview_expanded
        self._overview_label.set_label(
            self._overview_full if self._overview_expanded
            else self._overview_preview,
        )
        self._more_btn.set_label(
            "Less" if self._overview_expanded else "More",
        )

    def _kick_next_up(self) -> None:
        cfg = self._sources.config(self._item.provider_id)
        if cfg is None:
            return
        provider = self._sources.provider(self._item.provider_id)
        creds = self._profiles.credentials_for(self._profile.id, cfg.id)

        async def _go():
            return await provider.next_up_for(self._item, creds)

        async_loop.run_async(
            _go(),
            on_result=self._apply_next_up,
            on_error=lambda *_: None,
        )

    def _apply_next_up(self, episode) -> None:
        if episode is None:
            return
        if not self._profile.allows_episode(episode, self._item):
            return
        # Switch the active item so Play hits the right episode and
        # update the button label to reflect what we'll actually play.
        self._active_item = episode
        self._play_btn.set_label(self._play_label())

    def refresh_progress(self) -> None:
        """Re-read resume state after something was played."""
        self._play_btn.set_label(self._play_label())
        self._refresh_watched_btn()
        if self._item.content_type is ContentType.SHOW:
            self._kick_next_up()

    def _kick_multi_source(self) -> None:
        if self._all_matches:  # already populated
            return
        root = self.get_root()
        agg = getattr(root, "aggregator", None) if root else None
        if agg is None:
            return

        async def _matches():
            return await agg.matches_for(self._profile, self._item)

        async_loop.run_async(
            _matches(),
            on_result=self._apply_multi_source,
            on_error=lambda *_: None,
        )

    def _apply_multi_source(self, matches: list) -> None:
        if not matches or len(matches) < 2:
            return
        self._all_matches = list(matches)
        # Pick a default: the source we were constructed with if it's
        # in the list, otherwise the first match.
        default = next(
            (m for m in self._all_matches
             if m.provider_id == self._item.provider_id),
            self._all_matches[0],
        )
        self._active_item = default
        self._refresh_source_picker_label()

        listbox = Gtk.ListBox()
        listbox.add_css_class("couch-track-picker")
        listbox.set_selection_mode(Gtk.SelectionMode.NONE)
        for match in self._all_matches:
            row = Gtk.ListBoxRow()
            row.add_css_class("couch-track-row")
            label = match.extras.get("source_display_name") or match.provider_id
            row.set_child(Gtk.Label(label=label, xalign=0.0,
                                    margin_top=10, margin_bottom=10,
                                    margin_start=14, margin_end=14))
            click = Gtk.GestureClick()
            click.connect(
                "released",
                lambda *_, m=match: self._switch_active_source(m),
            )
            row.add_controller(click)
            listbox.append(row)
        popover = Gtk.Popover()
        popover.set_child(listbox)
        self._source_picker.set_popover(popover)
        self._source_picker.set_visible(True)

    def _switch_active_source(self, match) -> None:
        self._active_item = match
        self._refresh_source_picker_label()
        if self._source_picker.get_popover():
            self._source_picker.get_popover().popdown()

    def _refresh_source_picker_label(self) -> None:
        name = (self._active_item.extras.get("source_display_name")
                or self._active_item.provider_id or "?")
        self._source_picker.set_label(f"Play from: {name}")

    def _apply_enrichment(self, extras: dict) -> None:
        if not extras:
            return
        self._item.extras.update(extras)
        if extras.get("tagline"):
            self._tagline_label.set_label(extras["tagline"])
            self._tagline_label.set_visible(True)
        if extras.get("tmdb_rating"):
            star = f"★ {extras['tmdb_rating']:.1f}"
            self._meta_parts = [star, *self._meta_parts]
            self._meta_label.set_label(" · ".join(self._meta_parts))
            self._meta_label.set_visible(True)
        url = extras.get("trailer_url")
        # Trailers open YouTube in the browser, out of kid mode's reach.
        if url and not self._profile.is_capped:
            self._trailer_url = url
            self._trailer_btn.set_sensitive(True)
            self._trailer_btn.set_tooltip_text("Open trailer in browser")
        # Fall back to TMDB images when the local source didn't
        # provide them.
        if extras.get("poster_url") and not self._item.poster_url:
            image_loader.fetch(extras["poster_url"], self._on_poster)
        if extras.get("backdrop_url") and not self._item.backdrop_url:
            image_loader.fetch(extras["backdrop_url"], self._on_backdrop)

    def _open_trailer(self) -> None:
        if not self._trailer_url:
            return
        try:
            from gi.repository import Gio
            Gio.AppInfo.launch_default_for_uri(self._trailer_url, None)
        except Exception:
            self._toasts.add_toast(Adw.Toast(
                title="Couldn't open the trailer", timeout=3,
            ))

    def _cast_line(self) -> str:
        cast = self._item.extras.get("cast") or []
        directors = self._item.extras.get("directors") or []
        parts: list[str] = []
        if directors:
            parts.append("Directed by " + ", ".join(directors))
        if cast:
            parts.append("With " + ", ".join(cast))
        return " · ".join(parts)

    def _toggle_watchlist(self) -> None:
        was_on = self._watchlist.contains(self._profile.id, self._item)
        if was_on:
            self._watchlist.remove(self._profile.id, self._item)
            msg = f"Removed “{self._item.title}” from Watchlist"
        else:
            self._watchlist.add(self._profile.id, self._item)
            msg = f"Added “{self._item.title}” to Watchlist"
        self._refresh_watchlist_btn()
        self._toasts.add_toast(Adw.Toast(title=msg, timeout=3))

    def _refresh_watchlist_btn(self) -> None:
        on_list = self._watchlist.contains(self._profile.id, self._item)
        self._watchlist_btn.set_label(
            "On Watchlist ✓" if on_list else "Watchlist",
        )

    def _is_watched(self) -> bool:
        # Treat ≥95% progress as watched; matches the "completed"
        # signal the playback page sends.
        frac = self._item.progress_fraction or 0.0
        return frac >= 0.95

    def _refresh_watched_btn(self) -> None:
        self._watched_btn.set_label(
            "Unwatched" if self._is_watched() else "Watched",
        )

    def _toggle_watched(self) -> None:
        cfg = self._sources.config(self._item.provider_id)
        if cfg is None:
            return
        provider = self._sources.provider(self._item.provider_id)
        creds = self._profiles.credentials_for(self._profile.id, cfg.id)
        new_state = not self._is_watched()

        async def _go():
            await provider.set_watched(self._item, new_state, creds)

        async_loop.run_async(
            _go(),
            on_result=lambda *_: self._after_watched_toggle(new_state),
            on_error=lambda exc: self._toasts.add_toast(
                Adw.Toast(title=f"Couldn't update: {exc}", timeout=4),
            ),
        )

    def _after_watched_toggle(self, new_state: bool) -> None:
        # Optimistically update local state so the button label flips
        # without waiting for a re-fetch.
        if new_state:
            self._item.progress_fraction = 1.0
        else:
            self._item.progress_fraction = 0.0
            self._item.progress_seconds = None
        self._refresh_watched_btn()
        self._toasts.add_toast(Adw.Toast(
            title="Marked as watched" if new_state else "Marked as unwatched",
            timeout=3,
        ))

    def _play_label(self) -> str:
        item = self._active_item
        resumable = bool(item.progress_seconds and item.runtime_seconds
                         and (item.progress_fraction or 0.0) < 0.95)
        prefix = "Resume" if resumable else "Play"
        # Include season/episode tag for episodes ("Resume S02E04 …").
        tag = ""
        if item.content_type is ContentType.EPISODE:
            s, e = item.season_index, item.episode_index
            if s is not None and e is not None:
                tag = f" S{s:02d}E{e:02d}"
            elif e is not None:
                tag = f" Ep {e}"
        if resumable:
            remaining = max(0, int(item.runtime_seconds - item.progress_seconds))
            mins, _ = divmod(remaining, 60)
            return f"{prefix}{tag} — {mins}m left"
        return f"{prefix}{tag}"

    def _on_backdrop(self, pixbuf) -> None:
        self._set_picture(self._backdrop, pixbuf)

    def _on_poster(self, pixbuf) -> None:
        self._set_picture(self._poster, pixbuf)

    @staticmethod
    def _set_picture(picture: Gtk.Picture, pixbuf) -> None:
        if pixbuf is None:
            return
        try:
            from gi.repository import Gdk
            tex = Gdk.Texture.new_for_pixbuf(pixbuf)
            picture.set_paintable(tex)
        except Exception:
            picture.set_pixbuf(pixbuf)

    def _load_episodes(self) -> None:
        cfg = self._sources.config(self._item.provider_id)
        if cfg is None:
            return
        provider = self._sources.provider(self._item.provider_id)
        creds = self._profiles.credentials_for(self._profile.id, cfg.id)

        async def _go():
            return await provider.get_episodes(self._item, creds)

        async_loop.run_async(_go(), on_result=self._on_episodes)

    def _on_episodes(self, episodes) -> None:
        for ep in episodes:
            if not self._profile.allows_episode(ep, self._item):
                continue
            tile = CouchTile(ep, orientation="backdrop")
            tile.connect("activated-item",
                         lambda _t, it: self.emit("item-activated", it))
            self._episode_row.append(tile)

    def _refresh_subscribe_btn(self) -> None:
        if self._subscribe_btn is None or self._channel is None:
            return
        subscribed = self._subscriptions.is_subscribed(
            self._profile.id, self._channel)
        # Label states what you'd get, not what you have: "Subscribed"
        # alone reads as a disabled button on a TV.
        self._subscribe_btn.set_label(
            f"Following {self._channel.name}" if subscribed
            else f"Follow {self._channel.name}")

    def _toggle_subscription(self) -> None:
        if self._channel is None or self._subscriptions is None:
            return
        now = self._subscriptions.toggle(self._profile.id, self._channel)
        self._refresh_subscribe_btn()
        self._toasts.add_toast(Adw.Toast(
            title=(f"Following {self._channel.name}" if now
                   else f"Unfollowed {self._channel.name}"),
            timeout=3))

    def _on_action(self, action: input_.Action) -> bool:
        # PLAY_PAUSE always plays. OK only plays when focus didn't
        # land on a button — Gtk consumes Enter before bubbling so
        # this branch only runs when no actionable widget was focused.
        if action is input_.Action.PLAY_PAUSE or action is input_.Action.OK:
            self.emit("play-requested", self._item)
            return True
        return False

    def _on_key_pressed(self, _ctrl, keyval, _kc, _state) -> bool:
        if keyval in (Gdk.KEY_plus, Gdk.KEY_KP_Add, Gdk.KEY_w):
            self._toggle_watchlist()
            return True
        return False
