#!/bin/bash
set -u
QA="$(cd "$(dirname "$0")" && pwd)"
C="$(cd "$(dirname "$0")/../.." && pwd)"
PYVER=$(python3 -c "import sys;print(f'{sys.version_info.major}.{sys.version_info.minor}')")
export XDG_DATA_HOME="$QA/xdg/data" XDG_CACHE_HOME="$QA/xdg/cache" XDG_CONFIG_HOME="$QA/xdg/config"
rm -rf "$QA/small"; mkdir -p "$QA/small"
pkill -f '[_]install/bin/couch'; pkill -f '[f]ake_jellyfin'; pkill -f 'sway -c'; sleep 1
python3 "$QA/fake_jellyfin.py" > "$QA/fakejf.log" 2>&1 &
python3 "$QA/seed_couch.py" >/dev/null
before=$(ls "$XDG_RUNTIME_DIR" | grep -E '^wayland-[0-9]+$' | sort)
WLR_BACKENDS=headless WLR_LIBINPUT_NO_DEVICES=1 WLR_RENDERER=pixman \
  WAYLAND_DISPLAY="" sway -c "$QA/qa-sway-small.conf" > "$QA/sway.log" 2>&1 &
NEST=""
for _ in $(seq 1 50); do
    after=$(ls "$XDG_RUNTIME_DIR" | grep -E '^wayland-[0-9]+$' | sort)
    NEST=$(comm -13 <(echo "$before") <(echo "$after") | head -1)
    [ -n "$NEST" ] && break; sleep 0.2
done
export WAYLAND_DISPLAY="$NEST"
echo "display $NEST"
wtype -s 600000 >/dev/null 2>&1 &
sleep 1
env GDK_BACKEND=wayland GTK_IM_MODULE=simple PYTHONPATH="$C/_install/lib/python$PYVER/site-packages" \
    GSETTINGS_SCHEMA_DIR="$C/_install/share/glib-2.0/schemas" \
    XDG_DATA_DIRS="$C/_install/share:/usr/share" \
    "$C/_install/bin/couch" --debug > "$QA/couch.log" 2>&1 &
sleep 13
key() { wtype -k "$1"; sleep "${2:-0.9}"; }
key Down                        # into first rail (focused tile)
grim -o HEADLESS-1 "$QA/small/00-cw-focused.png"
key Down; grim -o HEADLESS-1 "$QA/small/01-rail2.png"
key Down; grim -o HEADLESS-1 "$QA/small/01b-rail3.png"; key Down; grim -o HEADLESS-1 "$QA/small/01c-rail4.png"
grim -o HEADLESS-1 "$QA/small/02-bottom.png"
key Down; grim -o HEADLESS-1 "$QA/small/03-apps-try.png"
