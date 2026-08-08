"""Semantic-action input layer.

The shell consumes ``Action`` enums; remotes and keyboards both feed
into a single mapping table. Pages can pop a controller onto a window
to bind reactions without touching raw key codes.
"""

from __future__ import annotations

from collections.abc import Callable
from enum import Enum

from gi.repository import Adw, Gdk, Gtk


class Action(str, Enum):
    UP = "up"
    DOWN = "down"
    LEFT = "left"
    RIGHT = "right"
    OK = "ok"
    BACK = "back"
    HOME = "home"
    PLAY_PAUSE = "play_pause"
    STOP = "stop"
    NEXT = "next"
    PREV = "prev"
    SEEK_FORWARD = "seek_forward"
    SEEK_BACKWARD = "seek_backward"
    VOLUME_UP = "volume_up"
    VOLUME_DOWN = "volume_down"
    MUTE = "mute"
    SEARCH = "search"
    INFO = "info"
    HELP = "help"


# Default keyboard mapping. TV remotes typically emit standard HID keys;
# the same map covers most BT remotes plus desktop keyboards.
_DEFAULT_MAP: dict[int, Action] = {
    Gdk.KEY_Up: Action.UP,
    Gdk.KEY_Down: Action.DOWN,
    Gdk.KEY_Left: Action.LEFT,
    Gdk.KEY_Right: Action.RIGHT,
    Gdk.KEY_KP_Up: Action.UP,
    Gdk.KEY_KP_Down: Action.DOWN,
    Gdk.KEY_KP_Left: Action.LEFT,
    Gdk.KEY_KP_Right: Action.RIGHT,
    Gdk.KEY_Return: Action.OK,
    Gdk.KEY_KP_Enter: Action.OK,
    Gdk.KEY_space: Action.PLAY_PAUSE,
    Gdk.KEY_Escape: Action.BACK,
    Gdk.KEY_BackSpace: Action.BACK,
    Gdk.KEY_Home: Action.HOME,
    Gdk.KEY_AudioPlay: Action.PLAY_PAUSE,
    Gdk.KEY_AudioStop: Action.STOP,
    Gdk.KEY_AudioNext: Action.NEXT,
    Gdk.KEY_AudioPrev: Action.PREV,
    Gdk.KEY_AudioForward: Action.SEEK_FORWARD,
    Gdk.KEY_AudioRewind: Action.SEEK_BACKWARD,
    Gdk.KEY_AudioRaiseVolume: Action.VOLUME_UP,
    Gdk.KEY_AudioLowerVolume: Action.VOLUME_DOWN,
    Gdk.KEY_AudioMute: Action.MUTE,
    Gdk.KEY_Search: Action.SEARCH,
    Gdk.KEY_Find: Action.SEARCH,
    Gdk.KEY_slash: Action.SEARCH,         # standard "/" shortcut
    Gdk.KEY_Info: Action.INFO,
    Gdk.KEY_i: Action.INFO,               # keyboards have no Info key
    Gdk.KEY_Menu: Action.INFO,            # many remotes label it Menu
    Gdk.KEY_F1: Action.HELP,
    Gdk.KEY_question: Action.HELP,        # Shift+/ for "?"
    Gdk.KEY_Help: Action.HELP,
}


def lookup(keyval: int) -> Action | None:
    return _DEFAULT_MAP.get(keyval)


def attach(widget: Gtk.Widget,
           handler: Callable[[Action], bool]) -> Gtk.EventControllerKey:
    """Wire a key controller into ``widget``.

    ``handler`` receives the resolved ``Action`` and returns True to
    stop propagation. Unknown keys fall through.

    BACK is special-cased: if ``handler`` doesn't claim it, we walk up
    to the nearest ``Adw.NavigationView`` and pop. Some Wayland
    sessions don't deliver Escape to AdwNavigationView's built-in
    shortcut, so we make the behavior explicit.
    """
    ctrl = Gtk.EventControllerKey()

    def on_pressed(_c, keyval, _keycode, _state):
        action = lookup(keyval)
        if action is None:
            return False
        if handler(action):
            return True
        if action is Action.BACK and _pop_nearest_nav(widget):
            return True
        return False

    ctrl.connect("key-pressed", on_pressed)
    widget.add_controller(ctrl)
    return ctrl


def _pop_nearest_nav(widget: Gtk.Widget) -> bool:
    parent = widget.get_parent()
    while parent is not None:
        if isinstance(parent, Adw.NavigationView):
            # Don't pop the bottom of the stack.
            if parent.get_previous_page(parent.get_visible_page()) is not None:
                parent.pop()
                return True
            return False
        parent = parent.get_parent()
    return False


def ensure_page_focus(page, preferred=None) -> None:
    """Give keyboard focus to ``page`` when it is shown.

    Pushing an ``Adw.NavigationPage`` does not move keyboard focus: it
    stays on the now-covered page, so the new page shows no focus ring
    and D-pad events keep going to hidden widgets (activating one
    pushes yet another page on top). On "shown", if focus is not
    already inside the page, focus ``preferred()`` when given (and
    mapped), else the first focusable child.

    Popping is unaffected: "shown" fires for the revealed page too,
    but GTK restores focus into it first, so the guard no-ops.
    """
    def _take(_page, *_a):
        root = page.get_root()
        focus = root.get_focus() if root else None
        if focus is not None and focus.is_ancestor(page):
            return
        target = preferred() if preferred is not None else None
        if target is not None and target.grab_focus():
            return
        page.child_focus(Gtk.DirectionType.TAB_FORWARD)

    page.connect("shown", _take)
