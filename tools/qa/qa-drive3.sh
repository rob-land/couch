#!/bin/bash
# Page tour v2: detail, search, library, settings, profile picker.
# Deterministic: pin focus to known positions before acting.
set -u
QA="$(cd "$(dirname "$0")" && pwd)"
C="$(cd "$(dirname "$0")/../.." && pwd)"
PYVER=$(python3 -c "import sys;print(f'{sys.version_info.major}.{sys.version_info.minor}')")
export XDG_DATA_HOME="$QA/xdg/data" XDG_CACHE_HOME="$QA/xdg/cache" XDG_CONFIG_HOME="$QA/xdg/config"
export WAYLAND_DISPLAY=$(cat "$QA/nest" 2>/dev/null || echo wayland-1)
rm -rf "$QA/frames3"; mkdir -p "$QA/frames3"

pkill -f '[_]install/bin/couch'; sleep 1
pkill -f 'wtype -s'; sleep 0.3
wtype -s 600000 >/dev/null 2>&1 &
sleep 1
env GDK_BACKEND=wayland GTK_IM_MODULE=simple \
    PYTHONPATH="$C/_install/lib/python$PYVER/site-packages" \
    GSETTINGS_SCHEMA_DIR="$C/_install/share/glib-2.0/schemas" \
    XDG_DATA_DIRS="$C/_install/share:/usr/share" \
    "$C/_install/bin/couch" --debug > "$QA/couch.log" 2>&1 &
sleep 12

n=0
shot() { n=$((n+1)); grim -o HEADLESS-1 "$QA/frames3/$(printf '%03d' $n)-$1.png"; }
key() { wtype -k "$1"; sleep "${2:-0.8}"; }
txt() { wtype "$1"; sleep 0.8; }
# Pin helpers: no screenshots, just move focus to a known spot.
to_first_rail() { key Down 0.5; key Down 0.5; }              # header -> CW tile 1
# Unwind to Home so a section that drifts can't poison the next one.
to_home() { for i in 1 2 3; do key Escape 0.6; done; }
# Up steps one rail at a time, so climb until the top bar, then walk
# left to the search button (Left saturates at the first one).
to_header_left() { for i in $(seq 1 8); do key Up 0.4; done
                   for i in $(seq 1 6); do key Left 0.4; done; }

shot home-start
# ---- detail page
to_first_rail; shot home-cw-focused
# OK on Continue Watching resumes straight into playback; Info is the
# way to the detail page (couch 2026-08-08).
key Return 3.0; shot cw-resumes-to-playback
key Escape 2.0; shot back-home
to_first_rail
key i 3.0; shot detail-open
key Down;  shot detail-d1
key Down;  shot detail-d2
key Down;  shot detail-d3
key Right; shot detail-r1
key Right; shot detail-r2
key Down;  shot detail-d4
key Escape 1.5; shot detail-back-home

to_home
# ---- search page (leftmost header button)
to_header_left; shot header-search-focused
key Return 1.5; shot search-open
txt "the"; shot search-typed
key Return 2.5; shot search-results
key Down;  shot search-d1
key Right; shot search-r1
key Right; shot search-r2
key Down;  shot search-d2
key Up;    shot search-u1
key Escape 1.5; shot search-back

to_home
# ---- library page (search + 1 right = Library pill)
to_header_left; key Right 0.5; shot header-library-focused
key Return 3.0; shot library-open
key Down;  shot library-d1
key Right; shot library-r1
key Right; shot library-r2
key Right; shot library-r3
key Right; shot library-r4
key Right; shot library-r5
key Right; shot library-r6
key Down;  shot library-d2
key Down;  shot library-d3
key Down;  shot library-d4
key Up;    shot library-u1
key Escape 1.5; shot library-back

to_home
# ---- settings (search + 4 rights: pill, refresh, profile, settings)
to_header_left; key Right 0.5; key Right 0.5; key Right 0.5; key Right 0.5
shot header-settings-focused
key Return 2.0; shot settings-open
key Down;  shot settings-d1
key Down;  shot settings-d2
key Down;  shot settings-d3
key Down;  shot settings-d4
key Escape 1.5; shot settings-back

to_home
# ---- profile picker (search + 3 rights)
to_header_left; key Right 0.5; key Right 0.5; key Right 0.5
shot header-profile-focused
key Return 2.0; shot picker-open
key Right; shot picker-r1
key Escape 1.5; shot picker-back

echo "frames: $(ls "$QA/frames3" | wc -l)"
grep -icE 'traceback' "$QA/couch.log" | sed 's/^/tracebacks: /'
