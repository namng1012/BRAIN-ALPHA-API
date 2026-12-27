#!/usr/bin/env bash
# brain_server.sh — the single controller of the BRAIN trigger server.
#
# Usage:
#   scripts/brain_server.sh [autostart|start|restart|stop|status] [--force]
#   (no command defaults to `autostart`)
#
# Commands:
#   autostart  Install the `brain-trigger.service` unit with `--mail`, enable
#              it with linger (boots before desktop login), install a one-shot
#              OnBootSec=60s guard timer and the XDG desktop fallback, then
#              start the server. Result: the uvicorn server listens on
#              BRAIN_SERVER_PORT and its mail watcher polls INBOX on every boot.
#   start      Start the server if it is not already READY; idempotent and does
#              not interrupt a running pipeline. Repairs the unit if `--mail`
#              is missing. Does not install autostart settings.
#   restart    Reload the unit (picks up code changes), refuse while a run is
#              in progress unless `--force`, then restart and wait for READY.
#   stop       Stop the server and remove every automatic path back: disable
#              the unit, the guard timer and linger, delete the desktop entry.
#              Result: no listener on the port and no `--serve --mail` process;
#              re-enable with `autostart` or `start`.
#   status     Print unit state, `--mail` checks on both the loaded unit and
#              the listening process, port ownership, autostart settings,
#              /health, and READY/NOT READY. Exit 0 only when READY.
#
# Options:
#   --force    Bypass the "no run in progress" guard on `stop`/`restart`.
#
# Environment:
#   `.env` (gitignored, real credentials required; never auto-copied from
#   `.env.example`) exports BRAIN_SERVER_PORT. BRAIN_READY_TIMEOUT overrides
#   the 60 s readiness wait. The trigger token lives in `.brain/trigger_token`
#   (chmod 600) and is passed to the unit by `--install-service --mail`.
#
# systemd user unit `brain-trigger.service` is the sole owner of the server.
# Every live state (start, restart, autostart) is READY only when the unit and
# the process listening on the port both run `main.py --serve --mail`, so the
# mail watcher is listening. `stop` tears down the unit, the boot guard, linger
# and the desktop entry, so nothing can bring the mail watcher back on its own.
set -uo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
UNIT=brain-trigger.service
GUARD_UNIT=brain-trigger-guard.service
GUARD_TIMER=brain-trigger-guard.timer
DESKTOP_ENTRY="$HOME/.config/autostart/brain-trigger.desktop"
USER_UNIT_DIR="$HOME/.config/systemd/user"

fail() { printf '[brain] %s\n' "$*" >&2; return 1; }

# `.env` is gitignored and holds real credentials; never create it from
# `.env.example` automatically — a copied template would only fail later with
# placeholder credentials. Fail early with an actionable message instead.
if [[ ! -f $REPO_ROOT/.env ]]; then
    fail '.env is missing; copy .env.example to .env and fill in real credentials'
    exit 1
fi
if grep -Eq 'ABCD@gmail\.com|ABCD1234|aaaaaaaaaaaaaa|SMTP_PORT=123' "$REPO_ROOT/.env"; then
    fail '.env still has .env.example placeholder values; fill in real credentials'
    exit 1
fi
set -a
# shellcheck disable=SC1091
source "$REPO_ROOT/.env"
set +a
PORT="${BRAIN_SERVER_PORT:?BRAIN_SERVER_PORT is not set in .env}"
HEALTH="http://127.0.0.1:$PORT/health"
OLLAMA_API="http://127.0.0.1:11434"
READY_TIMEOUT="${BRAIN_READY_TIMEOUT:-60}"
unit_prop() { systemctl --user show "$UNIT" -p "$1" --value; }
listeners() { ss -H -ltnp "sport = :$PORT"; }
port_free() { local s; s=$(listeners) && [[ -z $s ]]; }

owned_port() {
    local cg s
    cg=$(unit_prop ControlGroup) && [[ $cg == /* && $cg != / ]] || return 1
    s=$(listeners) && [[ -n $s ]] || return 1
    printf '%s\n' "$s" | python3 -c '
import re, sys
from pathlib import Path
cg = sys.argv[1]
for line in sys.stdin:
    pids = re.findall(r"pid=(\d+)", line)
    if not pids: sys.exit(1)
    for pid in pids:
        try:
            groups = [x.split(":",2)[2] for x in Path(f"/proc/{pid}/cgroup").read_text().splitlines()]
        except (OSError, IndexError): sys.exit(1)
        if not any(g == cg or g.startswith(cg + "/") for g in groups): sys.exit(1)
' "$cg"
}

health_state() {
    curl -fsS --max-time 3 "$HEALTH" | python3 -c '
import json, sys
try:
    x=json.load(sys.stdin); r=x["running"]
    if type(r) is not bool: raise ValueError()
    print("running" if r else "idle")
except (ValueError, KeyError, TypeError): sys.exit(1)
'
}

unit_watches_mail() {
    systemctl --user cat "$UNIT" 2>/dev/null | grep -Eq '^ExecStart=.* main\.py --serve --mail([[:space:]]|$)'
}
unit_watches_mail_loaded() {
    systemctl --user show "$UNIT" -p ExecStart --value 2>/dev/null | grep -Eq 'main\.py --serve --mail([[:space:]]|$)'
}
owner_watches_mail() {
    local s pids p
    s=$(listeners) && [[ -n $s ]] || return 1
    pids=$(printf '%s\n' "$s" | grep -o 'pid=[0-9]*' | cut -d= -f2 | sort -u)
    [[ -n $pids ]] || return 1
    for p in $pids; do
        tr '\0' ' ' < "/proc/$p/cmdline" 2>/dev/null | grep -Eq 'main\.py --serve --mail([[:space:]]|$)' || return 1
    done
}

token_file="$REPO_ROOT/.brain/trigger_token"
ensure_mail_unit() {
    local load token
    load=$(unit_prop LoadState) || return 1
    if [[ $load == not-found ]]; then
        (cd "$REPO_ROOT" && uv run main.py --install-service --mail) || return 1
    elif ! unit_watches_mail; then
        if [[ -f $token_file ]]; then
            token=$(cat "$token_file")
            [[ -n $token ]] || { fail 'empty trigger token'; return 1; }
            (cd "$REPO_ROOT" && BRAIN_TRIGGER_TOKEN="$token" uv run main.py --install-service --mail) || return 1
        else
            (cd "$REPO_ROOT" && uv run main.py --install-service --mail) || return 1
        fi
    else
        return 0
    fi
    systemctl --user daemon-reload || return 1
    unit_watches_mail || { fail 'installed unit still lacks --mail'; return 1; }
}

project_model() {
    python3 - "$REPO_ROOT/Functions/generation/llm/models.py" <<'PY'
import ast, sys
from pathlib import Path
try:
    tree=ast.parse(Path(sys.argv[1]).read_text())
    matches=[]
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id=="MODEL" for t in node.targets):
            matches.append(ast.literal_eval(node.value))
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.target.id=="MODEL":
            matches.append(ast.literal_eval(node.value))
    if len(matches)!=1 or not isinstance(matches[0],str) or not matches[0].strip(): raise ValueError()
    print(matches[0].strip())
except (OSError, SyntaxError, ValueError, TypeError):
    sys.exit("Cannot resolve MODEL from models.py; inspect the project configuration.")
PY
}
ollama_tags() {
    curl -fsS --max-time 5 "$OLLAMA_API/api/tags" | python3 -c '
import json, sys
x=json.load(sys.stdin)["models"]
assert isinstance(x,list)
print("\n".join(sorted({m["name"] for m in x})))
'
}
ollama_ready() {
    local model tags
    model=$(project_model) && tags=$(ollama_tags) && grep -Fxq -- "$model" <<< "$tags"
}

brain_ready() {
    systemctl --user is-active --quiet "$UNIT" && unit_watches_mail_loaded &&
        owner_watches_mail && owned_port && health_state >/dev/null
}
ready_once() { brain_ready && ollama_ready; }
ready_line() {
    if ready_once; then echo "[brain] READY: $HEALTH (Ollama model available, mail watcher enabled)"; else fail 'NOT READY: check unit --mail, port ownership, /health and Ollama'; fi
}
wait_ready() {
    local end=$((SECONDS + READY_TIMEOUT))
    while (( SECONDS < end )); do
        ensure_mail_unit || return 1
        if ready_once; then ready_line; return $?; fi
        sleep 1
    done
    fail 'NOT READY: readiness timed out'
    systemctl --user show "$UNIT" -p ActiveState -p SubState -p Result --no-pager >&2 || true
    listeners >&2 || true
    return 1
}

require_idle_or_stopped() {
    local state run
    state=$(unit_prop ActiveState) || return 1
    if [[ $state == inactive || $state == failed ]]; then
        port_free || fail 'port occupied or ownership unknown; refusing operation'
    elif [[ $state == active ]] && owned_port; then
        run=$(health_state) && [[ $run == idle ]] || fail 'run active or health unknown; refusing operation'
    else
        fail 'server state/ownership unknown or transitioning; refusing operation'
    fi
}
wait_stopped() {
    local end=$((SECONDS + READY_TIMEOUT)) state
    while (( SECONDS < end )); do
        state=$(unit_prop ActiveState) || return 1
        if [[ $state == inactive || $state == failed ]] && port_free; then return 0; fi
        sleep 1
    done
    fail 'NOT STOPPED: unit or port still busy'
}

# The boot guard starts the mail-watching server once after boot, in case the
# network or Ollama was not ready when the unit first tried to start. It has no
# repeating interval, so it can never undo an operator's `stop`.
install_guard() {
    mkdir -p "$USER_UNIT_DIR"
    cat > "$USER_UNIT_DIR/$GUARD_UNIT" <<EOF
[Unit]
Description=Guard BRAIN trigger service (mail watcher)
[Service]
Type=oneshot
ExecStart=bash "$REPO_ROOT/scripts/brain_server.sh" guard
EOF
    cat > "$USER_UNIT_DIR/$GUARD_TIMER" <<'EOF'
[Unit]
Description=Start BRAIN trigger mail watcher after boot
[Timer]
OnBootSec=60s
Unit=brain-trigger-guard.service
[Install]
WantedBy=timers.target
EOF
    systemctl --user daemon-reload || return 1
    systemctl --user enable --now "$GUARD_TIMER" || return 1
}

install_desktop_entry() {
    mkdir -p "$HOME/.config/autostart"
    python3 - "$REPO_ROOT/scripts/brain_server.sh" "$DESKTOP_ENTRY" <<'PY'
from pathlib import Path
import sys
s=sys.argv[1].replace('\\','\\\\\\\\').replace('"','\\\\"').replace('`','\\\\`').replace('$','\\\\$').replace('%','%%')
Path(sys.argv[2]).write_text('[Desktop Entry]\nType=Application\nName=BRAIN trigger server\nExec=bash "'+s+'" start\nTerminal=false\nX-GNOME-Autostart-enabled=true\n')
PY
}

remove_autostart() {
    systemctl --user disable --now "$GUARD_TIMER" 2>/dev/null || true
    systemctl --user reset-failed "$GUARD_UNIT" 2>/dev/null || true
    rm -f "$USER_UNIT_DIR/$GUARD_TIMER" "$USER_UNIT_DIR/$GUARD_UNIT"
    systemctl --user disable "$UNIT" 2>/dev/null || true
    if [[ $(loginctl show-user "$(id -un)" -p Linger --value) == yes ]]; then
        loginctl disable-linger "$(id -un)" || fail 'linger not disabled; run sudo loginctl disable-linger USER'
    fi
    rm -f "$DESKTOP_ENTRY"
    systemctl --user daemon-reload || return 1
}

main() {
    local action=autostart force=0 seen=0 arg state
    for arg in "$@"; do
        case "$arg" in
            --force) force=1 ;;
            autostart|start|restart|stop|guard|status)
                (( seen == 0 )) || { fail 'specify one command'; return 2; }; action=$arg; seen=1 ;;
            --manual|--off|--linger) fail "removed option $arg; use autostart or stop"; return 2 ;;
            *) fail 'usage: brain_server.sh [autostart|start|restart|stop|status] [--force]'; return 2 ;;
        esac
    done
    [[ $EUID != 0 ]] || { fail 'run as your normal user, not sudo'; return 1; }
    [[ $PORT =~ ^[0-9]+$ && $READY_TIMEOUT =~ ^[1-9][0-9]*$ ]] || { fail 'invalid port or timeout'; return 2; }

    case "$action" in
        autostart)
            if ! port_free && ! owned_port; then fail 'foreign listener on server port'; return 1; fi
            ensure_mail_unit || return 1
            systemctl --user enable "$UNIT" || return 1
            if [[ $(loginctl show-user "$(id -un)" -p Linger --value) != yes ]]; then
                loginctl enable-linger "$(id -un)" || { fail 'linger not enabled; use sudo loginctl enable-linger USER'; return 1; }
            fi
            install_desktop_entry || return 1
            install_guard || return 1
            if ! ollama_ready; then
                echo '[brain] autostart installed; waiting for Ollama/model before starting'
                return 0
            fi
            bash "$REPO_ROOT/scripts/brain_server.sh" start ;;
        start|restart)
            ensure_mail_unit || return 1
            ollama_ready || { fail 'Ollama API or configured model unavailable'; return 1; }
            if [[ $action == start ]] && ready_once; then ready_line; return $?; fi
            if ! port_free && ! owned_port; then fail 'port occupied by another process or ownership unknown'; return 1; fi
            if [[ $action == restart && $force == 0 ]]; then require_idle_or_stopped || return 1; fi
            if ! unit_watches_mail_loaded; then systemctl --user daemon-reload || return 1; fi
            if [[ $action == start ]]; then
                state=$(unit_prop ActiveState) || return 1
                if [[ $state == active || $state == activating ]]; then wait_ready; return $?; fi
            fi
            if [[ $(unit_prop ActiveState) == failed ]]; then
                systemctl --user reset-failed "$UNIT" || return 1
            fi
            timeout "$READY_TIMEOUT" systemctl --user "$action" "$UNIT" || return 1
            wait_ready ;;
        guard)
            # Boot-only recovery: runs at boot, never on a 5-minute loop.
            ensure_mail_unit || return 1
            if [[ $(unit_prop ActiveState) == failed ]]; then
                systemctl --user reset-failed "$UNIT" || return 1
            fi
            if ! systemctl --user is-active --quiet "$UNIT"; then
                ollama_ready || { fail 'Ollama API or configured model unavailable'; return 1; }
                timeout "$READY_TIMEOUT" systemctl --user start "$UNIT" || return 1
            fi
            wait_ready ;;
        stop)
            if [[ $(unit_prop LoadState) != not-found ]]; then
                if [[ $force != 1 ]]; then require_idle_or_stopped || return 1; fi
                timeout "$READY_TIMEOUT" systemctl --user stop "$UNIT" || return 1
                wait_stopped || return 1
            fi
            remove_autostart || return 1
            systemctl --user reset-failed "$UNIT" 2>/dev/null || true
            if ! port_free; then fail 'port still held after stop'; return 1; fi
            if pgrep -f 'main\.py --serve --mail' >/dev/null; then fail 'a mail-watching process is still alive'; return 1; fi
            echo '[brain] STOPPED (unit, boot guard, linger and desktop entry removed; mail watcher off)' ;;
        status)
            local listen_line unit_state run_state enabled_state timer_state
            enabled_state=$(systemctl --user is-enabled "$UNIT" 2>/dev/null) || enabled_state=disabled
            timer_state=$(systemctl --user is-enabled "$GUARD_TIMER" 2>/dev/null) || timer_state=disabled
            if port_free; then
                listen_line='[brain] listen: NO (port free, nothing listening)'
            else
                listen_line="[brain] listen: YES on $PORT -> $(listeners | tr '\n' ' ')"
            fi
            printf '[brain] unit: %s (enabled=%s, ExecStart --mail=%s)\n' \
                "$(unit_prop ActiveState)" "$enabled_state" \
                "$(unit_watches_mail_loaded && echo yes || echo no)"
            printf '[brain] loaded unit --mail: %s | listener process --mail: %s | owned by unit: %s\n' \
                "$(unit_watches_mail_loaded && echo yes || echo no)" \
                "$(owner_watches_mail && echo yes || echo no)" \
                "$(owned_port && echo yes || echo no)"
            printf '[brain] autostart: linger=%s, guard timer=%s, desktop entry=%s\n' \
                "$(loginctl show-user "$(id -un)" -p Linger --value)" "$timer_state" \
                "$( [[ -f $DESKTOP_ENTRY ]] && echo installed || echo none )"
            printf '%s\n' "$listen_line"
            if health_state >/dev/null 2>&1; then
                run_state=$(health_state)
                printf '[brain] health: %s (%s)\n' "$HEALTH" "$run_state"
            else
                printf '[brain] health: %s (unreachable)\n' "$HEALTH"
            fi
            if ready_once; then ready_line; else fail 'NOT READY: check unit --mail, port ownership, /health and Ollama'; fi ;;
    esac
}

if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
    main "$@"
fi
