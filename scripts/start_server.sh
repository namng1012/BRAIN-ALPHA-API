#!/usr/bin/env bash
# Start the BRAIN trigger server and leave it waiting.
#
# The server is a standby: it holds no run and starts one only when a
# trigger arrives (a `BRAIN RUN` mail in the mailbox, or a POST /run).
# This script brings it up, detached from the terminal, so the shell that
# started it can be closed.
#
#   scripts/start_server.sh            # start (no-op if it is already up)
#   scripts/start_server.sh status     # what the server knows
#   scripts/start_server.sh stop       # stop it
#   scripts/start_server.sh restart    # stop it and bring it up again
#
# The token is what authorises /run and /stop. It is read from the
# environment first, and otherwise kept in .brain/trigger_token so it
# survives a restart of the machine. The server itself never reads it from
# .env — a file on the machine must not be able to open the trigger.

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
STATE_DIR="$REPO_ROOT/.brain"
PID_FILE="$STATE_DIR/server.pid"
TOKEN_FILE="$STATE_DIR/trigger_token"
LOG_DIR="$REPO_ROOT/results"
LOG_FILE="$LOG_DIR/server.log"

PORT="${BRAIN_SERVER_PORT:-8770}"
HEALTH="http://127.0.0.1:${PORT}/health"
UNIT="brain-trigger.service"

UV="$(command -v uv || echo "$HOME/.local/bin/uv")"

command -v curl >/dev/null || { echo "curl is required" >&2; exit 1; }

mkdir -p "$STATE_DIR" "$LOG_DIR"

# -- the token ------------------------------------------------------------

read_token() {
    if [ -n "${BRAIN_TRIGGER_TOKEN:-}" ]; then
        printf '%s' "$BRAIN_TRIGGER_TOKEN"
        return
    fi
    if [ ! -f "$TOKEN_FILE" ]; then
        # `k1-` prefix keeps it recognisable in a log or a shell history.
        ( umask 077; printf 'k1-%s' "$(od -An -N12 -tx1 /dev/urandom | tr -d ' \n')" > "$TOKEN_FILE" )
    fi
    cat "$TOKEN_FILE"
}

TOKEN="$(read_token)"
export BRAIN_TRIGGER_TOKEN="$TOKEN"
export BRAIN_NOTIFY=1

# -- helpers --------------------------------------------------------------

is_up() {
    curl -fsS --max-time 2 "$HEALTH" >/dev/null 2>&1
}

# -- start ----------------------------------------------------------------

start() {
    if is_up; then
        echo "[brain] the server is already up on port ${PORT}"
        show_status
        return 0
    fi

    # setsid: the server gets its own session, so it is not in the process
    # group of the shell — closing that shell does not take it down, and a
    # SIGTERM aimed at the group does not reach it by accident.
    cd "$REPO_ROOT"
    setsid nohup "$UV" run main.py --serve --mail >>"$LOG_FILE" 2>&1 &
    echo $! > "$PID_FILE"

    for _ in $(seq 1 30); do
        if is_up; then
            echo "[brain] the server is waiting on http://127.0.0.1:${PORT}"
            echo "[brain] token: ${TOKEN}"
            echo "[brain] log: ${LOG_FILE}"
            return 0
        fi
        sleep 1
    done

    echo "[brain] the server did not answer after 30s — see ${LOG_FILE}" >&2
    return 1
}

# -- stop -----------------------------------------------------------------

stop() {
    if [ -f "$PID_FILE" ]; then
        pid="$(cat "$PID_FILE")"
        # The whole group: `uv` spawns the real python as a child, so the
        # pid alone would leave the python behind.
        kill -TERM -"$(ps -o pgid= "$pid" | tr -d ' ')" 2>/dev/null || kill -TERM "$pid" 2>/dev/null || true
        rm -f "$PID_FILE"
        echo "[brain] the server was asked to stop"
        return 0
    fi
    echo "[brain] no pid file: this script did not start the server"
    return 0
}

# -- restart ---------------------------------------------------------------

# The server can live in two places: under systemd (the unit of the
# repo) or started by this script. A restart has to hit the one that
# is actually running, or it stops nothing and starts a second server on
# a port that is already taken.
restart() {
    if systemctl --user is-active --quiet "$UNIT" 2>/dev/null; then
        systemctl --user restart "$UNIT"
        for _ in $(seq 1 30); do
            if is_up; then
                echo "[brain] the server is waiting on http://127.0.0.1:${PORT}"
                return 0
            fi
            sleep 1
        done
        echo "[brain] the server did not answer after 30s — see ${LOG_FILE}" >&2
        return 1
    fi
    stop
    start
}

# -- status ---------------------------------------------------------------

show_status() {
    if is_up; then
        curl -fsS --max-time 5 "$HEALTH"
        echo
    else
        echo "[brain] the server is not answering on ${HEALTH}"
    fi
}

case "${1:-start}" in
    start)   start ;;
    stop)    stop ;;
    restart) restart ;;
    status)  show_status ;;
    *)       echo "usage: $0 [start|stop|restart|status]" >&2; exit 2 ;;
esac
