# Couch

Open source 10-foot TV streaming shell — a privacy-respecting,
self-hosted alternative to Apple TV, Roku, and Google TV for
households that already run their own media stack
(Jellyfin / Plex / *Arr / Subsonic / IPTV).

Current focus is the walking skeleton: Jellyfin source, profile
system with kid-mode, libmpv playback. See [`CLAUDE.md`](CLAUDE.md)
for the design rationale and architectural decisions.

## Tech stack

- Python 3.11+ + PyGObject
- GTK 4 + libadwaita (latest stable)
- Blueprint (`.blp`) UI templates compiled to `.ui` and bundled via
  GResource
- mpv via `python-mpv` for playback
- SQLite for local profile / source / watch state
- httpx for async HTTP
- Meson + Ninja, packaged as a Flatpak on the GNOME 50 SDK

## Architecture (one-line tour)

```
Shell  →  ContentAggregator  →  SourceManager  →  MediaProvider(s)
  ↓                                                       ↓
ProfileManager  ←—————— per-(profile, source) credentials  ┘
  ↓
SQLite
```

Read [`CLAUDE.md`](CLAUDE.md) for details.

## Running locally (host install)

```sh
meson setup _build --prefix="$PWD/_install"
meson install -C _build

PYVER=$(python3 -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')")
PYTHONPATH="$PWD/_install/lib/python$PYVER/site-packages" \
GSETTINGS_SCHEMA_DIR="$PWD/_install/share/glib-2.0/schemas" \
XDG_DATA_DIRS="$PWD/_install/share:${XDG_DATA_DIRS:-/usr/share}" \
"$PWD/_install/bin/couch" --debug
```

Pip-install `httpx`, `python-mpv`, and `argon2-cffi` if they aren't
already on the host (or in your toolbox / Flatpak runtime), plus the
shared suite package:

```sh
pip install "suite-providers @ git+https://github.com/rob-land/suite.git#subdirectory=providers"
# or, with a local checkout:  pip install -e ~/projects/suite/providers
```

## Running as a Flatpak

```sh
flatpak install --user flathub org.gnome.Platform//50 org.gnome.Sdk//50

./build-all.sh                  # both arches
./build-all.sh --arch x86_64    # single arch
./build-all.sh --regen-deps     # regenerate python3-deps.json from requirements.txt
./build-all.sh --install        # also installs the host-arch bundle (--user)
```

The first invocation auto-regenerates `build-aux/flatpak/python3-deps.json`
from `requirements.txt` if the file is missing.

## Booting straight into Couch

After installing, run:

```sh
sudo ./scripts/install-kiosk-session.sh [username]
```

That script:

- layers `cage` (Wayland kiosk compositor) via rpm-ostree on
  Silverblue, or `dnf install`s it on regular Fedora;
- ensures the `couch-session.desktop` Wayland session entry is in
  the system search path;
- configures GDM auto-login for the chosen user into the Couch
  session.

Reboot and the box lands directly on the profile picker.

For headless setups without GDM, a `couch-kiosk@.service` systemd
template ships under `share/couch/systemd/`; copy it into
`/etc/systemd/system/` and enable per-user.

## Project layout

```
src/couch/
  main.py, window.py            entry + nav controller
  async_loop.py, db.py, paths.py  infrastructure
  models.py                     value types
  profile.py, source_manager.py
  aggregator.py
  providers/
    base.py, jellyfin.py        + REGISTRY in __init__.py
  widgets/
    tile.py, rail.py, image_loader.py, profile_avatar.py
  pages/
    home.py, library.py, search.py, detail.py, playback.py,
    profile_picker.py, settings.py, setup.py
  dialogs/
    pin_entry.py, add_source.py, edit_profile.py
data/
  ui/      *.blp + style.css + gresource manifest
  session/ wayland-session entry + launcher
  systemd/ kiosk service template
scripts/install-kiosk-session.sh
```

## License

GPL-3.0-or-later. See `COPYING`.
