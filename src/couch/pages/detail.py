"""Content detail page.

Backdrop hero, title + meta, big Play button, secondary actions
(Watchlist, Trailer placeholder), and an episode rail for shows.
"""

from __future__ import annotations

from typing import Callable

from gi.repository import Adw, GObject, Gtk

from .. import async_loop, input as input_
from ..models import ContentType, MediaItem
from ..source_manager import SourceManager
from ..profile import Profile, ProfileManager
from ..widgets import image_loader
from ..widgets.tile import CouchTile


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
                 profile: Profile) -> None:
        super().__init__(title=item.title)
        self._item = item
        self._sources = sources
        self._profiles = profiles
        self._profile = profile

        toolbar = Adw.ToolbarView()
        self.set_child(toolbar)
        toolbar.add_top_bar(Adw.HeaderBar())

        scroller = Gtk.ScrolledWindow()
        toolbar.set_content(scroller)

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=24)
        outer.set_margin_bottom(48)
        scroller.set_child(outer)

        self._backdrop = Gtk.Picture()
        self._backdrop.set_can_shrink(True)
        self._backdrop.set_content_fit(Gtk.ContentFit.COVER)
        self._backdrop.add_css_class("couch-detail-backdrop")
        self._backdrop.set_size_request(-1, 480)
        outer.append(self._backdrop)
        image_loader.fetch(item.backdrop_url or item.poster_url,
                           self._on_backdrop)

        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        body.set_margin_start(48)
        body.set_margin_end(48)
        outer.append(body)

        title_label = Gtk.Label(label=item.title, xalign=0.0)
        title_label.add_css_class("couch-detail-title")
        title_label.set_wrap(True)
        body.append(title_label)

        meta_parts: list[str] = []
        if item.year:
            meta_parts.append(str(item.year))
        if item.rating:
            meta_parts.append(item.rating.value)
        runtime = _format_runtime(item.runtime_seconds)
        if runtime:
            meta_parts.append(runtime)
        if meta_parts:
            meta = Gtk.Label(label=" · ".join(meta_parts), xalign=0.0)
            meta.add_css_class("couch-detail-meta")
            body.append(meta)

        if item.description:
            overview = Gtk.Label(label=item.description, xalign=0.0)
            overview.set_wrap(True)
            overview.add_css_class("couch-detail-overview")
            overview.set_max_width_chars(80)
            body.append(overview)

        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL,
                          spacing=16)
        body.append(actions)

        play_label = self._play_label()
        play_btn = Gtk.Button(label=play_label)
        play_btn.add_css_class("suggested-action")
        play_btn.add_css_class("couch-play-button")
        play_btn.connect("clicked",
                         lambda *_: self.emit("play-requested", item))
        actions.append(play_btn)
        play_btn.grab_focus()

        watchlist_btn = Gtk.Button(label="Watchlist")
        watchlist_btn.add_css_class("pill")
        actions.append(watchlist_btn)

        # Episode rail (TV shows only).
        if item.content_type is ContentType.SHOW:
            self._episodes_section = Gtk.Box(
                orientation=Gtk.Orientation.VERTICAL, spacing=8,
            )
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

    def _play_label(self) -> str:
        item = self._item
        if item.progress_seconds and item.runtime_seconds:
            remaining = max(0, int(item.runtime_seconds - item.progress_seconds))
            mins, _ = divmod(remaining, 60)
            return f"Resume — {mins}m left"
        return "Play"

    def _on_backdrop(self, pixbuf) -> None:
        if pixbuf is None:
            return
        try:
            from gi.repository import Gdk
            tex = Gdk.Texture.new_for_pixbuf(pixbuf)
            self._backdrop.set_paintable(tex)
        except Exception:
            self._backdrop.set_pixbuf(pixbuf)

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
            tile = CouchTile(ep, orientation="backdrop")
            tile.connect("activated-item",
                         lambda _t, it: self.emit("item-activated", it))
            self._episode_row.append(tile)

    def _on_action(self, action: input_.Action) -> bool:
        if action is input_.Action.PLAY_PAUSE:
            self.emit("play-requested", self._item)
            return True
        return False
