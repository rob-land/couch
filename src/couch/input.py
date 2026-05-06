"""Semantic-action input layer.

The shell consumes ``Action`` enums; remotes and keyboards both feed
into a single mapping table. Pages can pop a controller onto a window
to bind reactions without touching raw key codes.
"""

from __future__ import annotations

from enum import Enum
from typing import Callable

from gi.repository import Gdk, Gtk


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
    Gdk.KEY_Info: Action.INFO,
}


def lookup(keyval: int) -> Action | None:
    return _DEFAULT_MAP.get(keyval)


def attach(widget: Gtk.Widget,
           handler: Callable[[Action], bool]) -> Gtk.EventControllerKey:
    """Wire a key controller into ``widget``.

    ``handler`` receives the resolved ``Action`` and returns True to
    stop propagation. Unknown keys fall through.
    """
    ctrl = Gtk.EventControllerKey()

    def on_pressed(_c, keyval, _keycode, _state):
        action = lookup(keyval)
        if action is None:
            return False
        return handler(action)

    ctrl.connect("key-pressed", on_pressed)
    widget.add_controller(ctrl)
    return ctrl
