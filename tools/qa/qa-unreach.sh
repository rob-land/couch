#!/bin/bash
# Server genuinely down: the banner must still say "Couldn't reach".
set -u
QA="$(cd "$(dirname "$0")" && pwd)"
C="$(cd "$(dirname "$0")/../.." && pwd)"
PYVER=$(python3 -c "import sys;print(f'{sys.version_info.major}.{sys.version_info.minor}')")
export XDG_DATA_HOME="$QA/xdg/data" XDG_CACHE_HOME="$QA/xdg/cache" XDG_CONFIG_HOME="$QA/xdg/config"
export WAYLAND_DISPLAY=$(cat "$QA/nest")
pkill -f '[_]install/bin/couch'; pkill -f '[f]ake_jellyfin'; sleep 2
pkill -f 'wtype -s'; sleep 0.3
wtype -s 600000 >/dev/null 2>&1 &
sleep 1
env GDK_BACKEND=wayland GTK_IM_MODULE=simple \
    PYTHONPATH="$C/_install/lib/python$PYVER/site-packages" \
    GSETTINGS_SCHEMA_DIR="$C/_install/share/glib-2.0/schemas" \
    XDG_DATA_DIRS="$C/_install/share:/usr/share" \
    "$C/_install/bin/couch" --debug > "$QA/couch.log" 2>&1 &
sleep 18
grim -o HEADLESS-1 "$QA/auth/01-unreachable.png"
