"""Search page — single text entry with debounced fan-out across sources.

Default focus lands on the entry. On TV the user mostly speaks search
or types via on-screen keyboard; we lean on GTK's built-in
``GtkText`` so input methods plug in naturally.
"""

from __future__ import annotations

from gi.repository import Adw, Gdk, GLib, GObject, Gtk

from .. import async_loop, db
from .. import input as input_
from ..aggregator import ContentAggregator
from ..models import ContentType, MediaItem
from ..profile import Profile
from ..widgets.tile import (CouchTile, append_grid_tile,
                            attach_grid_keynav, grid_tile_for)

_TYPE_FILTERS: list[tuple[str, set[ContentType] | None]] = [
    ("All", None),
    ("Movies", {ContentType.MOVIE}),
    ("Shows", {ContentType.SHOW, ContentType.EPISODE}),
    ("Music", {ContentType.MUSIC_ALBUM, ContentType.MUSIC_TRACK}),
]


_MAX_RECENTS = 10
_MIN_RECORD_LEN = 2  # don't store one-character partials


class SearchPage(Adw.NavigationPage):
    __gtype_name__ = "CouchSearchPage"

    __gsignals__ = {
        "item-activated": (GObject.SignalFlags.RUN_FIRST, None, (object,)),
    }

    def __init__(self, aggregator: ContentAggregator,
                 profile: Profile) -> None:
        super().__init__(title="Search")
        self._agg = aggregator
        self._profile = profile
        self._debounce_source: int = 0
        self._inflight_token: int = 0

        toolbar = Adw.ToolbarView()
        self.set_child(toolbar)
        header = Adw.HeaderBar()
        header.set_show_end_title_buttons(False)
        header.set_show_start_title_buttons(False)
        toolbar.add_top_bar(header)

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        outer.set_margin_top(24)
        outer.set_margin_bottom(48)
        outer.set_margin_start(48)
        outer.set_margin_end(48)
        toolbar.set_content(outer)

        self._entry = Gtk.SearchEntry()
        self._entry.set_placeholder_text(
            "Search across all your sources…")
        self._entry.connect("search-changed", self._on_changed)
        # Down out of the entry: GTK picked the *last* filter chip.
        entry_keys = Gtk.EventControllerKey()
        entry_keys.connect("key-pressed", self._on_entry_key)
        self._entry.add_controller(entry_keys)
        outer.append(self._entry)

        # Type-filter chip row.
        self._type_filter: set[ContentType] | None = None
        self._type_chip_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL,
                                      spacing=8)
        self._type_chip_row.set_visible(False)
        self._type_chip_buttons: list[Gtk.ToggleButton] = []
        for label, types in _TYPE_FILTERS:
            btn = Gtk.ToggleButton(label=label)
            btn.add_css_class("pill")
            btn.set_active(types is None)
            btn.connect("toggled", self._on_type_chip, types)
            self._type_chip_row.append(btn)
            self._type_chip_buttons.append(btn)
        outer.append(self._type_chip_row)

        # Recent-queries chip row, hidden when the entry has text.
        self._recents_box = Gtk.FlowBox()
        self._recents_box.set_max_children_per_line(8)
        self._recents_box.set_selection_mode(Gtk.SelectionMode.NONE)
        self._recents_box.set_homogeneous(False)
        self._recents_box.add_css_class("couch-search-recents")
        outer.append(self._recents_box)
        self._refresh_recents()

        # Stack toggles between status, loading spinner, and results
        # so the empty-state label doesn't get stretched by the
        # FlowBox's homogeneous layout.
        self._stack = Gtk.Stack()
        self._stack.set_vexpand(True)
        outer.append(self._stack)

        self._status = Gtk.Label(label="Type to search.")
        self._status.add_css_class("title-3")
        self._status.set_valign(Gtk.Align.START)
        self._status.set_halign(Gtk.Align.CENTER)
        self._status.set_margin_top(48)
        self._stack.add_named(self._status, "status")

        # Loading state: spinner + label.
        loading = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        loading.set_valign(Gtk.Align.START)
        loading.set_halign(Gtk.Align.CENTER)
        loading.set_margin_top(48)
        spinner = Adw.Spinner()
        spinner.set_size_request(48, 48)
        loading.append(spinner)
        loading_label = Gtk.Label(label="Searching…")
        loading_label.add_css_class("title-3")
        loading.append(loading_label)
        self._stack.add_named(loading, "loading")

        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_vexpand(True)
        self._stack.add_named(scroller, "results")

        self._grid = Gtk.FlowBox()
        self._grid.set_max_children_per_line(8)
        self._grid.set_min_children_per_line(2)
        self._grid.set_selection_mode(Gtk.SelectionMode.NONE)
        self._grid.set_homogeneous(True)
        self._grid.connect("child-activated", self._on_child_activated)
        attach_grid_keynav(self._grid, on_exit=self._grid_exit)
        scroller.set_child(self._grid)

        self._stack.set_visible_child_name("status")

        input_.attach(self, self._on_action)
        input_.ensure_page_focus(self, lambda: self._entry)

    def _on_changed(self, *_a) -> None:
        if self._debounce_source:
            GLib.source_remove(self._debounce_source)
        self._debounce_source = GLib.timeout_add(220, self._fire_search)
        # Hide the recents chip row once the user starts typing.
        if self._entry.get_text().strip():
            self._recents_box.set_visible(False)
        else:
            self._refresh_recents()

    def _fire_search(self) -> bool:
        self._debounce_source = 0
        query = self._entry.get_text().strip()
        if not query:
            self._show_status("Type to search.")
            return False
        self._stack.set_visible_child_name("loading")
        self._inflight_token += 1
        token = self._inflight_token

        async def _go():
            local = await self._agg.search(self._profile, query)
            # Augment with TMDB hits when local results are sparse,
            # so the user sees discoverable matches even if their
            # library doesn't carry the title yet.
            if len(local) < 12:
                tmdb = await self._agg.search_tmdb(
                    self._profile, query, limit=24,
                )
                # Drop TMDB hits whose canonical_id duplicates a
                # local result.
                seen = {it.canonical_id for it in local
                        if it.canonical_id}
                tmdb = [it for it in tmdb if it.canonical_id not in seen]
                return local + tmdb
            return local

        async_loop.run_async(
            _go(),
            on_result=lambda items, t=token: self._on_results(t, items),
        )
        return False

    def _show_status(self, text: str) -> None:
        self._status.set_label(text)
        self._stack.set_visible_child_name("status")

    def _on_results(self, token: int, items: list[MediaItem]) -> None:
        if token != self._inflight_token:
            return
        if items:
            # Only persist queries that produced at least one hit.
            self._record_recent(self._entry.get_text().strip())
        self._all_results = items
        self._type_chip_row.set_visible(bool(items))
        self._render_results()

    def _render_results(self) -> None:
        items = getattr(self, "_all_results", []) or []
        if self._type_filter is not None:
            items = [it for it in items
                     if it.content_type in self._type_filter]
        if not items:
            self._show_status("No matches.")
            return
        child = self._grid.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self._grid.remove(child)
            child = nxt
        for it in items[:120]:
            append_grid_tile(self._grid, CouchTile(it, orientation="poster"))
        self._stack.set_visible_child_name("results")

    def _on_entry_key(self, _ctrl, keyval, _kc, _state) -> bool:
        if keyval not in (Gdk.KEY_Down, Gdk.KEY_KP_Down):
            return False
        chip = self._type_chip_row.get_first_child()
        if chip is not None and self._type_chip_row.get_visible():
            return chip.grab_focus()
        child = self._grid.get_first_child()
        return bool(child is not None and child.grab_focus())

    def _grid_exit(self, _dx: int, dy: int) -> bool:
        """Leaving the results grid upward returns to the filter chips
        (GTK's own upward escape from the grid does nothing)."""
        if dy < 0:
            chip = self._type_chip_row.get_first_child()
            if chip is not None and self._type_chip_row.get_visible():
                return chip.grab_focus()
            return self._entry.grab_focus()
        return False

    def _on_child_activated(self, _grid: Gtk.FlowBox,
                            child: Gtk.FlowBoxChild) -> None:
        tile = grid_tile_for(child)
        if tile is not None:
            self.emit("item-activated", tile.item)

    def _on_type_chip(self, btn: Gtk.ToggleButton,
                      types: set[ContentType] | None) -> None:
        if not btn.get_active():
            # Re-enable on attempt to deselect the active chip.
            if self._type_filter == types:
                btn.set_active(True)
            return
        for other in self._type_chip_buttons:
            if other is not btn and other.get_active():
                other.set_active(False)
        self._type_filter = types
        self._render_results()

    def _on_action(self, action: input_.Action) -> bool:
        return False

    # ------------------------------------------------------------------
    # recents
    # ------------------------------------------------------------------

    def _recents_key(self) -> str:
        return f"search.recent.{self._profile.id}"

    def _load_recents(self) -> list[str]:
        raw = db.get_setting(self._recents_key())
        if not raw:
            return []
        try:
            data = db.from_json(raw)
        except Exception:
            return []
        return [str(q) for q in data if isinstance(q, str)]

    def _save_recents(self, recents: list[str]) -> None:
        db.set_setting(self._recents_key(), db.to_json(recents))

    def _record_recent(self, query: str) -> None:
        if len(query) < _MIN_RECORD_LEN:
            return
        recents = self._load_recents()
        # Move to front; dedup case-insensitively.
        recents = [q for q in recents if q.lower() != query.lower()]
        recents.insert(0, query)
        recents = recents[:_MAX_RECENTS]
        self._save_recents(recents)
        self._refresh_recents()

    def _refresh_recents(self) -> None:
        child = self._recents_box.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self._recents_box.remove(child)
            child = nxt
        recents = self._load_recents()
        if not recents or self._entry.get_text().strip():
            self._recents_box.set_visible(False)
            return
        for q in recents:
            btn = Gtk.Button(label=q)
            btn.add_css_class("pill")
            btn.connect("clicked", lambda _b, qq=q: self._entry.set_text(qq))
            self._recents_box.append(btn)
        self._recents_box.set_visible(True)
