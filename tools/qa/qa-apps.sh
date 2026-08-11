#!/bin/bash
set -u
QA="$(cd "$(dirname "$0")" && pwd)"
export WAYLAND_DISPLAY=$(cat "$QA/nest2" 2>/dev/null || echo wayland-1)
rm -f "$QA/small/apps-"*.png
key() { wtype -k "$1"; sleep "${2:-0.9}"; }
for i in 1 2 3 4 5 6 7; do key Down; done
grim -o HEADLESS-1 "$QA/small/apps-1-down.png"
key Right; grim -o HEADLESS-1 "$QA/small/apps-2-right.png"
key Up;    grim -o HEADLESS-1 "$QA/small/apps-3-up.png"
