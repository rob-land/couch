"""Horizontal rail of tiles with a sticky title.

Rails are populated asynchronously: the loader callable returns a
coroutine that yields a list of ``MediaItem``. Skeletons fill the rail
until results arrive. Empty rails hide themselves.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable

from gi.repository import GObject, Gtk

from .. import async_loop
from ..models import MediaItem
from .tile import CouchSkeletonTile, CouchTile

log = logging.getLogger(__name__)


class CouchRail(Gtk.Box):
    __gtype_name__ = "CouchRail"

    __gsignals__ = {
        "item-activated": (GObject.SignalFlags.RUN_FIRST, None, (object,)),
    }

    def __init__(self, title: str, *,
                 orientation: str = "poster",
                 loader: Callable[[], Awaitable[list[MediaItem]]] | None = None,
                 skeleton_count: int = 6,
                 hide_when_empty: bool = True) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self._orientation_kind = orientation
        self._loader = loader
        self._hide_when_empty = hide_when_empty
        self._has_items = False

        self._title_label = Gtk.Label(label=title, xalign=0.0)
        self._title_label.add_css_class("couch-rail-title")
        self.append(self._title_label)

        scroller = Gtk.ScrolledWindow()
        scroller.add_css_class("couch-rail-scroller")
        scroller.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.NEVER)
        scroller.set_propagate_natural_height(True)
        # Generous vertical headroom so the focus outline (4px ring +
        # 2px offset) plus scale(1.05) on the bottom of focused tiles
        # never gets clipped by the scroller.
        scroller.set_min_content_height(
            380 if orientation == "backdrop" else 500
        )
        self.append(scroller)

        # Padding so the first/last tile's outline + scale(1.05) on
        # focus has room and isn't clipped by the scroller bounds.
        self._row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL,
                            spacing=0)
        self._row.set_margin_top(14)
        self._row.set_margin_bottom(14)
        self._row.set_margin_start(24)
        self._row.set_margin_end(24)
        scroller.set_child(self._row)

        # Tile-level focus tracking handles "scroll the rail into view"
        # — see CouchTile. Doing it at the rail level fired spuriously
        # as focus traversal walked through neighbouring rails.

        for _ in range(skeleton_count):
            self._row.append(CouchSkeletonTile(orientation=orientation))

        if hide_when_empty:
            self.set_visible(False)

        if loader is not None:
            self.reload()

    def set_loader(
        self, loader: Callable[[], Awaitable[list[MediaItem]]],
    ) -> None:
        self._loader = loader
        self.reload()

    def reload(self) -> None:
        if self._loader is None:
            return
        # Show skeletons again while loading.
        self._clear_row()
        for _ in range(6):
            self._row.append(CouchSkeletonTile(orientation=self._orientation_kind))
        if self._hide_when_empty:
            self.set_visible(True)  # show skeletons too

        async_loop.run_async(
            self._loader(),
            on_result=self._populate,
            on_error=self._on_error,
        )

    def _clear_row(self) -> None:
        child = self._row.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self._row.remove(child)
            child = nxt

    def _populate(self, items: list[MediaItem]) -> None:
        self._clear_row()
        if not items:
            self._has_items = False
            if self._hide_when_empty:
                self.set_visible(False)
            return
        self._has_items = True
        self.set_visible(True)
        for it in items:
            tile = CouchTile(it, orientation=self._orientation_kind)
            tile.connect("activated-item", self._on_tile_activated)
            self._row.append(tile)

    def _on_tile_activated(self, _tile, item: MediaItem) -> None:
        self.emit("item-activated", item)

    def scroll_into_view(self) -> None:
        """Ensure this rail (title + tile row) is visible inside its
        nearest vertical ScrolledWindow ancestor. No-op when the
        rail is already fully in view.

        Used by CouchTile on focus to keep the rail header visible
        with the focused tile.
        """
        sw = self.get_parent()
        # Skip the rail's OWN horizontal ScrolledWindow; want the
        # outer vertical one.
        while sw is not None and not (
            isinstance(sw, Gtk.ScrolledWindow)
            and sw.get_vscrollbar_policy() != Gtk.PolicyType.NEVER
        ):
            sw = sw.get_parent()
        if sw is None:
            log.debug("rail-scroll: no outer scroller found")
            return
        adj = sw.get_vadjustment()
        if adj is None:
            return
        title_text = (self._title_label.get_text()
                      if hasattr(self, "_title_label") else "?")
        ok, bounds = self.compute_bounds(sw.get_child() or sw)
        if not ok:
            log.debug("rail-scroll %r: compute_bounds failed", title_text)
            return
        # clamp_page scrolls just enough to put [lower, upper] in the
        # viewport. No-op when the range is already visible — so a
        # focused tile in an already-visible rail won't redundantly
        # snap the page.
        log.debug(
            "rail-scroll %r: y=%.0f h=%.0f adj=%.0f page=%.0f upper=%.0f",
            title_text, bounds.get_y(), bounds.get_height(),
            adj.get_value(), adj.get_page_size(), adj.get_upper(),
        )
        # Pad upward by 8px so the rail title isn't pinned right
        # against the viewport edge — gives breathing room.
        adj.clamp_page(
            max(0.0, bounds.get_y() - 8),
            bounds.get_y() + bounds.get_height(),
        )
        log.debug("rail-scroll %r: after adj=%.0f",
                  title_text, adj.get_value())

    def _on_error(self, exc: BaseException) -> None:
        log.exception("rail loader failed")
        self._clear_row()
        # Don't hide silently — surface the failure so the user knows
        # the rail isn't just empty. A retry tap re-fires the loader.
        retry = Gtk.Button(label="Couldn't load — tap to retry")
        retry.add_css_class("flat")
        retry.add_css_class("couch-rail-error")
        retry.connect("clicked", lambda *_: self.reload())
        self._row.append(retry)
        self.set_visible(True)
