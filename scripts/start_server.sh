#!/usr/bin/env bash
# Linux only. systemd is the sole supported server owner.
# Source this file for shared checks; execute it for start/stop/restart/status.
#
# The port is BRAIN_SERVER_PORT, exported from the `.env` of the repo: the
# server reads the same variable (Functions/trigger/server.py), so the probe
# and the server cannot disagree. The only default lives in
# Functions/trigger/server.py (DEFAULT_SERVER_PORT); this file has none.
# 9000 is the default because 8770 on this machine can be held by an SSH
# tunnel to another server, and a foreign listener refuses the start.
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
UNIT=brain-trigger.service
# Export the `.env` of the repo (KEY=VALUE lines, `#` comments) into this
# shell: sourcing a file of assignments is the export, no parser needed.
if [[ -f $REPO_ROOT/.env ]]; then
    set -a
    # shellcheck disable=SC1091
    source "$REPO_ROOT/.env"
    set +a
fi
PORT="${BRAIN_SERVER_PORT:?BRAIN_SERVER_PORT is not set in .env}"
HEALTH="http://127.0.0.1:$PORT/health"
OLLAMA_API="http://127.0.0.1:11434"
READY_TIMEOUT="${BRAIN_READY_TIMEOUT:-60}"

fail() { printf '[brain] %s\n' "$*" >&2; return 1; }
unit_prop() { systemctl --user show "$UNIT" -p "$1" --value; }
listeners() { ss -H -ltnp "sport = :$PORT"; }
port_free() { local s; s=$(listeners) && [[ -z $s ]]; }

# Check every listener's cgroup, not just whether something answers HTTP.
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
    # The supplied investigation confirms the boolean `running` field.
    curl -fsS --max-time 3 "$HEALTH" | python3 -c '
import json, sys
try:
    x=json.load(sys.stdin); r=x["running"]
    if type(r) is not bool: raise ValueError()
    print("running" if r else "idle")
except (ValueError, KeyError, TypeError): sys.exit(1)
'
}
project_model() {
    # Read the configured literal without importing generation dependencies.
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
brain_ready() { systemctl --user is-active --quiet "$UNIT" && owned_port && health_state >/dev/null; }
ready_once() { brain_ready && ollama_ready; }
ready_line() {
    if ready_once; then echo "[brain] READY: $HEALTH (Ollama model available)"; else fail 'NOT READY: check unit, port ownership, /health and Ollama'; fi
}
wait_ready() {
    local end=$((SECONDS + READY_TIMEOUT))
    while (( SECONDS < end )); do
        if ready_once; then ready_line; return $?; fi
        sleep 1
    done
    fail 'NOT READY: readiness timed out'
    systemctl --user show "$UNIT" -p ActiveState -p SubState -p Result --no-pager >&2 || true
    listeners >&2 || true
    return 1
}
# Refuse unknown state, including an unowned listener or a unit still starting.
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
        if [[ $state == inactive || $state == failed ]] && port_free; then echo '[brain] STOPPED'; return 0; fi
        sleep 1
    done
    fail 'NOT STOPPED: unit or port still busy'
}
main() {
    local action=start force=0 seen=0 arg state load
    for arg in "$@"; do
        case "$arg" in
            --force) force=1 ;;
            start|stop|restart|status) (( seen == 0 )) || { fail 'specify one command'; return 2; }; action=$arg; seen=1 ;;
            --manual) fail 'manual mode removed; use systemd (stop legacy manual processes separately)'; return 2 ;;
            *) fail 'usage: start_server.sh [--force] [start|stop|restart|status]'; return 2 ;;
        esac
    done
    [[ $EUID != 0 ]] || { fail 'run as your normal user, not sudo'; return 1; }
    [[ $PORT =~ ^[0-9]+$ && $READY_TIMEOUT =~ ^[1-9][0-9]*$ ]] || { fail 'invalid port or timeout'; return 2; }
    load=$(unit_prop LoadState) || return 1
    case "$action" in
        start|restart)
            [[ $load == not-found ]] && { fail "no unit installed; run scripts/install_autostart.sh"; return 1; }
            ollama_ready || { fail 'Ollama API or configured model unavailable'; return 1; }
            if [[ $action == start ]] && ready_once; then ready_line; return $?; fi
            # A foreign listener must never trigger a second server.
            if ! port_free && ! owned_port; then fail 'port occupied by another process or ownership unknown'; return 1; fi
            if [[ $action == restart && $force == 0 ]]; then require_idle_or_stopped || return 1; fi
            if [[ $action == start ]]; then
                state=$(unit_prop ActiveState) || return 1
                # Start is idempotent and must not interrupt a run.
                if [[ $state == active || $state == activating ]]; then wait_ready; return $?; fi
            fi
            # A failed unit can be held by the start limit (5 starts / 300 s):
            # `systemctl start` then refuses until the counter is cleared.
            if [[ $(unit_prop ActiveState) == failed ]]; then
                systemctl --user reset-failed "$UNIT" || return 1
            fi
            timeout "$READY_TIMEOUT" systemctl --user "$action" "$UNIT" || return 1
            wait_ready ;;
        stop)
            if [[ $load == not-found ]]; then echo '[brain] STOPPED (no unit installed)'; return 0; fi
            [[ $force == 1 ]] || require_idle_or_stopped || return 1
            timeout "$READY_TIMEOUT" systemctl --user stop "$UNIT" || return 1
            wait_stopped ;;
        status) systemctl --user show "$UNIT" -p ActiveState -p SubState -p Result --no-pager && ready_line ;;
    esac
}
if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
    set -uo pipefail
    main "$@"
fi
