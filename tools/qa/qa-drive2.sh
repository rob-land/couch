#!/bin/bash
# Round 2: persistent virtual keyboard held open BEFORE couch maps, so
# the seat advertises keyboard capability; then the full drive.
set -u
QA="$(cd "$(dirname "$0")" && pwd)"
C="$(cd "$(dirname "$0")/../.." && pwd)"
PYVER=$(python3 -c "import sys;print(f'{sys.version_info.major}.{sys.version_info.minor}')")
export XDG_DATA_HOME="$QA/xdg/data" XDG_CACHE_HOME="$QA/xdg/cache" XDG_CONFIG_HOME="$QA/xdg/config"
export WAYLAND_DISPLAY=$(cat "$QA/nest" 2>/dev/null || echo wayland-1)
rm -rf "$QA/frames"; mkdir -p "$QA/frames"

pkill -f '[_]install/bin/couch'; sleep 1
pkill -f 'wtype -s'; sleep 0.3
wtype -s 600000 >/dev/null 2>&1 &
sleep 1

env GDK_BACKEND=wayland GTK_IM_MODULE=simple \
    PYTHONPATH="$C/_install/lib/python$PYVER/site-packages" \
    GSETTINGS_SCHEMA_DIR="$C/_install/share/glib-2.0/schemas" \
    XDG_DATA_DIRS="$C/_install/share:/usr/share" \
    "$C/_install/bin/couch" --debug > "$QA/couch.log" 2>&1 &
COUCH=$!
sleep 12

shot() { grim -o HEADLESS-1 "$QA/frames/$1.png"; }
key() { wtype -k "$1"; sleep 0.8; }

shot 00-start
key Down; shot 01-probe
python3 - <<EOF
from PIL import Image, ImageChops
a = Image.open("$QA/frames/00-start.png"); b = Image.open("$QA/frames/01-probe.png")
box = ImageChops.difference(a.convert("RGB"), b.convert("RGB")).getbbox()
print("PROBE diff bbox:", box)
EOF

n=2
walk() {
    local k=$1 cnt=$2 lbl=$3
    for i in $(seq 1 "$cnt"); do
        key "$k"
        shot "$(printf '%02d' $n)-$lbl$i"
        n=$((n+1))
    done
}
walk Down  2 D      # into the rails / down
walk Right 8 R      # along a rail, force horizontal scroll
walk Down  2 d      # lower rails
walk Right 6 r
walk Down  2 e      # bottom-most rail
walk Up    5 U      # back up through rails
walk Left  9 L      # walk left
shot 99-end
echo "frames: $(ls "$QA/frames" | wc -l)"
grep -ciE 'warning|error' "$QA/couch.log" | sed 's/^/log warns: /'
