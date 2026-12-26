"""Pop-up list of choices for a menu button.

Works the same with a D-pad and a mouse: it opens on the current
choice, Up/Down move through everything in it, OK or a click picks.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import NamedTuple

from gi.repository import Gdk, Gtk


class Choice(NamedTuple):
    label: str
    #: Called when picked; None makes the row a plain message.
    activate: Callable[[], None] | None
    selected: bool = False


class ChoicePopover(Gtk.Popover):
    __gtype_name__ = "CouchChoicePopover"

    #: Long track lists scroll rather than run off the screen.
    MAX_LIST_HEIGHT = 420

    def __init__(self, button: Gtk.MenuButton,
                 choices: Callable[[], list[Choice]],
                 extra: Callable[[], tuple[Gtk.Widget, list[Gtk.Widget]]]
                 | None = None) -> None:
        """``choices`` is asked for the rows each time ``button`` opens
        us. ``extra`` can supply a widget to go under them, with the
        controls in it that Up/Down should stop at."""
        super().__init__()
        self._get_choices = choices
        self._get_extra = extra
        self._choices: list[Choice] = []
        self._initial_row: Gtk.ListBoxRow | None = None
        #: Everything Up/Down stops at, top to bottom.
        self._stops: list[Gtk.Widget] = []

        self._box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.set_child(self._box)

        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self._on_key)
        self._box.add_controller(keys)

        self.connect("map", self._on_map)
        button.set_popover(self)
        button.set_create_popup_func(lambda _button: self._rebuild())

    def _rebuild(self) -> None:
        while (child := self._box.get_first_child()) is not None:
            self._box.remove(child)

        self._choices = self._get_choices()
        self._initial_row = None
        self._stops = []
        listbox = Gtk.ListBox()
        listbox.add_css_class("couch-track-picker")
        listbox.set_selection_mode(Gtk.SelectionMode.NONE)
        listbox.connect("row-activated", self._on_row_activated)
        # Reserve the marker's space only in lists that use it.
        marked = any(c.selected for c in self._choices)
        for choice in self._choices:
            prefix = ("● " if choice.selected else "   ") if marked else ""
            row = Gtk.ListBoxRow()
            row.add_css_class("couch-track-row")
            row.set_activatable(choice.activate is not None)
            row.set_child(Gtk.Label(label=prefix + choice.label, xalign=0.0,
                                    margin_top=10, margin_bottom=10,
                                    margin_start=14, margin_end=14))
            listbox.append(row)
            self._stops.append(row)
            if choice.selected or self._initial_row is None:
                self._initial_row = row

        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_propagate_natural_height(True)
        scroller.set_propagate_natural_width(True)
        scroller.set_max_content_height(self.MAX_LIST_HEIGHT)
        scroller.set_child(listbox)
        self._box.append(scroller)
        if self._get_extra is not None:
            widget, stops = self._get_extra()
            self._box.append(widget)
            self._stops.extend(stops)

    def _on_map(self, _popover) -> None:
        if self._initial_row is not None:
            self._initial_row.grab_focus()

    def _on_row_activated(self, _listbox, row: Gtk.ListBoxRow) -> None:
        activate = self._choices[row.get_index()].activate
        self.popdown()
        if activate is not None:
            activate()

    def _on_key(self, _ctrl, keyval, _keycode, _state) -> bool:
        # GTK alone won't do: focus doesn't leave the scrolled list, and
        # sliders use Up/Down to change their value.
        if keyval in (Gdk.KEY_Up, Gdk.KEY_KP_Up):
            step = -1
        elif keyval in (Gdk.KEY_Down, Gdk.KEY_KP_Down):
            step = 1
        else:
            return False
        current = next(
            (i for i, w in enumerate(self._stops) if w.is_focus()), None)
        if current is None:
            self._on_map(self)
        elif 0 <= current + step < len(self._stops):
            self._stops[current + step].grab_focus()
        return True
