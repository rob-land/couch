"""Embedded mpv video output: libmpv's render API into a Gtk.GLArea.

Without this, mpv opens its own toplevel window. That window is a
separate surface the compositor stacks independently, so it sits over or
under couch's window unpredictably, and it takes keyboard focus away
from the shell — which is why controls only respond while couch itself
is focused.

Rendering into a `Gtk.GLArea` puts the video inside couch's own window:
one surface, one focus target, controls overlaid on top.

The bridge is small: mpv runs with ``vo=libmpv``, we hand it a
``get_proc_address`` so it can resolve GL entry points from whatever
context GTK created, and on each GLArea draw we ask mpv to render into
the framebuffer GTK is currently bound to.
"""

from __future__ import annotations

import ctypes
import logging

from gi.repository import GLib, Gtk

log = logging.getLogger(__name__)

#: glGetIntegerv(GL_DRAW_FRAMEBUFFER_BINDING) — GTK renders GLArea
#: content into its own FBO, not the default one, so mpv must be told
#: which target to draw to on every frame.
_GL_DRAW_FRAMEBUFFER_BINDING = 0x8CA6


#: Tried in order when a symbol isn't visible in the process namespace.
#: GTK may load its GL stack with RTLD_LOCAL, in which case the symbols
#: exist but aren't globally resolvable, so name the libraries too.
_GL_LIBRARIES = ("libEGL.so.1", "libGLESv2.so.2", "libGL.so.1")


def _gl_symbol(name: bytes):
    """Resolve a GL/EGL entry point, however GTK happened to load it."""
    symbol = name.decode()
    try:
        return getattr(ctypes.CDLL(None), symbol)
    except (AttributeError, OSError):
        pass
    for lib in _GL_LIBRARIES:
        try:
            return getattr(ctypes.CDLL(lib), symbol)
        except (AttributeError, OSError):
            continue
    return None


class MpvGLRenderer:
    """Drives an mpv render context for one Gtk.GLArea."""

    def __init__(self, area: Gtk.GLArea):
        self.area = area
        self.ctx = None            # mpv.MpvRenderContext
        self._mpv = None
        self._proc_addr_cb = None  # keep the ctypes callback alive
        self._get_fbo = None
        area.connect("realize", self._on_realize)
        area.connect("unrealize", self._on_unrealize)
        area.connect("render", self._on_render)

    # -- lifecycle ---------------------------------------------------------

    def attach(self, mpv_instance) -> None:
        """Bind an MPV instance; the context is built once GL is ready."""
        self._mpv = mpv_instance
        if self.area.get_realized():
            self._build_context()

    def _on_realize(self, area: Gtk.GLArea) -> None:
        area.make_current()
        if area.get_error() is not None:
            log.warning("GLArea failed to realize: %s", area.get_error())
            return
        self._build_context()

    def _on_unrealize(self, _area: Gtk.GLArea) -> None:
        self.close()

    def _build_context(self) -> bool:
        if self.ctx is not None or self._mpv is None:
            return self.ctx is not None
        try:
            import mpv
        except (ImportError, OSError):
            return False

        # mpv resolves its GL entry points through this callback.
        # eglGetProcAddress covers Wayland and X11-EGL; glXGetProcAddress
        # covers legacy GLX.
        resolver = (_gl_symbol(b"eglGetProcAddress")
                    or _gl_symbol(b"glXGetProcAddressARB")
                    or _gl_symbol(b"glXGetProcAddress"))
        if resolver is None:
            log.warning("no GL proc-address resolver; falling back to a window")
            return False
        resolver.restype = ctypes.c_void_p
        resolver.argtypes = [ctypes.c_char_p]

        def _get_proc_address(_ctx, name):
            try:
                return resolver(name if isinstance(name, bytes)
                                else str(name).encode()) or 0
            except Exception:
                return 0

        try:
            self._proc_addr_cb = mpv.MpvGlGetProcAddressFn(_get_proc_address)
            self.ctx = mpv.MpvRenderContext(
                self._mpv, "opengl",
                opengl_init_params={"get_proc_address": self._proc_addr_cb},
            )
        except Exception:
            log.exception("mpv render context failed; falling back to a window")
            self.ctx = None
            return False

        # mpv asks for a redraw from its own thread; bounce onto the GTK
        # loop, which is the only thread allowed to touch the widget.
        self.ctx.update_cb = lambda: GLib.idle_add(
            self._queue_render, priority=GLib.PRIORITY_HIGH)

        glint = _gl_symbol(b"glGetIntegerv")
        if glint is not None:
            glint.argtypes = [ctypes.c_uint, ctypes.POINTER(ctypes.c_int)]
            self._get_fbo = glint
        log.debug("playback: mpv render context ready (embedded)")
        return True

    def close(self) -> None:
        ctx, self.ctx = self.ctx, None
        if ctx is not None:
            try:
                ctx.update_cb = None
                ctx.free()
            except Exception:
                log.exception("freeing mpv render context failed")
        self._proc_addr_cb = None

    # -- drawing -----------------------------------------------------------

    def _queue_render(self) -> bool:
        if self.ctx is not None and self.area.get_realized():
            self.area.queue_render()
        return False

    def _current_fbo(self) -> int:
        if self._get_fbo is None:
            return 0
        out = ctypes.c_int(0)
        try:
            self._get_fbo(_GL_DRAW_FRAMEBUFFER_BINDING, ctypes.byref(out))
        except Exception:
            return 0
        return int(out.value)

    def _on_render(self, area: Gtk.GLArea, _gl_ctx) -> bool:
        if self.ctx is None:
            return False
        scale = area.get_scale_factor()
        width = area.get_width() * scale
        height = area.get_height() * scale
        if width <= 0 or height <= 0:
            return True
        try:
            self.ctx.render(
                flip_y=True,       # GL is bottom-up; GTK draws top-down
                opengl_fbo={"w": width, "h": height, "fbo": self._current_fbo()},
            )
        except Exception:
            log.exception("mpv render failed")
            return False
        return True
