"""Playback page package.

The original `pages/playback.py` was a 1288-line single-class file.
The PlaybackPage class is assembled in `playback.py` from feature
mixins (`_osd`, `_mpv`, `_controls`, `_autoplay`, `_pickers`). External
imports still work via `from .pages.playback import PlaybackPage`.
"""

from .playback import PlaybackPage

__all__ = ["PlaybackPage"]
