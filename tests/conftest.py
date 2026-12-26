"""Shared fixtures.

Everything runs against throwaway XDG dirs — set before GLib is
imported, because it caches them — so tests never see the real
database. ``couch.const`` is meson-generated; stub it so the suite runs
on an unbuilt tree.
"""

from __future__ import annotations

import asyncio
import os
import sys
import tempfile
import types

import pytest

_tmp = tempfile.mkdtemp(prefix="couch-tests-")
for _var in ("XDG_DATA_HOME", "XDG_CACHE_HOME", "XDG_CONFIG_HOME"):
    os.environ[_var] = os.path.join(_tmp, _var.lower())

_const = types.ModuleType("couch.const")
_const.APP_ID = "land.rob.couch"
_const.APP_NAME = "Couch"
_const.VERSION = "test"
_const.PKGDATADIR = _const.LOCALEDIR = ""
_const.TMDB_TOKEN = _const.TRAKT_CLIENT_ID = _const.TRAKT_CLIENT_SECRET = ""
sys.modules["couch.const"] = _const

import gi  # noqa: E402

for _ns, _version in (("Gtk", "4.0"), ("Gdk", "4.0"), ("Adw", "1")):
    gi.require_version(_ns, _version)


@pytest.fixture
def gtk():
    """GTK initialised; skips when there is no display."""
    from gi.repository import Adw, Gtk
    if not Gtk.init_check():
        pytest.skip("no display")
    Adw.init()


@pytest.fixture
def sync_async(monkeypatch):
    """Run coroutines handed to the async loop immediately."""
    from couch import async_loop

    def run_async(coro, on_result=None, on_error=None):
        try:
            result = asyncio.run(coro)
        except Exception as exc:
            if on_error is not None:
                on_error(exc)
            return
        if on_result is not None:
            on_result(result)

    monkeypatch.setattr(async_loop, "run_async", run_async)
    monkeypatch.setattr(async_loop, "call_on_main", lambda cb: cb())
