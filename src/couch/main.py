import sys

from gi.repository import Adw, Gio

from couch import APP_ID
from couch.window import CouchWindow


class CouchApplication(Adw.Application):
    def __init__(self):
        super().__init__(
            application_id=APP_ID,
            flags=Gio.ApplicationFlags.DEFAULT_FLAGS,
        )
        about_action = Gio.SimpleAction.new("about", None)
        about_action.connect("activate", self._show_about)
        self.add_action(about_action)

        quit_action = Gio.SimpleAction.new("quit", None)
        quit_action.connect("activate", lambda *_: self.quit())
        self.add_action(quit_action)
        self.set_accels_for_action("app.quit", ["<Control>q"])
        self.set_accels_for_action("win.show-help-overlay", ["<Control>question"])

    def do_activate(self):
        win = self.props.active_window
        if win is None:
            win = CouchWindow(application=self)
        win.present()

    def _show_about(self, *_):
        from couch import APP_NAME, VERSION
        about = Adw.AboutDialog(
            application_name=APP_NAME,
            application_icon=APP_ID,
            version=VERSION,
            license_type=__import__("gi").repository.Gtk.License.GPL_3_0,
        )
        about.present(self.props.active_window)


def main(argv=None):
    return CouchApplication().run(argv if argv is not None else sys.argv)


if __name__ == "__main__":
    sys.exit(main())
