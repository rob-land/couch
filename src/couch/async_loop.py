"""Single asyncio loop on a daemon thread, shared across all I/O.

GTK runs on the main thread. Network code runs on the asyncio thread.
Submit awaitables with ``run_async``; results land back on the GTK
main loop via ``GLib.idle_add``.
"""

from __future__ import annotations

import asyncio
import threading
from typing import Any, Awaitable, Callable, TypeVar

from gi.repository import GLib

import logging

log = logging.getLogger(__name__)


T = TypeVar("T")

_loop: asyncio.AbstractEventLoop | None = None
_thread: threading.Thread | None = None


def _run_loop(loop: asyncio.AbstractEventLoop) -> None:
    asyncio.set_event_loop(loop)
    try:
        loop.run_forever()
    finally:
        loop.close()


def start() -> asyncio.AbstractEventLoop:
    """Start the background loop. Idempotent."""
    global _loop, _thread
    if _loop is not None:
        return _loop
    _loop = asyncio.new_event_loop()
    _thread = threading.Thread(
        target=_run_loop, args=(_loop,), name="couch-async", daemon=True,
    )
    _thread.start()
    return _loop


def stop() -> None:
    global _loop, _thread
    if _loop is None:
        return
    loop = _loop
    _loop = None
    loop.call_soon_threadsafe(loop.stop)
    if _thread is not None:
        _thread.join(timeout=2.0)
    _thread = None


def run_async(
    coro: Awaitable[T],
    on_result: Callable[[T], Any] | None = None,
    on_error: Callable[[BaseException], Any] | None = None,
) -> "asyncio.Future[T]":
    """Schedule ``coro`` on the async loop. Callbacks fire on the GTK thread.

    ``on_result`` receives the awaited value. ``on_error`` receives the
    exception. Both are dispatched via ``GLib.idle_add`` so they may
    safely touch widgets.
    """
    loop = start()
    future = asyncio.run_coroutine_threadsafe(_wrap(coro), loop)

    def _done(fut: "asyncio.Future[T]") -> None:
        try:
            value = fut.result()
        except BaseException as exc:
            log.exception("async task failed")
            if on_error is not None:
                GLib.idle_add(_invoke_one, on_error, exc)
            return
        if on_result is not None:
            GLib.idle_add(_invoke_one, on_result, value)

    future.add_done_callback(_done)
    return future


async def _wrap(awaitable: Awaitable[T]) -> T:
    return await awaitable


def _invoke_one(callback: Callable[..., Any], arg: Any) -> bool:
    try:
        callback(arg)
    except BaseException as exc:
        log.exception("async callback failed")
    return False  # don't reschedule


def call_on_main(callback: Callable[[], Any]) -> None:
    """Run ``callback`` on the GTK main loop."""
    GLib.idle_add(_invoke_zero, callback)


def _invoke_zero(callback: Callable[[], Any]) -> bool:
    try:
        callback()
    except BaseException as exc:
        log.exception("idle callback failed")
    return False
