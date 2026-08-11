"""Introspect the Settings sources list: does each source row offer a
sign-in affordance, and does it match the provider's AuthKind?"""
import os
import sys

import glob as _glob
import os as _os

_ROOT = _os.path.abspath(_os.path.join(_os.path.dirname(__file__), "..", ".."))
sys.path[:0] = _glob.glob(
    _os.path.join(_ROOT, "_install/lib/python*/site-packages"))
sys.path.insert(0, _os.environ.get(
    "SUITE_PROVIDERS", "/home/rob/projects/suite/providers"))

import gi  # noqa: E402
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk  # noqa: E402


def walk(widget, out):
    child = widget.get_first_child()
    while child is not None:
        if isinstance(child, Gtk.Button):
            lbl = child.get_label()
            if lbl:
                out.append(lbl)
        walk(child, out)
        child = child.get_next_sibling()


def main():
    from couch import db, providers
    from couch.pages.settings import SettingsPage
    from couch.profile import ProfileManager
    from couch.source_manager import SourceManager

    db.init()
    profiles = ProfileManager()
    sources = SourceManager()
    active = profiles.get("p1")
    page = SettingsPage(sources, profiles, active)

    rows = []

    def find_rows(w):
        child = w.get_first_child()
        while child is not None:
            if isinstance(child, Adw.ActionRow):
                rows.append(child)
            find_rows(child)
            child = child.get_next_sibling()

    find_rows(page)
    print(f"{'source':22s} {'auth_kind':16s} {'subtitle':38s} buttons")
    ok = True
    for cfg in sources.configs():
        kind = providers.auth_kind(cfg.provider)
        row = next((r for r in rows
                    if r.get_title() == cfg.display_name), None)
        if row is None:
            print(f"{cfg.display_name:22s} (no row found)")
            ok = False
            continue
        btns: list[str] = []
        walk(row, btns)
        sign = [b for b in btns if b in ("Sign in", "Sign out")]
        sub = row.get_subtitle() or ""
        print(f"{cfg.display_name:22s} {kind.value:16s} {sub[:36]:38s} {sign}")
        if kind.value == "none":
            if sign:
                print("   FAIL: account-less source offers", sign)
                ok = False
            if "signed in" in sub.lower():
                print("   FAIL: account-less source reports sign-in state")
                ok = False
        else:
            if not sign:
                print("   FAIL: source with an account offers no sign-in")
                ok = False
    print("\nRESULT:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    Adw.init()
    sys.exit(main())
