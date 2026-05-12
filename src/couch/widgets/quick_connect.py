"""Quick Connect view — pairs a Jellyfin server without typed passwords.

Both ``SignInDialog`` and ``AddSourceDialog`` host this widget. It owns
the polling lifecycle: initiate on map, poll every two seconds, stop
when authenticated / cancelled / unmapped.

Designed for D-pad use: the only focusable controls are the action
buttons; the code itself is large enough to read across the room.
"""

from __future__ import annotations

from typing import Callable

from gi.repository import Adw, GLib, GObject, Gtk

from .. import async_loop
from ..models import AuthStatus
from ..providers.jellyfin import JellyfinProvider

import logging

log = logging.getLogger(__name__)


_POLL_SECONDS = 2


class QuickConnectView(Gtk.Box):
    """Self-contained Quick Connect flow tied to one provider instance.

    Emits:
      - ``authenticated(AuthStatus)`` on success or hard failure
      - ``use-password``               when the user opts into password
      - ``cancelled``                  when the user backs out
    """

    __gtype_name__ = "CouchQuickConnectView"

    __gsignals__ = {
        "authenticated": (GObject.SignalFlags.RUN_FIRST, None, (object,)),
        "use-password":  (GObject.SignalFlags.RUN_FIRST, None, ()),
        "cancelled":     (GObject.SignalFlags.RUN_FIRST, None, ()),
    }

    def __init__(self, provider: JellyfinProvider, *,
                 server_label: str = "",
                 allow_password_fallback: bool = True) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL,
                         spacing=24)
        self._provider = provider
        self._secret: str | None = None
        self._poll_source: int = 0
        self._stopped: bool = False

        self.set_margin_top(24)
        self.set_margin_bottom(24)
        self.set_margin_start(36)
        self.set_margin_end(36)

        # --- header ---------------------------------------------------
        title = Gtk.Label(label="Quick Connect")
        title.add_css_class("title-1")
        title.set_halign(Gtk.Align.CENTER)
        self.append(title)

        if server_label:
            server = Gtk.Label(label=server_label, xalign=0.5)
            server.add_css_class("dim-label")
            server.set_halign(Gtk.Align.CENTER)
            self.append(server)

        # --- big code -------------------------------------------------
        self._code_label = Gtk.Label(label="——————")
        self._code_label.add_css_class("couch-quickconnect-code")
        self._code_label.set_halign(Gtk.Align.CENTER)
        self._code_label.set_selectable(False)
        self.append(self._code_label)

        # --- instructions --------------------------------------------
        self._instructions = Gtk.Label(
            label=(
                "On any phone or computer signed in to this Jellyfin "
                "server, open the user menu and choose Quick Connect, "
                "then enter the code above."
            ),
            xalign=0.5,
        )
        self._instructions.set_wrap(True)
        self._instructions.set_max_width_chars(46)
        self._instructions.set_halign(Gtk.Align.CENTER)
        self.append(self._instructions)

        # --- status line + spinner -----------------------------------
        status_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL,
                             spacing=8)
        status_box.set_halign(Gtk.Align.CENTER)
        self.append(status_box)

        self._spinner = Adw.Spinner()
        self._spinner.set_size_request(20, 20)
        status_box.append(self._spinner)

        self._status = Gtk.Label(label="Requesting a code…")
        self._status.add_css_class("dim-label")
        status_box.append(self._status)

        # --- action buttons ------------------------------------------
        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL,
                          spacing=12)
        actions.set_halign(Gtk.Align.CENTER)
        actions.set_margin_top(12)
        self.append(actions)

        if allow_password_fallback:
            self._password_btn = Gtk.Button(label="Use password instead")
            self._password_btn.add_css_class("pill")
            self._password_btn.connect(
                "clicked", lambda *_: self._on_password())
            actions.append(self._password_btn)

        self._retry_btn = Gtk.Button(label="Get a new code")
        self._retry_btn.add_css_class("pill")
        self._retry_btn.set_visible(False)
        self._retry_btn.connect("clicked", lambda *_: self._restart())
        actions.append(self._retry_btn)

        self._cancel_btn = Gtk.Button(label="Cancel")
        self._cancel_btn.add_css_class("pill")
        self._cancel_btn.connect("clicked", lambda *_: self._on_cancel())
        actions.append(self._cancel_btn)

        # Kick off when the widget actually appears on screen so we
        # don't initiate before the dialog is realized.
        self.connect("map", lambda *_: self._start())
        self.connect("unmap", lambda *_: self._stop())

    # ------------------------------------------------------------------
    # lifecycle
    # ------------------------------------------------------------------

    def _start(self) -> None:
        self._stopped = False
        self._initiate()

    def _stop(self) -> None:
        self._stopped = True
        if self._poll_source:
            GLib.source_remove(self._poll_source)
            self._poll_source = 0

    def _restart(self) -> None:
        self._secret = None
        self._retry_btn.set_visible(False)
        self._spinner.set_visible(True)
        self._status.set_text("Requesting a new code…")
        self._initiate()

    def _on_password(self) -> None:
        self._stop()
        self.emit("use-password")

    def _on_cancel(self) -> None:
        self._stop()
        self.emit("cancelled")

    # ------------------------------------------------------------------
    # network
    # ------------------------------------------------------------------

    def _initiate(self) -> None:
        async def _go():
            return await self._provider.quick_connect_initiate()

        async_loop.run_async(
            _go(),
            on_result=self._on_initiated,
            on_error=lambda exc: self._on_initiate_failed(exc),
        )

    def _on_initiated(self, result: dict[str, str] | None) -> None:
        if self._stopped:
            return
        if not result:
            self._show_error(
                "Quick Connect isn't available on this server.\n"
                "Use a password to sign in.",
                show_retry=False, show_password=True,
            )
            return
        self._secret = result["secret"]
        self._render_code(result["code"])
        self._status.set_text("Waiting for confirmation…")
        self._spinner.set_visible(True)
        self._schedule_poll()

    def _on_initiate_failed(self, exc: BaseException) -> None:
        if self._stopped:
            return
        log.exception("quick connect initiate threw")
        self._show_error(
            f"Couldn't reach the server: {exc}",
            show_retry=True, show_password=True,
        )

    def _render_code(self, code: str) -> None:
        # Space the characters out so they read clearly across the room.
        self._code_label.set_text(" ".join(code))

    def _schedule_poll(self) -> None:
        if self._poll_source:
            GLib.source_remove(self._poll_source)
        self._poll_source = GLib.timeout_add_seconds(
            _POLL_SECONDS, self._poll_tick,
        )

    def _poll_tick(self) -> bool:
        self._poll_source = 0
        if self._stopped or not self._secret:
            return False

        secret = self._secret

        async def _go():
            confirmed = await self._provider.quick_connect_poll(secret)
            if not confirmed:
                return None
            return await self._provider.quick_connect_complete(secret)

        async_loop.run_async(
            _go(),
            on_result=self._on_poll_result,
            on_error=lambda exc: self._on_poll_error(exc),
        )
        return False  # we'll re-arm from the result handler

    def _on_poll_result(self, result) -> None:
        if self._stopped:
            return
        if result is None:
            # Not yet confirmed — keep polling.
            self._schedule_poll()
            return
        # Authenticated (or hard failure).
        if not isinstance(result, AuthStatus):
            self._schedule_poll()
            return
        if result.ok:
            self._spinner.set_visible(False)
            self._status.set_text("Signed in.")
            self.emit("authenticated", result)
        else:
            self._show_error(
                result.message or "Quick Connect failed.",
                show_retry=True, show_password=True,
            )

    def _on_poll_error(self, exc: BaseException) -> None:
        if self._stopped:
            return
        log.exception("quick connect poll error")
        # Transient errors: just keep polling. The user can cancel any
        # time. Multiple failures in a row would be worth surfacing,
        # but for now silence is right.
        self._schedule_poll()

    def _show_error(self, message: str, *,
                    show_retry: bool, show_password: bool) -> None:
        self._spinner.set_visible(False)
        self._status.set_text(message)
        self._code_label.set_text("——————")
        self._retry_btn.set_visible(show_retry)
        if hasattr(self, "_password_btn"):
            self._password_btn.set_visible(show_password)
