from gi.repository import Adw, Gio, Gtk


@Gtk.Template(resource_path="/land/rob/Couch/ui/window.ui")
class CouchWindow(Adw.ApplicationWindow):
    __gtype_name__ = "CouchWindow"

    window_title: Adw.WindowTitle = Gtk.Template.Child()

    def __init__(self, **kwargs):
        super().__init__(**kwargs)

        action = Gio.SimpleAction.new("show-help-overlay", None)
        action.connect("activate", self._show_help_overlay)
        self.add_action(action)

    def _show_help_overlay(self, *_):
        builder = Gtk.Builder.new_from_resource(
            "/land/rob/Couch/ui/help-overlay.ui")
        overlay = builder.get_object("help_overlay")
        overlay.set_transient_for(self)
        overlay.present()
