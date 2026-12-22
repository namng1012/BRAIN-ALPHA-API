#!/usr/bin/env bash
# The readiness contract of the BRAIN trigger server, shared by the scripts.
#
# Source it, do not run it. `systemctl is-active` alone is NOT readiness: a
# unit can be "active" while the port is held by an older process or while the
# app is still starting. The server is READY only when all of these hold:
#
#   1. the systemd unit is active (unit mode);
#   2. exactly ONE process listens on the port;
#   3. that process belongs to the unit (its cgroup is the unit's);
#   4. GET /health answers with `"ok": true` and a known `state`.
#
# The port of the unit is BRAIN_SERVER_PORT, exported from the `.env` of the
# repo: the unit is written with that value by `main.py --install-service`,
# and `TriggerServer.serve` reads the same variable. The only default lives
# in Functions/trigger/server.py (DEFAULT_SERVER_PORT); this file has none.

# Export the `.env` of the repo (KEY=VALUE lines, `#` comments) into this
# shell: sourcing a file of assignments is the export, no parser needed.
_env_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
if [[ -f $_env_root/.env ]]; then
    set -a
    # shellcheck disable=SC1091
    source "$_env_root/.env"
    set +a
fi
unset _env_root
PORT="${BRAIN_SERVER_PORT:?BRAIN_SERVER_PORT is not set in .env}"
HEALTH="http://127.0.0.1:${PORT}/health"
UNIT="${BRAIN_SERVER_UNIT:-brain-trigger.service}"
# How long a start/restart waits for the server to be ready.
READY_TIMEOUT="${BRAIN_READY_TIMEOUT:-60}"
# Test seam: the cgroup a ready server's port owner must belong to.
OWNER_CGROUP="${BRAIN_OWNER_CGROUP:-$UNIT}"

listeners() {
    # The LISTEN lines of the port, one per socket.
    ss -ltn 2>/dev/null | awk -v p=":${PORT}" '$4 ~ p"$"'
}

listener_count() {
    listeners | wc -l
}

listener_pids() {
    ss -ltnp 2>/dev/null | awk -v p=":${PORT}" '$4 ~ p"$"' \
        | rg -o 'pid=[0-9]+' | cut -d= -f2 | sort -u
}

unit_active() {
    systemctl --user is-active --quiet "$UNIT" 2>/dev/null
}

health_json() {
    curl -fsS --max-time 3 "$HEALTH" 2>/dev/null
}

health_ok() {
    local json
    json="$(health_json)" || return 1
    printf '%s' "$json" | rg -q '"ok":[[:space:]]*true' || return 1
    printf '%s' "$json" | rg -q '"state":[[:space:]]*"(idle|running|finished)"'
}

health_running() {
    health_json | rg -q '"running":[[:space:]]*true'
}

# The reason of the last failed check, for the diagnostics.
WHY=""

ready_once() {
    local mode="$1" pids
    WHY=""
    if [ "$mode" = "unit" ]; then
        if ! unit_active; then
            WHY="the unit $UNIT is not active"
            return 1
        fi
    fi
    if [ "$(listener_count)" -eq 0 ]; then
        WHY="nothing listens on port $PORT"
        return 1
    fi
    if [ "$(listener_count)" -gt 1 ]; then
        WHY="$(listener_count) sockets listen on port $PORT (a duplicate server?)"
        return 1
    fi
    pids="$(listener_pids)"
    if [ -z "$pids" ]; then
        WHY="the owner of port $PORT cannot be read (ss needs no privilege for it)"
        return 1
    fi
    if [ "$mode" = "unit" ]; then
        if ! rg -q "$OWNER_CGROUP" /proc/"$pids"/cgroup 2>/dev/null; then
            WHY="port $PORT is owned by pid $pids, which is not in $OWNER_CGROUP"
            return 1
        fi
    fi
    if ! health_ok; then
        WHY="GET $HEALTH did not answer a healthy status"
        return 1
    fi
    return 0
}

wait_ready() {
    # Wait, bounded, for readiness. 0 when ready, 1 with diagnostics when not.
    local mode="$1" deadline=$((SECONDS + READY_TIMEOUT))
    while [ "$SECONDS" -lt "$deadline" ]; do
        if ready_once "$mode"; then
            return 0
        fi
        sleep 1
    done
    echo "[brain] NOT READY after ${READY_TIMEOUT}s: $WHY" >&2
    echo "[brain] port $PORT:" >&2
    ss -ltnp 2>/dev/null | rg ":${PORT}" >&2 || true
    if [ "$mode" = "unit" ]; then
        systemctl --user status "$UNIT" --no-pager -n 5 >&2 || true
        echo "[brain] last lines of the unit:" >&2
        journalctl --user -u "$UNIT" -n 20 --no-pager >&2 || true
    fi
    return 1
}

wait_stopped() {
    # Wait, bounded, for the port to be free after a stop.
    local deadline=$((SECONDS + READY_TIMEOUT))
    while [ "$SECONDS" -lt "$deadline" ]; do
        if [ "$(listener_count)" -eq 0 ]; then
            return 0
        fi
        sleep 1
    done
    echo "[brain] the port $PORT is still held after ${READY_TIMEOUT}s:" >&2
    ss -ltnp 2>/dev/null | rg ":${PORT}" >&2 || true
    return 1
}

ready_line() {
    if ready_once unit; then
        echo "[brain] READY: $UNIT owns port $PORT, $HEALTH is healthy"
        return 0
    fi
    echo "[brain] NOT READY: $WHY"
    return 1
}
