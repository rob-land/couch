#!/bin/bash
set -u
QA="$(cd "$(dirname "$0")" && pwd)"
C="$(cd "$(dirname "$0")/../.." && pwd)"
PYVER=$(python3 -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')")
export XDG_DATA_HOME="$QA/xdg/data" XDG_CACHE_HOME="$QA/xdg/cache" XDG_CONFIG_HOME="$QA/xdg/config"
mkdir -p "$QA/xdg" "$QA/frames"
pkill -f fake_jellyfin.py 2>/dev/null
python3 "$QA/fake_jellyfin.py" > "$QA/fakejf.log" 2>&1 &
echo $! > "$QA/jf.pid"
python3 "$QA/seed_couch.py" >/dev/null
before=$(ls "$XDG_RUNTIME_DIR" | grep -E '^wayland-[0-9]+$' | sort)
WLR_BACKENDS=headless WLR_LIBINPUT_NO_DEVICES=1 WLR_RENDERER=pixman \
  WAYLAND_DISPLAY="" sway -c "$QA/qa-sway.conf" > "$QA/sway.log" 2>&1 &
echo $! > "$QA/sway.pid"
NEST=""
for _ in $(seq 1 50); do
    after=$(ls "$XDG_RUNTIME_DIR" | grep -E '^wayland-[0-9]+$' | sort)
    NEST=$(comm -13 <(echo "$before") <(echo "$after") | head -1)
    [ -n "$NEST" ] && break; sleep 0.2
done
echo "$NEST" > "$QA/nest"
env WAYLAND_DISPLAY="$NEST" GDK_BACKEND=wayland \
    PYTHONPATH="$C/_install/lib/python$PYVER/site-packages" \
    GSETTINGS_SCHEMA_DIR="$C/_install/share/glib-2.0/schemas" \
    XDG_DATA_DIRS="$C/_install/share:/usr/share" \
    "$C/_install/bin/couch" --debug > "$QA/couch.log" 2>&1 &
echo $! > "$QA/couch.pid"
echo "up on $NEST"
