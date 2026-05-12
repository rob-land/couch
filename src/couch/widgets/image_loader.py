"""Lightweight async poster/backdrop loader with a disk cache.

Posters are fetched into ``cache_dir()/posters/<sha1>.bin`` then loaded
into ``GdkPixbuf`` on the GTK thread. We don't decode on the asyncio
thread to keep GdkPixbuf on a single thread.
"""

from __future__ import annotations

import asyncio
import hashlib
from pathlib import Path
from typing import Callable

from gi.repository import GdkPixbuf, Gio, GLib

from .. import async_loop, paths

import logging

log = logging.getLogger(__name__)

# In-memory record of in-flight requests so we don't fetch the same
# URL multiple times concurrently.
_inflight: dict[str, list[Callable[[GdkPixbuf.Pixbuf | None], None]]] = {}


def _cache_path(url: str) -> Path:
    digest = hashlib.sha1(url.encode("utf-8")).hexdigest()
    return paths.poster_cache_dir() / f"{digest}.bin"


def _load_from_disk(path: Path) -> GdkPixbuf.Pixbuf | None:
    try:
        return GdkPixbuf.Pixbuf.new_from_file(str(path))
    except GLib.Error as exc:
        log.exception(f"failed to decode {path}")
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
        return None


async def _download(url: str) -> bytes | None:
    try:
        import httpx
    except ImportError:
        return None
    try:
        async with httpx.AsyncClient(timeout=15.0,
                                     follow_redirects=True) as client:
            r = await client.get(url)
            r.raise_for_status()
            return r.content
    except Exception as exc:  # pragma: no cover
        log.exception(f"poster download failed {url}")
        return None


def fetch(url: str | None,
          callback: Callable[[GdkPixbuf.Pixbuf | None], None]) -> None:
    """Fetch ``url`` (cached) and call ``callback(pixbuf_or_none)``.

    Safe to call from the GTK main thread; ``callback`` always lands
    back on the GTK thread via ``GLib.idle_add``.
    """
    if not url:
        callback(None)
        return
    cache = _cache_path(url)
    if cache.exists():
        pb = _load_from_disk(cache)
        callback(pb)
        return

    queue = _inflight.setdefault(url, [])
    queue.append(callback)
    if len(queue) > 1:
        return  # already requested

    def on_bytes(data: bytes | None) -> None:
        cbs = _inflight.pop(url, [])
        if not data:
            for cb in cbs:
                cb(None)
            return
        try:
            cache.write_bytes(data)
        except OSError as exc:
            log.exception(f"failed to write {cache}")
        pb = _load_from_disk(cache)
        for cb in cbs:
            cb(pb)

    async_loop.run_async(_download(url), on_result=on_bytes)
