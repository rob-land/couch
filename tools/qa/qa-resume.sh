#!/bin/bash
set -u
QA="$(cd "$(dirname "$0")" && pwd)"
C="$(cd "$(dirname "$0")/../.." && pwd)"
PYVER=$(python3 -c "import sys;print(f'{sys.version_info.major}.{sys.version_info.minor}')")
export XDG_DATA_HOME="$QA/xdg/data" XDG_CACHE_HOME="$QA/xdg/cache" XDG_CONFIG_HOME="$QA/xdg/config"
export WAYLAND_DISPLAY=$(cat "$QA/nest")
rm -rf "$QA/resume"; mkdir -p "$QA/resume"
pkill -f '[_]install/bin/couch'; sleep 1
pkill -f 'wtype -s'; sleep 0.3
wtype -s 600000 >/dev/null 2>&1 &
sleep 1
env GDK_BACKEND=wayland GTK_IM_MODULE=simple PYTHONPATH="$C/_install/lib/python$PYVER/site-packages" \
    GSETTINGS_SCHEMA_DIR="$C/_install/share/glib-2.0/schemas" \
    XDG_DATA_DIRS="$C/_install/share:/usr/share" \
    "$C/_install/bin/couch" --debug > "$QA/couch.log" 2>&1 &
sleep 20
n=0
shot() { n=$((n+1)); grim -o HEADLESS-1 "$QA/resume/$(printf '%02d' $n)-$1.png"; }
key() { wtype -k "$1"; sleep "${2:-0.9}"; }
key Down 1.5; key Up 1.0; key Down 1.5   # settle onto the first CW tile
shot cw-focused
key Return 3                 # should go straight to playback
shot after-ok
key Escape 2
shot back
key Down 1.2                 # back onto a CW tile
key i 2.5                    # Info -> detail page
shot after-info
