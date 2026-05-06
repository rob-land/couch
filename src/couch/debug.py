"""Debug logging gated behind --debug flag.

Use ``debug.log`` / ``debug.exception`` from any module. They no-op
unless ``debug.enable()`` has been called from the entry point.
"""

from __future__ import annotations

import sys
import traceback

_enabled = False


def enable() -> None:
    global _enabled
    _enabled = True


def is_enabled() -> bool:
    return _enabled


def log(msg: str, *args: object) -> None:
    if not _enabled:
        return
    if args:
        msg = msg % args
    print(f"[couch] {msg}", file=sys.stderr, flush=True)


def exception(msg: str, exc: BaseException) -> None:
    if not _enabled:
        return
    print(f"[couch] {msg}: {exc!r}", file=sys.stderr, flush=True)
    traceback.print_exception(type(exc), exc, exc.__traceback__, file=sys.stderr)
