#!/bin/bash
set -u
QA="$(cd "$(dirname "$0")" && pwd)"
C="$(cd "$(dirname "$0")/../.." && pwd)"
PYVER=$(python3 -c "import sys;print(f'{sys.version_info.major}.{sys.version_info.minor}')")
export XDG_DATA_HOME="$QA/xdg/data" XDG_CACHE_HOME="$QA/xdg/cache" XDG_CONFIG_HOME="$QA/xdg/config"
export WAYLAND_DISPLAY=wayland-1
pkill -f '[_]install/bin/couch'; sleep 1
pgrep -f 'wtype -s' >/dev/null || { wtype -s 600000 >/dev/null 2>&1 & }
sleep 1
env GDK_BACKEND=wayland GTK_IM_MODULE=simple PYTHONPATH="$C/_install/lib/python$PYVER/site-packages" \
    GSETTINGS_SCHEMA_DIR="$C/_install/share/glib-2.0/schemas" \
    XDG_DATA_DIRS="$C/_install/share:/usr/share" \
    "$C/_install/bin/couch" --debug > "$QA/couch.log" 2>&1 &
sleep 12
key() { wtype -k "$1"; sleep 0.7; }
key Down; key Down                       # into rails
key Up; key Left; key Left; key Left; key Left; key Left  # search btn
key Right                                # Library pill
key Return; sleep 3
grim -o HEADLESS-1 "$QA/frames3/lib-open.png"
key Down; grim -o HEADLESS-1 "$QA/frames3/lib-d1.png"
key Right; grim -o HEADLESS-1 "$QA/frames3/lib-r1.png"
