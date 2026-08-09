"""Media tile widget — a poster + title + optional progress bar.

Activated tiles emit ``activated`` carrying the underlying ``MediaItem``
so the parent page can navigate to a detail page or start playback.
"""

from __future__ import annotations

from gi.repository import Gdk, GLib, GObject, Gtk

from ..models import ContentType, MediaItem
from . import image_loader


class CouchTile(Gtk.Button):
    __gtype_name__ = "CouchTile"

    __gsignals__ = {
        "activated-item": (GObject.SignalFlags.RUN_FIRST, None, (object,)),
    }

    def __init__(self, item: MediaItem, *,
                 orientation: str = "poster") -> None:
        super().__init__()
        self.item = item
        self._orientation = orientation
        self.add_css_class("couch-tile")
        self.set_has_frame(False)
        self.set_can_focus(True)
        self.set_focusable(True)

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.set_child(outer)

        # Poster / backdrop with progress overlay.
        overlay = Gtk.Overlay()
        outer.append(overlay)

        self._image = Gtk.Picture()
        self._image.set_can_shrink(True)
        self._image.set_content_fit(Gtk.ContentFit.COVER)
        if orientation == "backdrop":
            self._image.add_css_class("couch-tile-backdrop")
            self._image.set_size_request(320, 180)
        else:
            self._image.add_css_class("couch-tile-poster")
            self._image.set_size_request(180, 270)
        overlay.set_child(self._image)

        # Source badge (top-right). Prefer the provider's bundled
        # logo; fall back to a single-letter pill for unknown
        # providers so the corner isn't empty.
        if item.provider_id:
            badge = self._build_badge()
            badge.set_halign(Gtk.Align.END)
            badge.set_valign(Gtk.Align.START)
            overlay.add_overlay(badge)
        else:
            # TMDB-only items (Trending, Suggested, etc.) show an
            # availability indicator instead of a source badge so the
            # user knows whether tapping will land in their library.
            avail = item.extras.get("available_in") if item.extras else None
            indicator = Gtk.Label()
            if avail:
                indicator.set_label("✓ In library")
                indicator.add_css_class("couch-tile-availability-yes")
                indicator.set_tooltip_text(
                    "Available on " + ", ".join(avail))
            else:
                indicator.set_label("Not in library")
                indicator.add_css_class("couch-tile-availability-no")
            indicator.set_halign(Gtk.Align.END)
            indicator.set_valign(Gtk.Align.START)
            overlay.add_overlay(indicator)

        # Progress bar (bottom).
        if item.progress_fraction and 0.01 < item.progress_fraction < 0.99:
            track = Gtk.Box()
            track.add_css_class("couch-progress-track")
            track.set_valign(Gtk.Align.END)
            fill = Gtk.Box()
            fill.add_css_class("couch-progress-fill")
            fill.set_halign(Gtk.Align.START)
            fill.set_valign(Gtk.Align.END)
            # GTK4 doesn't expose easy proportional layout; emulate with
            # a target width once we know our allocation.
            track.append(fill)

            def _on_alloc(_w, alloc):
                w = max(0, int(alloc.width * (item.progress_fraction or 0)))
                fill.set_size_request(w, 4)
            track.connect("notify::width-request", lambda *_: None)

            def _resize(*_a):
                width = self.get_allocated_width()
                if width <= 0:
                    return False
                fill.set_size_request(
                    int(width * (item.progress_fraction or 0)), 4,
                )
                return False

            self.connect("map", _resize)
            self.connect("notify::default-width", _resize)
            overlay.add_overlay(track)

        # Title + subtitle. For episodes, the series name takes the
        # title slot (it's the more important identifier in a mixed
        # rail) and the episode title becomes a secondary line.
        primary_text = self._primary_label()
        title = Gtk.Label(label=primary_text, xalign=0.0)
        title.add_css_class("couch-tile-title")
        title.set_ellipsize(3)  # PANGO_ELLIPSIZE_END
        title.set_max_width_chars(20)
        title.set_lines(2)
        title.set_wrap(True)
        outer.append(title)

        subtitle_text = self._subtitle()
        if subtitle_text:
            subtitle = Gtk.Label(label=subtitle_text, xalign=0.0)
            subtitle.add_css_class("couch-tile-subtitle")
            subtitle.set_ellipsize(3)
            outer.append(subtitle)

        self.connect("clicked", self._on_clicked)

        url = item.poster_url if orientation == "poster" else (
            item.backdrop_url or item.poster_url
        )
        image_loader.fetch(url, self._on_image)

        # When this tile gains focus, the rail does the leanback
        # alignment (rail centered in the page, tile fully visible
        # with a peek). The viewport's own scroll-to-focus is disabled
        # rail-side; the 50ms timeout just lets layout settle before
        # we measure bounds.
        focus_ctrl = Gtk.EventControllerFocus()
        focus_ctrl.connect(
            "enter",
            lambda *_: GLib.timeout_add(50, self._kick_rail_scroll),
        )
        self.add_controller(focus_ctrl)

    def _kick_rail_scroll(self) -> bool:
        # Held or fast key presses queue one pending alignment per tile
        # the focus passed through. A stale one must not run: it would
        # scroll the rail back toward a tile that no longer has focus,
        # which reads as the selection sticking or jumping backwards
        # (field report 2026-08-02).
        root = self.get_root()
        if root is not None and root.get_focus() is not self:
            return False
        # Walk up to find a CouchRail ancestor. Imported lazily to
        # avoid a circular import at module load time.
        from .rail import CouchRail
        parent = self.get_parent()
        while parent is not None and not isinstance(parent, CouchRail):
            parent = parent.get_parent()
        if parent is not None:
            try:
                parent.align_focus(self)
            except Exception:
                # Loud, not silent: a swallowed AttributeError here hid
                # the fact that rail scrolling was dead code for weeks.
                import logging
                logging.getLogger(__name__).exception("align_focus failed")
        return False

    _PROVIDER_LOGOS = {
        "jellyfin": "/land/rob/couch/providers/jellyfin.svg",
    }

    def _build_badge(self) -> Gtk.Widget:
        provider_type = self.item.provider_id.split("-", 1)[0]
        source_name = (self.item.extras or {}).get("source_display_name") or ""
        logo_path = self._PROVIDER_LOGOS.get(provider_type)
        if logo_path:
            try:
                img = Gtk.Image.new_from_resource(logo_path)
                img.add_css_class("couch-tile-source-logo")
                img.set_pixel_size(28)
                if source_name:
                    img.set_tooltip_text(source_name)
                return img
            except Exception:
                pass
        # Fallback pill. Initial the *source* ("PeerTube" -> P), not the
        # plugin host: several Grayjay sources would otherwise all badge
        # a meaningless "G" and become indistinguishable on the shelf.
        label = Gtk.Label(
            label=((source_name or provider_type)[:1].upper() or "?"))
        label.add_css_class("couch-tile-source-badge")
        if source_name:
            label.set_tooltip_text(source_name)
        return label

    def _primary_label(self) -> str:
        item = self.item
        if item.content_type is ContentType.EPISODE:
            return item.extras.get("series_name") or item.title
        return item.title

    def _subtitle(self) -> str:
        item = self.item
        # When the item has resume progress, surface a relative
        # "Watched X ago" instead of the year so the Continue Watching
        # rail tells the user when they last touched it.
        rel = self._relative_played()
        if item.content_type is ContentType.EPISODE:
            tag = self._episode_tag()
            ep_title = item.title
            base: str
            if tag and ep_title and ep_title not in (item.extras.get("series_name") or ""):
                base = f"{tag} · {ep_title}"
            elif tag:
                base = tag
            else:
                base = ep_title or ""
            if rel:
                return f"{base} · {rel}" if base else rel
            return base
        if rel:
            return rel
        if item.content_type is ContentType.VIDEO:
            # Feed clips have no year and no useful runtime; who made it
            # is the thing that helps you choose.
            return (item.extras or {}).get("author") or ""
        if item.year:
            return str(item.year)
        if item.content_type is ContentType.MUSIC_ALBUM:
            return "Album"
        return ""

    def _relative_played(self) -> str:
        last_played = self.item.extras.get("last_played")
        if not last_played or not self.item.progress_fraction:
            return ""
        from datetime import datetime, timezone
        try:
            # Jellyfin returns ISO 8601 with trailing Z.
            ts = datetime.fromisoformat(str(last_played).replace("Z", "+00:00"))
        except Exception:
            return ""
        now = datetime.now(timezone.utc)
        delta = now - ts
        secs = delta.total_seconds()
        if secs < 60:
            return "just now"
        if secs < 3600:
            return f"{int(secs // 60)}m ago"
        if secs < 86400:
            return f"{int(secs // 3600)}h ago"
        days = int(secs // 86400)
        if days == 1:
            return "yesterday"
        if days < 30:
            return f"{days}d ago"
        if days < 365:
            return f"{days // 30}mo ago"
        return f"{days // 365}y ago"

    def _episode_tag(self) -> str:
        item = self.item
        s = item.season_index
        e = item.episode_index
        if s is not None and e is not None:
            return f"S{s:02d}E{e:02d}"
        if e is not None:
            return f"Ep {e}"
        return ""

    def _on_image(self, pixbuf) -> None:
        if pixbuf is None:
            return
        try:
            from gi.repository import Gdk
            tex = Gdk.Texture.new_for_pixbuf(pixbuf)
            self._image.set_paintable(tex)
        except Exception:
            self._image.set_pixbuf(pixbuf)

    def _on_clicked(self, *_a) -> None:
        self.emit("activated-item", self.item)


def append_grid_tile(flowbox: Gtk.FlowBox, tile: "CouchTile") -> Gtk.Widget:
    """Append ``tile`` to ``flowbox`` so D-pad navigation works.

    GtkFlowBox moves focus between its GtkFlowBoxChild wrappers. When a
    focusable widget *inside* a wrapper holds focus instead, the arrow
    keys do nothing at all — the events arrive, the focus never moves
    (QA 2026-08-02: whole grids were unnavigable). So a tile in a grid
    must not be focusable itself; the wrapper takes focus, the CSS
    draws the ring via ``flowboxchild:focus > .couch-tile``, and
    ``GtkFlowBox::child-activated`` carries activation.

    Rails are unaffected: there the tile sits in a plain GtkBox and
    must keep its own focusability.
    """
    flowbox.append(tile)
    tile.set_focusable(False)
    tile.set_can_focus(False)
    return tile.get_parent()


def attach_grid_keynav(flowbox: Gtk.FlowBox, on_exit=None) -> None:
    """Explicit arrow-key navigation for a tile grid.

    GtkFlowBox's built-in keynav never moves focus here — verified with
    the events arriving at the window and focus sitting on the tile
    *and* on the GtkFlowBoxChild (QA 2026-08-02). Rather than depend on
    it, walk the children ourselves. Rows are derived from the actual
    allocations, so the grid navigates exactly as it looks, whatever
    the current column count.

    Movement that would leave the grid is offered to ``on_exit(dx, dy)``
    — GTK's own escape from a grid is unreliable, so pages that have
    somewhere to go (a filter row above) say so explicitly. Return True
    from it to consume the key.
    """
    def on_key(_ctrl, keyval, _keycode, _state):
        deltas = {
            Gdk.KEY_Left: (-1, 0), Gdk.KEY_KP_Left: (-1, 0),
            Gdk.KEY_Right: (1, 0), Gdk.KEY_KP_Right: (1, 0),
            Gdk.KEY_Up: (0, -1), Gdk.KEY_KP_Up: (0, -1),
            Gdk.KEY_Down: (0, 1), Gdk.KEY_KP_Down: (0, 1),
        }
        delta = deltas.get(keyval)
        if delta is None:
            return False
        root = flowbox.get_root()
        focus = root.get_focus() if root is not None else None
        if focus is None:
            return False
        # The focus may sit on the wrapper or on something inside it.
        child = focus
        while child is not None and not isinstance(child, Gtk.FlowBoxChild):
            child = child.get_parent()
        if child is None or child.get_parent() is not flowbox:
            return False

        rows: list[list[Gtk.FlowBoxChild]] = []
        cur = flowbox.get_first_child()
        last_y = None
        while cur is not None:
            ok, bounds = cur.compute_bounds(flowbox)
            y = round(bounds.get_y()) if ok else 0
            if last_y is None or y != last_y:
                rows.append([cur])
                last_y = y
            else:
                rows[-1].append(cur)
            cur = cur.get_next_sibling()

        pos = next((( r, c) for r, row in enumerate(rows)
                    for c, w in enumerate(row) if w is child), None)
        if pos is None:
            return False
        row_i, col_i = pos
        dx, dy = delta
        if dy:
            row_i += dy
            if not 0 <= row_i < len(rows):
                return bool(on_exit and on_exit(dx, dy))
            col_i = min(col_i, len(rows[row_i]) - 1)
        else:
            col_i += dx
            if col_i < 0 or col_i >= len(rows[row_i]):
                return bool(on_exit and on_exit(dx, dy))
        target = rows[row_i][col_i]
        # Land focus the same way it currently sits: on the wrapper for
        # grids built with append_grid_tile, or on the inner widget for
        # grids whose tiles stay focusable (the profile picker), so the
        # matching :focus ring shows either way.
        if focus is child:
            target.grab_focus()
        elif not target.child_focus(Gtk.DirectionType.TAB_FORWARD):
            target.grab_focus()
        # child_focus() can report success without actually moving
        # focus (a wrapper whose only child is non-focusable); losing
        # focus entirely deadens every later keypress, so verify.
        if root is not None and root.get_focus() is None:
            target.grab_focus()
        return True

    ctrl = Gtk.EventControllerKey()
    ctrl.connect("key-pressed", on_key)
    flowbox.add_controller(ctrl)


def grid_tile_for(child: Gtk.Widget) -> "CouchTile | None":
    """The CouchTile inside a GtkFlowBoxChild, if any."""
    inner = child.get_child() if isinstance(child, Gtk.FlowBoxChild) else child
    return inner if isinstance(inner, CouchTile) else None


class CouchSkeletonTile(Gtk.Box):
    """Placeholder shown while a rail is loading."""

    __gtype_name__ = "CouchSkeletonTile"

    def __init__(self, *, orientation: str = "poster") -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.add_css_class("couch-skeleton")
        if orientation == "backdrop":
            self.set_size_request(320, 180)
        else:
            self.set_size_request(180, 270)
