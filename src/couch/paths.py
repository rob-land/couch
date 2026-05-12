"""Filesystem paths Couch uses for persistent state.

Honours XDG when set; falls back to ``~/.local/share`` and ``~/.cache``.
Inside Flatpak these resolve under ``~/.var/app/land.rob.couch/`` so
profiles, watch state and cached posters survive upgrades.
"""

from __future__ import annotations

import os
from pathlib import Path

from gi.repository import GLib


def data_dir() -> Path:
    base = Path(GLib.get_user_data_dir()) / "couch"
    base.mkdir(parents=True, exist_ok=True)
    return base


def cache_dir() -> Path:
    base = Path(GLib.get_user_cache_dir()) / "couch"
    base.mkdir(parents=True, exist_ok=True)
    return base


def config_dir() -> Path:
    base = Path(GLib.get_user_config_dir()) / "couch"
    base.mkdir(parents=True, exist_ok=True)
    return base


def db_path() -> Path:
    return data_dir() / "couch.db"


def avatars_dir() -> Path:
    p = data_dir() / "avatars"
    p.mkdir(parents=True, exist_ok=True)
    return p


def poster_cache_dir() -> Path:
    p = cache_dir() / "posters"
    p.mkdir(parents=True, exist_ok=True)
    return p
