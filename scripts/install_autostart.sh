#!/usr/bin/env bash
# Install the "server starts when the machine boots" rule.
#
# The server has to be up before the operator is there: the trigger is a
# mail that arrives while nobody is watching, and a run that starts at
# 03:00 must find the server waiting.
#
# Two mechanisms, and they are not the same:
#
#   - systemd user unit + `enable-linger`: the server comes up when the
#     machine boots, BEFORE anybody logs in. This is the one that matters
#     for a mail trigger: the mailbox is polled by the server, not by a
#     person.
#   - XDG autostart (.desktop): the server comes up when the desktop
#     session starts. It is the fallback for a machine where linger
#     cannot be enabled.
#
# The script does NOT start the server: it only installs the rule. Use
# `scripts/start_server.sh start` to bring it up now.

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
AUTOSTART_DIR="$HOME/.config/autostart"
DESKTOP_PATH="$AUTOSTART_DIR/brain-trigger.desktop"

USE_LINGER=1
USE_AUTOSTART=0

while [ $# -gt 0 ]; do
    case "$1" in
        --autostart) USE_AUTOSTART=1; USE_LINGER=0 ;;
        --linger)    USE_LINGER=1; USE_AUTOSTART=0 ;;
        *) echo "usage: $0 [--linger|--autostart]" >&2; exit 2 ;;
    esac
    shift
done

# -- the token the server needs ---------------------------------------------

STATE_DIR="$REPO_ROOT/.brain"
TOKEN_FILE="$STATE_DIR/trigger_token"
mkdir -p "$STATE_DIR"

if [ -z "${BRAIN_TRIGGER_TOKEN:-}" ] && [ ! -f "$TOKEN_FILE" ]; then
    ( umask 077; printf 'k1-%s' "$(od -An -N12 -tx1 /dev/urandom | tr -d ' \n')" > "$TOKEN_FILE" )
fi

TOKEN="${BRAIN_TRIGGER_TOKEN:-$(cat "$TOKEN_FILE" 2>/dev/null || echo '')}"
if [ -z "$TOKEN" ]; then
    echo "no token: set BRAIN_TRIGGER_TOKEN or create $TOKEN_FILE" >&2
    exit 1
fi

# -- systemd ----------------------------------------------------------------

if [ "$USE_LINGER" = "1" ]; then
    echo "[brain] installing the systemd user unit"
    cd "$REPO_ROOT"
    BRAIN_TRIGGER_TOKEN="$TOKEN" uv run main.py --install-service --mail
    systemctl --user daemon-reload
    systemctl --user enable brain-trigger.service

    # Linger is what makes the unit start at BOOT instead of at login.
    # Without it, the user manager only exists while somebody is logged
    # in, and the mail trigger of 03:00 finds nothing listening.
    loginctl enable-linger "$USER" 2>/dev/null || {
        echo "[brain] could not enable linger — run: sudo loginctl enable-linger $USER" >&2
    }

    # The service must start NOW too, not only at the next boot.
    systemctl --user restart brain-trigger.service
    sleep 2
    if curl -fsS --max-time 3 http://127.0.0.1:8770/health >/dev/null 2>&1; then
        echo "[brain] the server is waiting on http://127.0.0.1:8770"
    else
        echo "[brain] the service did not answer — check: systemctl --user status brain-trigger.service" >&2
    fi
fi

# -- XDG autostart (the fallback) -------------------------------------------

if [ "$USE_AUTOSTART" = "1" ]; then
    echo "[brain] installing the XDG autostart entry"
    mkdir -p "$AUTOSTART_DIR"
    cat > "$DESKTOP_PATH" <<DESKTOP
[Desktop Entry]
Type=Application
Name=BRAIN trigger server
Comment=BRAIN run trigger: the server waits for a BRAIN RUN mail
Exec=$REPO_ROOT/scripts/start_server.sh start
Terminal=false
X-GNOME-Autostart-enabled=true
DESKTOP
    chmod +x "$REPO_ROOT/scripts/start_server.sh"
    echo "[brain] the server will start when the desktop session starts"
fi
