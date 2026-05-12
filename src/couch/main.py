"""Application entry point.

Builds the GTK Application, loads the global stylesheet, opens the
main window. Run with ``--debug`` to enable verbose logging.
"""

from __future__ import annotations

import os
import sys

from gi.repository import Adw, Gdk, Gio, Gtk

from . import APP_ID, APP_NAME, VERSION, paths
from .async_loop import start as start_async_loop, stop as stop_async_loop
from .logging_setup import configure_logging
from .window import CouchWindow

import logging

log = logging.getLogger(__name__)


_CSS_RESOURCE = "/land/rob/couch/css/style.css"


class CouchApplication(Adw.Application):
    def __init__(self):
        super().__init__(
            application_id=APP_ID,
            flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE,
        )
        self.add_main_option(
            "debug", b"d", 0, 0,
            "Enable verbose logging on stderr", None,
        )
        self.add_main_option(
            "kiosk", b"k", 0, 0,
            "Run fullscreen with no window controls (TV mode)", None,
        )

        about_action = Gio.SimpleAction.new("about", None)
        about_action.connect("activate", self._show_about)
        self.add_action(about_action)

        quit_action = Gio.SimpleAction.new("quit", None)
        quit_action.connect("activate", lambda *_: self._confirm_quit())
        self.add_action(quit_action)
        self.set_accels_for_action("app.quit", ["<Control>q"])
        self.set_accels_for_action("win.show-help-overlay",
                                   ["<Control>question", "F1", "question"])
        # Ctrl+, opens Settings (matches macOS preferences convention).
        # The action is wired on the window via Gio.SimpleAction.
        self.set_accels_for_action("win.open-settings",
                                   ["<Control>comma"])

        self._kiosk = False

    # ------------------------------------------------------------------
    # lifecycle
    # ------------------------------------------------------------------

    def do_command_line(self, command_line):
        opts = command_line.get_options_dict().end().unpack()
        configure_logging()
        if opts.get("kiosk") or os.environ.get("COUCH_KIOSK"):
            self._kiosk = True
        log.debug("data dir: %s", paths.data_dir())
        log.debug("cache dir: %s", paths.cache_dir())
        self.activate()
        return 0

    def do_activate(self):
        self._load_css()
        self._apply_color_scheme()
        start_async_loop()
        win = self.props.active_window
        if win is None:
            win = CouchWindow(application=self)
        if self._kiosk:
            win.fullscreen()
        win.present()

    def _apply_color_scheme(self) -> None:
        # Default to dark on TV; persisted setting can override to
        # light or follow-system.
        from . import db
        db.init()
        scheme = db.get_setting("appearance.color_scheme") or "dark"
        sm = Adw.StyleManager.get_default()
        if scheme == "dark":
            sm.set_color_scheme(Adw.ColorScheme.FORCE_DARK)
        elif scheme == "light":
            sm.set_color_scheme(Adw.ColorScheme.FORCE_LIGHT)
        else:
            sm.set_color_scheme(Adw.ColorScheme.PREFER_DARK)

    def do_shutdown(self):
        stop_async_loop()
        Adw.Application.do_shutdown(self)

    # ------------------------------------------------------------------
    # styling
    # ------------------------------------------------------------------

    def _load_css(self) -> None:
        provider = Gtk.CssProvider()
        try:
            provider.load_from_resource(_CSS_RESOURCE)
        except Exception as exc:
            log.exception("css load failed")
            return
        display = Gdk.Display.get_default()
        if display is not None:
            Gtk.StyleContext.add_provider_for_display(
                display, provider,
                Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
            )

    # ------------------------------------------------------------------
    # about
    # ------------------------------------------------------------------

    def _confirm_quit(self) -> None:
        win = self.props.active_window
        if win is None:
            self.quit()
            return
        dlg = Adw.AlertDialog(
            heading="Quit Couch?",
            body="Playback will stop.",
        )
        dlg.add_response("cancel", "Cancel")
        dlg.add_response("quit", "Quit")
        dlg.set_response_appearance(
            "quit", Adw.ResponseAppearance.DESTRUCTIVE,
        )
        dlg.set_default_response("cancel")
        dlg.set_close_response("cancel")
        dlg.connect(
            "response",
            lambda _d, r: self.quit() if r == "quit" else None,
        )
        dlg.present(win)

    def _show_about(self, *_):
        about = Adw.AboutDialog(
            application_name=APP_NAME,
            application_icon=APP_ID,
            version=VERSION,
            developer_name="Couch contributors",
            license_type=Gtk.License.GPL_3_0,
            issue_url="https://codeberg.org/robland/couch/issues",
            website="https://codeberg.org/robland/couch",
            comments=(
                "Open source 10-foot TV streaming shell.\n"
                "Privacy-respecting, locally-controlled."
            ),
        )
        about.present(self.props.active_window)


def main(argv=None):
    return CouchApplication().run(argv if argv is not None else sys.argv)


if __name__ == "__main__":
    sys.exit(main())
