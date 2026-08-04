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

    #: Vertical slack around the tile row, in px. Must exceed half the
    #: growth of the CSS focus scale on the tallest tile (5% of ~500px
    #: => ~13px each side).
    FOCUS_HEADROOM_PX = 28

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
            (380 if orientation == "backdrop" else 500)
            + 2 * self.FOCUS_HEADROOM_PX
        )
        self._scroller = scroller
        self.append(scroller)

        # Headroom for the focused tile. `transform: scale()` is a
        # render-time effect — it reserves no layout space — so a
        # focused tile grows ~2.5% of its height past its allocation at
        # top and bottom and the scroller clips it. At TV distances
        # that ate the ring's bottom edge and the last line of text
        # (field report 2026-08-03). 14px wasn't enough for a ~500px
        # poster tile; FOCUS_HEADROOM_PX covers the tallest card.
        self._row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL,
                            spacing=0)
        self._row.set_margin_top(self.FOCUS_HEADROOM_PX)
        self._row.set_margin_bottom(self.FOCUS_HEADROOM_PX)
        self._row.set_margin_start(24)
        self._row.set_margin_end(24)
        scroller.set_child(self._row)
        # The rail does its own leanback alignment (align_focus); the
        # viewport's built-in scroll-just-enough-to-reveal fights it
        # and leaves the focused tile clipped at the edge (QA
        # 2026-08-01 finding 1).
        vp = scroller.get_first_child()
        if isinstance(vp, Gtk.Viewport):
            vp.set_scroll_to_focus(False)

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

    def first_tile(self) -> Gtk.Widget | None:
        """First real tile in this rail (skips loading skeletons)."""
        from .tile import CouchTile
        child = self._row.get_first_child()
        while child is not None:
            if isinstance(child, CouchTile):
                return child
            child = child.get_next_sibling()
        return None

    def _on_tile_activated(self, _tile, item: MediaItem) -> None:
        self.emit("item-activated", item)

    #: horizontal alignment keeps this much of the neighbouring card
    #: visible on each side of the focused tile — the "peek" that says
    #: the rail scrolls (leanback convention).
    PEEK_PX = 120.0

    def focus_memory(self) -> Gtk.Widget | None:
        """Tile that last had focus in this rail, if it's still here."""
        tile = getattr(self, "_last_focused", None)
        if tile is not None and tile.get_parent() is self._row:
            return tile
        return None

    def align_focus(self, tile: Gtk.Widget) -> None:
        """Leanback alignment for a freshly focused tile (QA
        2026-08-01 findings 1-4): center this rail vertically in the
        page scroller — heading always visible, neighbour rails
        peeking above/below at stable positions — and scroll the row
        so the tile is fully visible with the next card peeking."""
        self._last_focused = tile
        self._align_rail_vertically()
        self._align_tile_horizontally(tile)

    def _align_rail_vertically(self) -> None:
        sw = self.get_parent()
        # Skip the rail's OWN horizontal ScrolledWindow; want the
        # outer vertical one. (get_policy() returns (h, v) — there is
        # no get_vscrollbar_policy in GTK4; the old call raised and
        # was silently swallowed, so this method never actually ran
        # before 2026-08-01.)
        while sw is not None and not (
            isinstance(sw, Gtk.ScrolledWindow)
            and sw.get_policy()[1] != Gtk.PolicyType.NEVER
        ):
            sw = sw.get_parent()
        if sw is None:
            log.debug("rail-scroll: no outer scroller found")
            return
        adj = sw.get_vadjustment()
        if adj is None:
            return
        ok, bounds = self.compute_bounds(sw.get_child() or sw)
        if not ok:
            log.debug("rail-scroll: compute_bounds failed")
            return
        # get_child() returns the auto-created viewport, so bounds are
        # VIEW-relative; add the current scroll offset to get content
        # coordinates (using view coords directly made every other
        # keypress re-align relative to the last alignment — the page
        # oscillated).
        y = bounds.get_y() + adj.get_value()
        # Center the rail in the page: a deterministic per-rail resting
        # position (no approach-direction wobble), the heading always
        # in view, and partially visible neighbours instead of
        # arbitrary caption slivers.
        page = adj.get_page_size()
        target = y - (page - bounds.get_height()) / 2.0
        adj.set_value(max(0.0, min(target,
                                   adj.get_upper() - page)))

    def _align_tile_horizontally(self, tile: Gtk.Widget) -> None:
        adj = self._scroller.get_hadjustment()
        vp = self._scroller.get_first_child()
        if adj is None or vp is None:
            return
        ok, b = tile.compute_bounds(vp)   # view-relative coordinates
        if not ok:
            return
        page = adj.get_page_size()
        peek = min(self.PEEK_PX, page / 6.0)
        x0, x1 = b.get_x(), b.get_x() + b.get_width()
        if x1 > page - peek:              # clipped (or crowding) right
            delta = x1 - (page - peek)
        elif x0 < peek:                   # clipped (or crowding) left
            delta = x0 - peek
        else:
            return
        adj.set_value(max(0.0, min(adj.get_value() + delta,
                                   adj.get_upper() - page)))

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
