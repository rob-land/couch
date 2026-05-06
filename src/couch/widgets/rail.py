"""Horizontal rail of tiles with a sticky title.

Rails are populated asynchronously: the loader callable returns a
coroutine that yields a list of ``MediaItem``. Skeletons fill the rail
until results arrive. Empty rails hide themselves.
"""

from __future__ import annotations

from typing import Awaitable, Callable

from gi.repository import GObject, Gtk

from .. import async_loop, debug
from ..models import MediaItem
from .tile import CouchSkeletonTile, CouchTile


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
        # Add ~24px of vertical padding to the visible area so the
        # focus outline + scale(1.05) on tiles doesn't get clipped at
        # the top/bottom by the scroller's bounds.
        scroller.set_min_content_height(
            300 if orientation == "backdrop" else 400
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

    def _on_error(self, exc: BaseException) -> None:
        debug.exception("rail loader failed", exc)
        self._clear_row()
        # Don't hide silently — surface the failure so the user knows
        # the rail isn't just empty. A retry tap re-fires the loader.
        retry = Gtk.Button(label="Couldn't load — tap to retry")
        retry.add_css_class("flat")
        retry.add_css_class("couch-rail-error")
        retry.connect("clicked", lambda *_: self.reload())
        self._row.append(retry)
        self.set_visible(True)
