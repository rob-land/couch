"""Library page — flat grid of items, switchable by content type."""

from __future__ import annotations

from gi.repository import Adw, GObject, Gtk

from .. import async_loop, input as input_
from ..aggregator import ContentAggregator
from ..models import ContentType, MediaItem
from ..profile import Profile
from ..widgets.tile import CouchSkeletonTile, CouchTile


_TABS = [
    ("Movies", ContentType.MOVIE),
    ("Shows", ContentType.SHOW),
    ("Music", ContentType.MUSIC_ALBUM),
]


class LibraryPage(Adw.NavigationPage):
    __gtype_name__ = "CouchLibraryPage"

    __gsignals__ = {
        "item-activated": (GObject.SignalFlags.RUN_FIRST, None, (object,)),
    }

    def __init__(self, aggregator: ContentAggregator,
                 profile: Profile) -> None:
        super().__init__(title="Library")
        self._agg = aggregator
        self._profile = profile

        toolbar = Adw.ToolbarView()
        self.set_child(toolbar)

        header = Adw.HeaderBar()
        toolbar.add_top_bar(header)

        switcher = Adw.ViewSwitcher()
        switcher.set_policy(Adw.ViewSwitcherPolicy.WIDE)
        header.set_title_widget(switcher)

        stack = Adw.ViewStack()
        switcher.set_stack(stack)
        toolbar.set_content(stack)

        self._grids: dict[ContentType, Gtk.FlowBox] = {}
        self._scroller: dict[ContentType, Gtk.ScrolledWindow] = {}

        for label, ctype in _TABS:
            scroller = Gtk.ScrolledWindow()
            scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
            grid = Gtk.FlowBox()
            grid.set_max_children_per_line(8)
            grid.set_min_children_per_line(2)
            grid.set_selection_mode(Gtk.SelectionMode.NONE)
            grid.set_homogeneous(True)
            grid.set_row_spacing(8)
            grid.set_column_spacing(8)
            grid.set_margin_top(16)
            grid.set_margin_bottom(48)
            grid.set_margin_start(48)
            grid.set_margin_end(48)
            scroller.set_child(grid)
            stack.add_titled(scroller, ctype.value, label)
            self._grids[ctype] = grid
            self._scroller[ctype] = scroller

            for _ in range(8):
                grid.append(CouchSkeletonTile(orientation="poster"))
            self._fetch(ctype)

        input_.attach(self, self._on_action)

    def _fetch(self, ctype: ContentType) -> None:
        async def _go():
            return await self._agg.list_library(self._profile, ctype, limit=120)

        async_loop.run_async(_go(),
                             on_result=lambda items, c=ctype: self._on_items(c, items))

    def _on_items(self, ctype: ContentType, items: list[MediaItem]) -> None:
        grid = self._grids[ctype]
        child = grid.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            grid.remove(child)
            child = nxt
        if not items:
            empty = Gtk.Label(label="No items in this section yet.")
            empty.add_css_class("title-3")
            empty.set_margin_top(48)
            grid.append(empty)
            return
        for item in items:
            tile = CouchTile(item, orientation="poster")
            tile.connect("activated-item",
                         lambda _t, it: self.emit("item-activated", it))
            grid.append(tile)

    def _on_action(self, action: input_.Action) -> bool:
        return False
