#!/usr/bin/env bash
# Install/update the user service and return success only if ready.
set -euo pipefail
# The port of the server comes from the `.env` of the repo: start_server.sh
# exports it below, and the unit and the scripts read the same variable. No
# default here: the only default lives in Functions/trigger/server.py.
source "$(dirname "${BASH_SOURCE[0]}")/start_server.sh"
[[ $EUID != 0 ]] || { fail 'run as normal user, not sudo'; exit 1; }
mode=${1:---linger}
[[ $# -le 1 && ( $mode == --linger || $mode == --autostart || $mode == --off ) ]] || { fail 'usage: install_autostart.sh [--linger|--autostart|--off]'; exit 2; }
if [[ $mode == --off ]]; then
    # Undo what the two install modes set up: the boot unit, linger and the
    # desktop entry. The unit file and the trigger token are kept, so
    # re-enabling later is `systemctl --user enable`, not a reinstall.
    load=$(unit_prop LoadState) || exit 1
    if [[ $load != not-found ]]; then
        systemctl --user disable "$UNIT" || { fail 'could not disable the unit'; exit 1; }
    fi
    if [[ $(loginctl show-user "$(id -un)" -p Linger --value) == yes ]]; then
        loginctl disable-linger "$(id -un)" || { fail 'linger not disabled; run sudo loginctl disable-linger USER'; exit 1; }
    fi
    rm -f "$HOME/.config/autostart/brain-trigger.desktop"
    echo '[brain] autostart disabled (unit, linger, desktop entry)'
    exit 0
fi
# Don't install over a foreign listener or rewrite a unit during an unknown transition.
if ! port_free && ! owned_port; then fail 'foreign listener on server port'; exit 1; fi
# Install and enable the unit BEFORE requiring Ollama: on a fresh clone the
# mail-watching service is registered at boot even while Ollama is still being
# set up, and the guard timer can start it as soon as the model is available.
cd "$REPO_ROOT"
mkdir -p .brain
TOKEN_FILE=.brain/trigger_token
# Preserve the persistent token, including on repeated installation.
if [[ -f $TOKEN_FILE ]]; then
    TOKEN=$(cat "$TOKEN_FILE")
    if [[ -n ${BRAIN_TRIGGER_TOKEN:-} && $BRAIN_TRIGGER_TOKEN != "$TOKEN" ]]; then
        fail 'environment token differs from stored token; resolve explicitly'; exit 1
    fi
else
    # An installed service without a token file may have been provisioned
    # with an environment token. Do not silently rotate that credential.
    load=$(unit_prop LoadState) || { fail 'cannot establish installed unit state'; exit 1; }
    if [[ $load != not-found && -z ${BRAIN_TRIGGER_TOKEN:-} ]]; then
        fail 'existing unit has no stored token; supply the existing BRAIN_TRIGGER_TOKEN explicitly'; exit 1
    fi
    TOKEN=${BRAIN_TRIGGER_TOKEN:-k1-$(od -An -N12 -tx1 /dev/urandom | tr -d ' \n')}
    (umask 077; printf '%s' "$TOKEN" > "$TOKEN_FILE")
fi
[[ -n $TOKEN ]] || { fail 'empty trigger token'; exit 1; }
chmod 600 "$TOKEN_FILE"
# Use the project's existing installer, not a second generated unit.
BRAIN_TRIGGER_TOKEN="$TOKEN" uv run main.py --install-service --mail
unset TOKEN
systemctl --user daemon-reload
# Refuse to enable an outdated/unbounded restart policy.
restart=$(unit_prop Restart)
burst=$(unit_prop StartLimitBurst)
interval=$(unit_prop StartLimitIntervalUSec)
[[ $restart == on-failure && $burst == 5 && ( $interval == 5min || $interval == 300s || $interval == 5m ) ]] || {
    fail 'installed unit is missing the expected bounded restart policy (on-failure, 5 starts / 300s)'; exit 1;
}
if [[ $mode == --linger ]]; then
    systemctl --user enable "$UNIT"
    if [[ $(loginctl show-user "$(id -un)" -p Linger --value) != yes ]]; then
        loginctl enable-linger "$(id -un)" || { fail 'linger not enabled; use sudo loginctl enable-linger USER or --autostart'; exit 1; }
    fi
    [[ $(loginctl show-user "$(id -un)" -p Linger --value) == yes ]] || { fail 'linger verification failed'; exit 1; }
else
    # Desktop fallback also installs the unit and starts it now, but does not
    # disable existing linger/boot settings that the operator may rely on.
    mkdir -p "$HOME/.config/autostart"
    python3 - "$REPO_ROOT/scripts/start_server.sh" "$HOME/.config/autostart/brain-trigger.desktop" <<'PY'
from pathlib import Path
import sys
# Desktop Entry Exec quoting; escape backslashes twice (value + Exec parser).
s=sys.argv[1].replace('\\','\\\\\\\\').replace('"','\\\\"').replace('`','\\\\`').replace('$','\\\\$').replace('%','%%')
Path(sys.argv[2]).write_text('[Desktop Entry]\nType=Application\nName=BRAIN trigger server\nExec=bash "'+s+'" start\nTerminal=false\nX-GNOME-Autostart-enabled=true\n')
PY
    echo '[brain] desktop autostart installed (login, not guaranteed at boot)'
fi
# The boot guard clears a start-limit failure (e.g. network not yet up) and
# repairs a unit whose ExecStart lost `--mail`, every boot / every 5 minutes.
mkdir -p "$HOME/.config/systemd/user"
cat > "$HOME/.config/systemd/user/brain-trigger-guard.service" <<EOF
[Unit]
Description=Guard BRAIN trigger service (mail watcher)
[Service]
Type=oneshot
ExecStart=bash "$REPO_ROOT/scripts/start_server.sh" guard
EOF
cat > "$HOME/.config/systemd/user/brain-trigger-guard.timer" <<'EOF'
[Unit]
Description=Check BRAIN trigger mail watcher after boot and periodically
[Timer]
OnBootSec=30s
OnUnitActiveSec=5min
Unit=brain-trigger-guard.service
[Install]
WantedBy=timers.target
EOF
systemctl --user daemon-reload
systemctl --user enable --now brain-trigger-guard.timer
# A ready server is left alone. An unhealthy active server is not killed.
if ! ollama_ready; then
    echo '[brain] unit installed; waiting for Ollama/model before starting'
    exit 0
fi
ensure_mail_unit || exit 1
if ! ready_once; then
    bash "$REPO_ROOT/scripts/start_server.sh" start
fi
ready_line
