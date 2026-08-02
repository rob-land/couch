"""Library page — flat grid of items, switchable by content type.

Each tab has a per-source chip filter so users with multiple
configured sources can scope the grid to one of them.
"""

from __future__ import annotations

from gi.repository import Adw, GObject, Gtk

from .. import async_loop, db
from .. import input as input_
from ..aggregator import ContentAggregator
from ..models import ContentType, MediaItem
from ..profile import Profile
from ..widgets.tile import (CouchSkeletonTile, CouchTile,
                            append_grid_tile, attach_grid_keynav,
                            grid_tile_for)

_TABS = [
    ("Movies", ContentType.MOVIE),
    ("Shows", ContentType.SHOW),
    ("Music", ContentType.MUSIC_ALBUM),
]


_SORT_KEYS = [
    ("default", "Recently added", None),
    ("alpha", "A — Z", lambda it: (it.title or "").lower()),
    ("year", "Newest first", lambda it: -(it.year or 0)),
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
        header.set_show_end_title_buttons(False)
        header.set_show_start_title_buttons(False)
        toolbar.add_top_bar(header)

        switcher = Adw.ViewSwitcher()
        switcher.set_policy(Adw.ViewSwitcherPolicy.WIDE)
        header.set_title_widget(switcher)

        stack = Adw.ViewStack()
        switcher.set_stack(stack)
        toolbar.set_content(stack)

        self._grids: dict[ContentType, Gtk.FlowBox] = {}
        self._items: dict[ContentType, list[MediaItem]] = {}
        self._source_filter: dict[ContentType, str | None] = {}
        self._sort_key: dict[ContentType, str] = {}
        self._genre_filter: dict[ContentType, str | None] = {}
        self._chip_rows: dict[ContentType, Gtk.Box] = {}
        self._genre_rows: dict[ContentType, Gtk.Box] = {}
        self._filter_rows: dict[ContentType, Gtk.Box] = {}
        self._search_entries: dict[ContentType, Gtk.SearchEntry] = {}
        self._stack = stack

        for label, ctype in _TABS:
            scroller = Gtk.ScrolledWindow()
            scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

            outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            outer.set_margin_top(16)
            outer.set_margin_bottom(48)
            outer.set_margin_start(48)
            outer.set_margin_end(48)
            scroller.set_child(outer)

            filter_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL,
                                 spacing=12)
            outer.append(filter_row)
            self._filter_rows[ctype] = filter_row

            search_entry = Gtk.SearchEntry()
            search_entry.set_placeholder_text("Filter…")
            search_entry.set_max_width_chars(30)
            search_entry.connect(
                "search-changed",
                lambda _e, c=ctype: self._render_grid(c),
            )
            filter_row.append(search_entry)
            self._search_entries[ctype] = search_entry

            chip_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL,
                               spacing=8)
            chip_row.set_visible(False)
            chip_row.set_hexpand(True)
            filter_row.append(chip_row)
            self._chip_rows[ctype] = chip_row

            # Genre chips sit on a second row so the filter row
            # doesn't get crowded.
            genre_row = Gtk.FlowBox()
            genre_row.set_max_children_per_line(12)
            genre_row.set_selection_mode(Gtk.SelectionMode.NONE)
            genre_row.set_homogeneous(False)
            genre_row.set_visible(False)
            outer.append(genre_row)
            self._genre_rows[ctype] = genre_row
            self._genre_filter[ctype] = None

            sort_btn = Gtk.MenuButton(
                label=_SORT_KEYS[0][1],
                halign=Gtk.Align.END,
            )
            sort_btn.add_css_class("flat")
            sort_btn.add_css_class("pill")
            sort_btn.set_tooltip_text("Sort")
            sort_popover = Gtk.Popover()
            sort_btn.set_popover(sort_popover)

            sort_list = Gtk.ListBox()
            sort_list.set_selection_mode(Gtk.SelectionMode.NONE)
            sort_list.add_css_class("couch-track-picker")
            # NB: distinct loop variables — reusing `label` here
            # rebound the tab label from the outer loop, so every
            # ViewSwitcher tab ended up titled "Newest first".
            for sort_id, sort_label, _ in _SORT_KEYS:
                row = Gtk.ListBoxRow()
                row.add_css_class("couch-track-row")
                row.set_child(Gtk.Label(label=sort_label, xalign=0.0,
                                        margin_top=10, margin_bottom=10,
                                        margin_start=14, margin_end=14))
                click = Gtk.GestureClick()
                click.connect(
                    "released",
                    lambda *_, c=ctype, k=sort_id, b=sort_btn,
                    lbl=sort_label,
                    p=sort_popover: self._set_sort(c, k, b, lbl, p),
                )
                row.add_controller(click)
                sort_list.append(row)
            sort_popover.set_child(sort_list)
            filter_row.append(sort_btn)
            self._sort_key[ctype] = "default"

            grid = Gtk.FlowBox()
            grid.set_max_children_per_line(8)
            grid.set_min_children_per_line(2)
            grid.set_selection_mode(Gtk.SelectionMode.NONE)
            grid.set_homogeneous(True)
            grid.set_row_spacing(8)
            grid.set_column_spacing(8)
            grid.connect("child-activated", self._on_child_activated)
            attach_grid_keynav(grid)
            outer.append(grid)

            stack.add_titled(scroller, ctype.value, label)
            self._grids[ctype] = grid
            self._items[ctype] = []
            self._source_filter[ctype] = None

            for _ in range(8):
                grid.append(CouchSkeletonTile(orientation="poster"))
            self._fetch(ctype)

        # Restore the previously-visited tab so the user lands where
        # they left off across sessions.
        last = db.get_setting("library.last_tab")
        if last:
            stack.set_visible_child_name(last)
        stack.connect(
            "notify::visible-child-name",
            lambda s, _p: db.set_setting(
                "library.last_tab", s.get_visible_child_name() or "",
            ),
        )

        input_.attach(self, self._on_action)
        # Land on the grid, not the "Filter…" entry: GTK hands initial
        # focus to the first focusable child, where a D-pad user sees
        # no ring and Down doesn't escape the text widget. The grid
        # fills asynchronously, so _render_grid retries this once.
        self._want_grid_focus = True
        self.connect("shown", lambda *_: self._focus_grid())

    def _fetch(self, ctype: ContentType) -> None:
        async def _go():
            return await self._agg.list_library(self._profile, ctype, limit=120)

        async_loop.run_async(_go(),
                             on_result=lambda items, c=ctype: self._on_items(c, items))

    def _on_items(self, ctype: ContentType, items: list[MediaItem]) -> None:
        self._items[ctype] = items
        self._build_chip_row(ctype, items)
        self._build_genre_row(ctype, items)
        self._render_grid(ctype)

    def _build_genre_row(self, ctype: ContentType,
                         items: list[MediaItem]) -> None:
        from collections import Counter
        row = self._genre_rows[ctype]
        child = row.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            row.remove(child)
            child = nxt
        counter: Counter = Counter()
        for it in items:
            for g in it.genres or []:
                counter[g] += 1
        # Show up to 8 most common; need at least 2 with multiple
        # occurrences to bother with the chip row.
        top = [g for g, n in counter.most_common(8) if n >= 2]
        if len(top) < 2:
            row.set_visible(False)
            return

        def _make_chip(label: str, target: str | None) -> Gtk.ToggleButton:
            btn = Gtk.ToggleButton(label=label)
            btn.add_css_class("pill")
            btn.set_active(self._genre_filter[ctype] == target)
            btn.connect("toggled",
                        lambda b, t=target: self._on_genre_toggled(ctype, b, t))
            return btn

        row.append(_make_chip("All", None))
        for g in top:
            row.append(_make_chip(g, g))
        row.set_visible(True)

    def _on_genre_toggled(self, ctype: ContentType,
                          btn: Gtk.ToggleButton,
                          target: str | None) -> None:
        if not btn.get_active():
            if self._genre_filter[ctype] == target:
                btn.set_active(True)
            return
        # Deselect siblings.
        row = self._genre_rows[ctype]
        child = row.get_first_child()
        while child is not None:
            inner = child.get_child() if isinstance(child, Gtk.FlowBoxChild) else child
            if isinstance(inner, Gtk.ToggleButton) and inner is not btn:
                if inner.get_active():
                    inner.set_active(False)
            child = child.get_next_sibling()
        self._genre_filter[ctype] = target
        self._render_grid(ctype)

    def _build_chip_row(self, ctype: ContentType,
                        items: list[MediaItem]) -> None:
        chip_row = self._chip_rows[ctype]
        child = chip_row.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            chip_row.remove(child)
            child = nxt

        provider_ids = sorted({it.provider_id for it in items if it.provider_id})
        if len(provider_ids) < 2:
            chip_row.set_visible(False)
            return

        chip_row.set_visible(True)
        self._chip_buttons: dict[tuple[ContentType, str | None], Gtk.Button] = (
            getattr(self, "_chip_buttons", {})
        )

        def _make_chip(label: str, target: str | None) -> Gtk.Button:
            btn = Gtk.ToggleButton(label=label)
            btn.add_css_class("pill")
            btn.set_active(self._source_filter[ctype] == target)
            btn.connect("toggled",
                        lambda b, t=target: self._on_chip_toggled(ctype, b, t))
            self._chip_buttons[(ctype, target)] = btn
            return btn

        chip_row.append(_make_chip("All sources", None))
        for pid in provider_ids:
            cfg = self._agg.sources.config(pid)
            display = cfg.display_name if cfg else pid
            chip_row.append(_make_chip(display, pid))

    def _on_chip_toggled(self, ctype: ContentType, btn: Gtk.ToggleButton,
                         target: str | None) -> None:
        if not btn.get_active():
            # Don't allow deselecting the active chip — toggle re-enables it.
            if self._source_filter[ctype] == target:
                btn.set_active(True)
            return
        # Deactivate all other chips for this content type.
        for (ct, t), other in self._chip_buttons.items():
            if ct == ctype and t != target and other.get_active():
                other.set_active(False)
        self._source_filter[ctype] = target
        self._render_grid(ctype)

    def _set_sort(self, ctype: ContentType, key: str,
                  btn: Gtk.MenuButton, label: str,
                  popover: Gtk.Popover) -> None:
        self._sort_key[ctype] = key
        btn.set_label(label)
        popover.popdown()
        self._render_grid(ctype)

    def _render_grid(self, ctype: ContentType) -> None:
        grid = self._grids[ctype]
        child = grid.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            grid.remove(child)
            child = nxt

        items = self._items[ctype]
        target = self._source_filter[ctype]
        if target is not None:
            items = [it for it in items if it.provider_id == target]

        # Type-to-filter: case-insensitive substring on title.
        entry = self._search_entries.get(ctype)
        query = entry.get_text().strip().lower() if entry else ""
        if query:
            items = [it for it in items
                     if query in (it.title or "").lower()]

        # Genre filter: chip row holds the active genre or None.
        genre = self._genre_filter.get(ctype)
        if genre:
            items = [it for it in items if genre in (it.genres or [])]

        sort_key = self._sort_key.get(ctype, "default")
        for k, _label, fn in _SORT_KEYS:
            if k == sort_key and fn is not None:
                items = sorted(items, key=fn)
                break

        if not items:
            empty = Gtk.Label(label="No items in this section yet.")
            empty.add_css_class("title-3")
            empty.set_margin_top(48)
            grid.append(empty)
            return
        for item in items:
            append_grid_tile(grid, CouchTile(item, orientation="poster"))
        # First population only: put focus on the grid. (Doing it on
        # every render stole focus mid-typing in the filter entry, and
        # an idle_add ran before the tiles were mapped, so the grab
        # silently failed.)
        if self._want_grid_focus:
            from gi.repository import GLib
            GLib.timeout_add(50, self._focus_grid)

    def _on_child_activated(self, _grid: Gtk.FlowBox,
                            child: Gtk.FlowBoxChild) -> None:
        tile = grid_tile_for(child)
        if tile is not None:
            self.emit("item-activated", tile.item)

    def _first_tile(self) -> Gtk.Widget | None:
        """Focus target for the visible tab's grid: the FlowBoxChild
        wrapping the first tile (see append_grid_tile)."""
        name = self._stack.get_visible_child_name()
        for ctype, grid in self._grids.items():
            if ctype.value != name:
                continue
            child = grid.get_first_child()
            while child is not None:
                if grid_tile_for(child) is not None:
                    return child
                child = child.get_next_sibling()
        return None

    def _focus_grid(self) -> bool:
        tile = self._first_tile()
        if tile is not None and tile.grab_focus():
            self._want_grid_focus = False
        return False

    def _on_action(self, action: input_.Action) -> bool:
        return False
