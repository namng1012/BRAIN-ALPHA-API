#!/usr/bin/env bash
# Switch the KV cache type of the local Ollama server, then restart it.
#   scripts/ollama_kv_cache.sh [f16|q8_0|q4_0]
# No argument prints the current type. Measured on this machine with
# LFM2.5-230M at num_ctx=4096: f16 885 MB, q8_0 657 MB, q4_0 653 MB of
# llama-server host RSS. q8_0 is the safe choice: q4_0 saves no more and
# loses attention precision.
set -uo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/start_server.sh" || exit 1

UNIT=ollama.service
DROPIN_DIR=/etc/systemd/system/ollama.service.d
KV_CONF=$DROPIN_DIR/zz-kv-cache.conf
TYPES=(f16 q8_0 q4_0)

current() {
    systemctl show "$UNIT" -p Environment --value | tr ' ' '\n' |
        sed -n 's/^OLLAMA_KV_CACHE_TYPE=//p' | tail -1
}

set_type() {
    local type="$1" tmp
    tmp=$(mktemp) || return 1
    cat > "$tmp" <<EOF
[Service]
Environment="OLLAMA_FLASH_ATTENTION=1"
Environment="OLLAMA_KV_CACHE_TYPE=$type"
EOF
    sudo -v || { rm -f "$tmp"; fail 'sudo denied'; return 1; }
    sudo install -D -m 644 "$tmp" "$KV_CONF" || { rm -f "$tmp"; return 1; }
    rm -f "$tmp"
    sudo systemctl daemon-reload || return 1
    sudo systemctl restart "$UNIT" || return 1
    echo "[brain] Ollama KV cache type: $type (restarted $UNIT)"
}

main() {
    local type=${1:-}
    if [[ -z $type ]]; then
        local type
        type=$(current) && [[ -n $type ]] || type='f16 (default)'
        echo "KV cache type: $type"
        echo "choices: ${TYPES[*]}"
        return 0
    fi
    [[ $EUID != 0 ]] || { fail 'run as your normal user, not sudo'; return 1; }
    local t
    for t in "${TYPES[@]}"; do
        [[ $t == "$type" ]] && { set_type "$type"; return $?; }
    done
    fail "usage: ollama_kv_cache.sh [${TYPES[*]}]"; return 2
}

if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
    main "$@"
fi
