#!/bin/bash
set -u
QA="$(cd "$(dirname "$0")" && pwd)"
export WAYLAND_DISPLAY=$(cat "$QA/nest")
out="$QA/$1"
rm -rf "$out"; mkdir -p "$out"
pkill -f 'wtype -s'; sleep 0.3
wtype -s 600000 >/dev/null 2>&1 &
sleep 1
n=0
shot() { n=$((n+1)); grim -o HEADLESS-1 "$out/$(printf '%02d' $n)-$1.png"; }
key() { wtype -k "$1"; sleep "${2:-0.9}"; }
# Unwind whatever page a previous run left open.
for i in 1 2 3; do key Escape 0.7; done
shot home
key Up                        # into the action row
# Right saturates on the last header button (settings gear) — no wrap.
for i in $(seq 1 8); do key Right 0.5; done
shot header-settings
key Return 3
shot settings
key Down; shot d1
key Down; shot d2
key Down; shot d3
