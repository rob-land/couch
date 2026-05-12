"""Logging configuration.

Couch runs as a long-lived shell on a TV-attached mini-PC; the app's
stdout typically isn't visible. Each run mirrors its log to a rotating
file the user can pull off the box:

    ~/.local/share/couch/couch.log          (host install)
    ~/.var/app/land.rob.couch/data/couch/couch.log
                                            (Flatpak)

Default level is INFO. Set ``COUCH_DEBUG=1`` in the environment, or
pass ``--debug`` on the command line, to bump to DEBUG.
"""

from __future__ import annotations

import logging
import logging.handlers
import os
import sys

from gi.repository import GLib


_LOG_FORMAT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"
_DATE_FORMAT = "%H:%M:%S"
_LOG_FILE_BYTES = 512 * 1024
_LOG_BACKUPS    = 2


def log_dir() -> str:
    path = os.path.join(GLib.get_user_data_dir(), "couch")
    os.makedirs(path, exist_ok=True)
    return path


def log_path() -> str:
    return os.path.join(log_dir(), "couch.log")


def is_debug() -> bool:
    if "--debug" in sys.argv:
        return True
    val = os.environ.get("COUCH_DEBUG", "").strip().lower()
    return val in ("1", "true", "yes", "on")


def configure_logging() -> None:
    """Configure the root logger. Idempotent — repeated calls reset
    handlers cleanly so a re-init from main() doesn't double-log.
    """
    level = logging.DEBUG if is_debug() else logging.INFO
    fmt = logging.Formatter(_LOG_FORMAT, datefmt=_DATE_FORMAT)

    root = logging.getLogger()
    root.setLevel(level)
    for h in list(root.handlers):
        root.removeHandler(h)

    stream = logging.StreamHandler()
    stream.setFormatter(fmt)
    root.addHandler(stream)

    try:
        path = log_path()
        file_handler = logging.handlers.RotatingFileHandler(
            path,
            maxBytes=_LOG_FILE_BYTES,
            backupCount=_LOG_BACKUPS,
            encoding="utf-8",
        )
        file_handler.setFormatter(fmt)
        root.addHandler(file_handler)
        logging.getLogger(__name__).info(
            "logging configured: level=%s file=%s",
            logging.getLevelName(level), path)
    except Exception:
        logging.getLogger(__name__).exception(
            "file logging setup failed; continuing with stream only")
