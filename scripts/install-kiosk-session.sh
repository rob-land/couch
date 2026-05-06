#!/bin/bash
# install-kiosk-session.sh — set the host up to boot directly into Couch.
#
# Run this AFTER `meson install` (or after installing the Flatpak).
# It does three things:
#
#   1. Installs `cage` if it isn't already there (Wayland kiosk
#      compositor used by the session launcher).
#   2. Copies the wayland-sessions/.desktop file into the system
#      location if Couch was installed under a non-standard prefix.
#   3. Configures GDM to auto-login the chosen user into the Couch
#      session, so a fresh boot lands directly on the profile picker.
#
# Run with sudo. Pass the username that should auto-login as $1
# (defaults to the invoking user).

set -euo pipefail

USER_TO_LOGIN="${1:-${SUDO_USER:-${USER}}}"
PREFIX="${PREFIX:-/usr}"

if [[ "$EUID" -ne 0 ]]; then
    echo "Re-running with sudo for system changes…" >&2
    exec sudo "$0" "$@"
fi

echo "==> Couch kiosk install"
echo "    user           : $USER_TO_LOGIN"
echo "    install prefix : $PREFIX"

# 1. Make sure `cage` is available. On Silverblue, layer it via rpm-ostree.
if ! command -v cage >/dev/null 2>&1; then
    if command -v rpm-ostree >/dev/null 2>&1; then
        echo "==> Layering cage via rpm-ostree (reboot required after)…"
        rpm-ostree install cage
    elif command -v dnf >/dev/null 2>&1; then
        dnf install -y cage
    else
        echo "WARN: install 'cage' (Wayland kiosk compositor) manually." >&2
    fi
fi

# 2. Copy session entry into the system search path if it landed under
# a non-default prefix (e.g. ~/.local).
SESSION_FILE="$PREFIX/share/wayland-sessions/couch-session.desktop"
if [[ ! -f "/usr/share/wayland-sessions/couch-session.desktop" \
       && -f "$SESSION_FILE" ]]; then
    install -Dm644 "$SESSION_FILE" \
        "/usr/share/wayland-sessions/couch-session.desktop"
fi

# 3. Configure GDM auto-login.
GDM_CONF=/etc/gdm/custom.conf
if [[ -f "$GDM_CONF" ]]; then
    echo "==> Setting GDM auto-login for $USER_TO_LOGIN -> couch-session"
    python3 - "$GDM_CONF" "$USER_TO_LOGIN" <<'PY'
import configparser, sys, pathlib
path = pathlib.Path(sys.argv[1])
user = sys.argv[2]
cfg = configparser.ConfigParser(strict=False)
cfg.optionxform = str  # preserve case
cfg.read(path)
if "daemon" not in cfg:
    cfg["daemon"] = {}
cfg["daemon"]["AutomaticLoginEnable"] = "True"
cfg["daemon"]["AutomaticLogin"] = user
cfg["daemon"]["DefaultSession"] = "couch-session.desktop"
path.write_text("\n".join(
    [f"[{section}]"] + [f"{k}={v}" for k, v in cfg[section].items()] + [""]
    for section in cfg.sections()
).strip() + "\n")
PY
else
    echo "WARN: $GDM_CONF not found — skipping auto-login config." >&2
fi

# Optional: also drop a per-user systemd unit for headless installs
# without GDM. The .service template ships under PKGDATADIR/systemd/.
SYSTEMD_TEMPLATE="$PREFIX/share/couch/systemd/couch-kiosk@.service"
if [[ -f "$SYSTEMD_TEMPLATE" ]]; then
    echo "==> Installing systemd template couch-kiosk@.service"
    install -Dm644 "$SYSTEMD_TEMPLATE" \
        "/etc/systemd/system/couch-kiosk@.service"
    echo "    Enable with: systemctl enable --now couch-kiosk@$USER_TO_LOGIN"
fi

echo "==> Done. Reboot to start in Couch."
