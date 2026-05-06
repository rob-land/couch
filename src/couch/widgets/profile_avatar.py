"""Round avatar with initials fallback for profiles."""

from __future__ import annotations

from gi.repository import Gtk

from . import image_loader


_ACCENT_CLASSES = [f"couch-accent-{i}" for i in range(8)]


def _initials(name: str) -> str:
    parts = [p for p in name.strip().split() if p]
    if not parts:
        return "?"
    if len(parts) == 1:
        return parts[0][:1].upper()
    return (parts[0][:1] + parts[-1][:1]).upper()


def _accent_class_for(name: str) -> str:
    h = sum(ord(c) for c in name) if name else 0
    return _ACCENT_CLASSES[h % len(_ACCENT_CLASSES)]


class CouchProfileAvatar(Gtk.Box):
    """Square box that renders an avatar image or initials."""

    __gtype_name__ = "CouchProfileAvatar"

    def __init__(self, name: str, *, avatar: str | None = None,
                 size: int = 160) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.set_size_request(size, size)
        self.set_halign(Gtk.Align.CENTER)
        self.set_valign(Gtk.Align.CENTER)
        self.set_hexpand(False)
        self.set_vexpand(False)
        self.add_css_class("couch-profile-avatar")
        self.add_css_class(_accent_class_for(name))

        self._stack = Gtk.Stack()
        self._stack.set_hexpand(True)
        self._stack.set_vexpand(True)
        self.append(self._stack)

        self._initials = Gtk.Label(label=_initials(name))
        self._initials.set_halign(Gtk.Align.CENTER)
        self._initials.set_valign(Gtk.Align.CENTER)
        self._stack.add_named(self._initials, "initials")

        self._image = Gtk.Picture()
        self._image.set_can_shrink(True)
        self._image.set_content_fit(Gtk.ContentFit.COVER)
        self._stack.add_named(self._image, "image")

        if avatar:
            image_loader.fetch(avatar, self._on_image)

    def _on_image(self, pixbuf) -> None:
        if pixbuf is None:
            return
        try:
            from gi.repository import Gdk
            tex = Gdk.Texture.new_for_pixbuf(pixbuf)
            self._image.set_paintable(tex)
        except Exception:
            self._image.set_pixbuf(pixbuf)
        self._stack.set_visible_child_name("image")
