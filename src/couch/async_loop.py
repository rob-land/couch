"""Instance-owned asyncio loop on a daemon thread.

The Application owns one ``AsyncRunner``; everything network-side
submits coroutines through it. Results land back on the GTK main
thread via ``GLib.idle_add`` so callbacks can touch widgets safely.

The module-level ``run_async`` / ``call_on_main`` shims are kept for
ergonomics — they delegate to ``Adw.Application.get_default().runner``
so existing call sites don't have to learn a new API.
"""

from __future__ import annotations

import asyncio
import logging
import threading
from collections.abc import Awaitable, Callable
from concurrent.futures import Future
from typing import Any, TypeVar

from gi.repository import Adw, GLib

log = logging.getLogger(__name__)


T = TypeVar("T")


class AsyncRunner:
    """A dedicated thread running an asyncio event loop.

    One per Application. Built in ``do_startup`` and shut down in
    ``do_shutdown``. Submit coroutines from the GTK thread with
    ``submit(coro)`` (returns a ``concurrent.futures.Future``) or
    ``run_async(coro, on_result=…, on_error=…)`` to also schedule
    callbacks back on the main loop.
    """

    def __init__(self, name: str = "couch-async") -> None:
        self.loop = asyncio.new_event_loop()
        self._ready = threading.Event()
        self._thread = threading.Thread(
            target=self._run, name=name, daemon=True,
        )
        self._thread.start()
        self._ready.wait()

    def _run(self) -> None:
        # CRITICAL: bind the loop to this thread before run_forever.
        # Without it, run_coroutine_threadsafe misbehaves silently.
        asyncio.set_event_loop(self.loop)
        self._ready.set()
        try:
            self.loop.run_forever()
        finally:
            try:
                pending = asyncio.all_tasks(self.loop)
                for task in pending:
                    task.cancel()
                self.loop.run_until_complete(
                    asyncio.gather(*pending, return_exceptions=True)
                )
            finally:
                self.loop.close()

    def submit(self, coro: Awaitable[T]) -> Future:
        """Low-level: submit ``coro`` to the loop, return its Future."""
        return asyncio.run_coroutine_threadsafe(_wrap(coro), self.loop)

    def run_async(
        self,
        coro: Awaitable[T],
        on_result: Callable[[T], Any] | None = None,
        on_error: Callable[[BaseException], Any] | None = None,
    ) -> Future:
        """Submit ``coro`` and (optionally) schedule callbacks on the
        GTK main loop. Both callbacks are dispatched via
        ``GLib.idle_add`` so they may touch widgets.
        """
        future = self.submit(coro)
        if on_result is not None or on_error is not None:
            future.add_done_callback(_make_done_cb(on_result, on_error))
        return future

    def call_on_main(self, callback: Callable[[], Any]) -> None:
        """Run ``callback`` (zero-arg) on the GTK main loop."""
        GLib.idle_add(_invoke_zero, callback)

    def stop(self, timeout: float = 2.0) -> None:
        """Stop the loop and join the thread."""
        self.loop.call_soon_threadsafe(self.loop.stop)
        self._thread.join(timeout=timeout)


# ── module-level shims (delegate to the active Application's runner) ──

def _current() -> AsyncRunner:
    app = Adw.Application.get_default()
    if app is None or not hasattr(app, "runner"):
        raise RuntimeError(
            "async_loop used before AsyncRunner started; "
            "ensure Application.do_startup creates self.runner"
        )
    return app.runner


def run_async(
    coro: Awaitable[T],
    on_result: Callable[[T], Any] | None = None,
    on_error: Callable[[BaseException], Any] | None = None,
) -> Future:
    return _current().run_async(coro, on_result=on_result, on_error=on_error)


def call_on_main(callback: Callable[[], Any]) -> None:
    _current().call_on_main(callback)


# ── internals ───────────────────────────────────────────────────────────


async def _wrap(awaitable: Awaitable[T]) -> T:
    return await awaitable


def _make_done_cb(
    on_result: Callable[[Any], Any] | None,
    on_error: Callable[[BaseException], Any] | None,
) -> Callable[[Future], None]:
    def _done(fut: Future) -> None:
        try:
            value = fut.result()
        except BaseException as exc:
            log.exception("async task failed")
            if on_error is not None:
                GLib.idle_add(_invoke_one, on_error, exc)
            return
        if on_result is not None:
            GLib.idle_add(_invoke_one, on_result, value)
    return _done


def _invoke_zero(callback: Callable[[], Any]) -> bool:
    try:
        callback()
    except BaseException:
        log.exception("idle callback failed")
    return False  # don't reschedule


def _invoke_one(callback: Callable[[Any], Any], arg: Any) -> bool:
    try:
        callback(arg)
    except BaseException:
        log.exception("idle callback failed")
    return False
