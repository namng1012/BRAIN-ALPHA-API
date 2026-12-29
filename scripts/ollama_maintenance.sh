#!/usr/bin/env bash
# V4: reuse verified existing copies; repair persistent /home configuration;
# delete only the verified legacy store after explicit consent. A legitimate
# store may hold relative symlinks (manifests-v2 -> blobs), so they are
# resolved and checked, not refused outright.
set -uo pipefail
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# BRAIN is optional: a cold-start machine may have NVIDIA + Ollama but no
# BRAIN checkout configured (.env). The GPU/memory options below must still
# work there; BRAIN-dependent options report the missing integration instead.
if [[ -f $REPO_ROOT/.env ]]; then
    source "$REPO_ROOT/scripts/brain_server.sh" || exit 1
else
    UNIT=brain-trigger.service
    OLLAMA_API="http://127.0.0.1:11434"
    READY_TIMEOUT="${BRAIN_READY_TIMEOUT:-60}"
    fail() { printf '[brain] %s\n' "$*" >&2; return 1; }
    unit_prop() { systemctl --user show "$UNIT" -p "$1" --value; }
    listeners() { ss -H -ltnp "sport = :${PORT:-9000}"; }
    port_free() { local s; s=$(listeners) && [[ -z $s ]]; }
    owned_port() { return 1; }
    health_state() { return 1; }
    project_model() { fail 'BRAIN project not configured on this machine'; }
    ollama_tags() {
        curl -fsS --max-time 5 "$OLLAMA_API/api/tags" 2>/dev/null | python3 -c '
import json,sys
data=sys.stdin.read()
if not data.strip(): sys.exit(1)
x=json.loads(data)["models"]
assert isinstance(x,list)
print("\n".join(sorted({m["name"] for m in x})))
'
    }
    ollama_ready() { return 1; }
    ready_line() { ollama_api_ready; }
    require_idle_or_stopped() {
        local state
        state=$(unit_prop ActiveState) || return 1
        if [[ $state == inactive || $state == failed ]]; then
            port_free || fail 'port occupied or ownership unknown; refusing operation'
        else
            fail 'BRAIN server state unknown; refusing operation'
        fi
    }
fi
OLLAMA_UNIT=ollama.service
DROPIN_DIR=/etc/systemd/system/ollama.service.d
LOG_CONF=$DROPIN_DIR/zz-no-logging.conf
MODEL_CONF=$DROPIN_DIR/zz-models-path.conf
GPU_CONF=$DROPIN_DIR/zz-nvidia.conf
GPU_LEGACY_CONF=$DROPIN_DIR/zz-nvidia-cuda.conf
DEST=/home/ollama-models
LEGACY=/usr/share/ollama/.ollama/models
BRAIN_WAS_ACTIVE=0
BRAIN_INSTALLED=0

confirm() { local a; read -r -p "$1 [y/N]: " a && [[ $a == y || $a == Y ]]; }
admin() { sudo -v || fail 'sudo denied'; }
inspect() {
    df -h / /home /run || return 1
    sudo find /var/log -maxdepth 1 -type f -name 'syslog*' -exec ls -lh {} + || return 1
    sudo journalctl -u ollama --since '5 minutes ago' --no-pager || return 1
    sudo journalctl --disk-usage || return 1
    ollama list || return 1
    ollama ps || return 1
    echo "--- running Ollama model storage ---"
    show_model_location || return 1
    show_store_sizes || return 1
    ready_line
}
clean_logs() {
    echo 'Deletes CURRENT and archived syslog contents and vacuums ALL system journals, not just Ollama.'
    confirm 'Clean these logs?' || return 0
    admin || return 1
    if confirm 'Back up all syslog files and the last 5000 journal entries first?'; then
        local backup
        backup=$(mktemp -d "$HOME/ollama-logs.XXXXXXXX") || return 1
        # Copy every matched syslog; no deletion if any backup command fails.
        sudo find /var/log -maxdepth 1 -type f \( -name syslog -o -name 'syslog.[0-9]*' \) -exec cp -a -t "$backup" -- {} + || return 1
        sudo journalctl -n 5000 --no-pager > "$backup/system-journal.txt" || return 1
        journalctl --user -u "$UNIT" -n 5000 --no-pager > "$backup/brain-journal.txt" || return 1
        echo "Backup: $backup (journal is a diagnostic excerpt, not a full archive)"
    fi
    if sudo test -f /var/log/syslog; then sudo truncate -s 0 /var/log/syslog || return 1; fi
    sudo find /var/log -maxdepth 1 -type f -name 'syslog.[0-9]*' -delete || return 1
    sudo journalctl --rotate && sudo journalctl --vacuum-size=500M && df -h / /home /run
}
# Operator must prevent new external API calls and mail triggers during this
# short maintenance window. A health check alone cannot make that atomic.
prepare_service_change() {
    local load state
    admin || return 1
    confirm 'Confirm no active Ollama clients/runs, and pause incoming BRAIN triggers until maintenance ends?' || { echo "[ollama] CANCELLED: no service change made" >&2; return 2; }
    load=$(unit_prop LoadState) || return 1
    if [[ $load == not-found ]]; then
        port_free || { fail 'foreign server on BRAIN port'; return 1; }
    elif [[ $load == loaded ]]; then
        BRAIN_INSTALLED=1
        state=$(unit_prop ActiveState) || return 1
        if [[ $state == activating || $state == deactivating ]]; then
            # Auto-restarting unit (Restart=on-failure) flaps between activating
            # and failed; require_idle_or_stopped refuses transitional states, so
            # stop it first or option 6/7 can never run while it is restarting.
            timeout 10 systemctl --user stop "$UNIT" || true
            systemctl --user reset-failed "$UNIT" 2>/dev/null || true
            state=$(unit_prop ActiveState) || return 1
        fi
        require_idle_or_stopped || return 1
        if [[ $state == active ]]; then
            BRAIN_WAS_ACTIVE=1
            bash "$REPO_ROOT/scripts/brain_server.sh" stop || return 1
        fi
    else
        fail 'unknown BRAIN service state'; return 1
    fi
}
wait_ollama() {
    local end=$((SECONDS + READY_TIMEOUT))
    while (( SECONDS < end )); do
        if systemctl is-active --quiet "$OLLAMA_UNIT" && ollama_ready; then return 0; fi
        sleep 1
    done
    fail 'Ollama API or required model NOT READY'
}
finish_service_change() {
    local result=$1
    if ! wait_ollama; then result=1; fi
    # Restore a previously active server even after a failed change/rollback.
    # A successful maintenance also starts an installed server (operator approved).
    if (( BRAIN_WAS_ACTIVE || (BRAIN_INSTALLED && result == 0) )); then
        bash "$REPO_ROOT/scripts/brain_server.sh" start || result=1
    elif (( BRAIN_INSTALLED == 0 )); then
        echo '[brain] unit not installed yet; run brain_server.sh after maintenance'
    else
        echo '[brain] previously stopped server left stopped after failure'
    fi
    df -h / /home /run || result=1
    return "$result"
}
# Preserve an existing managed drop-in exactly, including on rollback.
save_override() {
    local file=$1 backup=$2 existing
    sudo mkdir -p "$DROPIN_DIR" || return 1
    if sudo test -L "$file"; then fail 'managed drop-in is a symlink; inspect manually'; return 1; fi
    if sudo test -e "$file"; then
        existing=$(sudo cat -- "$file") || return 1
        # Never overwrite an existing file that contains unrelated settings.
        if [[ $file == "$LOG_CONF" ]]; then
            [[ $existing == $'[Service]\nEnvironment="OLLAMA_DEBUG=0"\nStandardOutput=null\nStandardError=null' ||
               $existing == $'[Service]\nStandardOutput=journal\nStandardError=journal' ]] || { fail "unexpected contents in $file; inspect manually"; return 1; }
        else
            [[ $existing == $'[Service]\nEnvironment="OLLAMA_MODELS=/home/ollama-models"' ]] || { fail "unexpected contents in $file; inspect manually"; return 1; }
        fi
        sudo cp -a -- "$file" "$backup/original" || return 1
    fi
}
restore_override() {
    local file=$1 backup=$2
    if sudo test -e "$backup/original"; then
        sudo cp -a -- "$backup/original" "$file" || return 1
    else
        sudo rm -f -- "$file" || return 1
    fi
    sudo systemctl daemon-reload && sudo systemctl restart "$OLLAMA_UNIT" && wait_ollama
}
# Print only the requested variable from the running process environment.
running_env_var() {
    local name=$1 pid value
    [[ $name =~ ^[A-Z_][A-Z0-9_]*$ ]] || return 1
    pid=$(systemctl show "$OLLAMA_UNIT" -p MainPID --value) && [[ $pid =~ ^[1-9][0-9]*$ ]] || return 1
    value=$(sudo cat "/proc/$pid/environ" | tr '\0' '\n' | grep "^$name=") || return 1
    [[ $(systemctl show "$OLLAMA_UNIT" -p MainPID --value) == "$pid" ]] || return 1
    printf '%s\n' "$value"
}
# API readiness that does not require the BRAIN project model, so the GPU and
# memory options work on a machine without the BRAIN integration.
ollama_api_ready() {
    curl -fsS --max-time 5 "$OLLAMA_API/api/tags" 2>/dev/null | python3 -c '
import json,sys
data=sys.stdin.read()
if not data.strip(): sys.exit(1)
try: x=json.loads(data)
except ValueError: sys.exit(1)
sys.exit(0 if isinstance(x.get("models"), list) else 1)
'
}
wait_ollama_api() {
    local end=$((SECONDS + READY_TIMEOUT))
    while (( SECONDS < end )); do
        if systemctl is-active --quiet "$OLLAMA_UNIT" && ollama_api_ready; then return 0; fi
        sleep 1
    done
    fail 'Ollama API NOT READY'
}
show_ollama_unit() {
    echo '--- systemctl cat ollama.service ---'
    systemctl cat "$OLLAMA_UNIT"
}
finish_gpu_change() {
    local result=$1
    if ! wait_ollama_api; then result=1; fi
    if (( BRAIN_WAS_ACTIVE || (BRAIN_INSTALLED && result == 0) )); then
        bash "$REPO_ROOT/scripts/brain_server.sh" start || result=1
    elif (( BRAIN_INSTALLED == 0 )); then
        echo '[brain] unit not installed yet; run brain_server.sh after maintenance'
    else
        echo '[brain] previously stopped server left stopped after failure'
    fi
    return "$result"
}
ollama_unit_path() {
    systemctl show "$OLLAMA_UNIT" -p FragmentPath --value
}
# Strip the managed CUDA Environment lines from [Service] of a unit file.
# Used to clean lines left in ollama.service by the previous option-6 design;
# option 6 now writes them to the zz-nvidia.conf drop-in instead.
gpu_unit_strip() {
    python3 -c '
import re,sys
keys=("CUDA_VISIBLE_DEVICES","ROCR_VISIBLE_DEVICES","OLLAMA_VULKAN","GGML_VK_VISIBLE_DEVICES","OLLAMA_NUM_PARALLEL")
pat=re.compile(r"Environment\s*=\s*\"?\s*("+"|".join(keys)+r")\s*=")
out=[]; in_service=False
for line in sys.stdin.read().splitlines():
    s=line.strip()
    if s.startswith("[") and s.endswith("]"):
        in_service=(s=="[Service]"); out.append(line); continue
    if in_service and pat.match(s): continue
    out.append(line)
sys.stdout.write("\n".join(out)+"\n")
'
}
strip_gpu_unit() {
    # Never read and write the same file in one pipeline: tee truncates the
    # target before cat has read it, leaving an empty unit (no ExecStart=)
    # that systemd refuses. Go through a temp file in the same directory and
    # rename atomically, keeping the original intact on any failure.
    local unit_file=$1 tmp
    tmp=$(sudo mktemp "$(dirname -- "$unit_file")/.ollama-unit.XXXXXX") || return 1
    if ! sudo cat -- "$unit_file" | gpu_unit_strip | sudo tee "$tmp" >/dev/null; then
        sudo rm -f -- "$tmp"; return 1
    fi
    if ! sudo grep -q '^ExecStart=' "$tmp"; then
        sudo rm -f -- "$tmp"
        fail "stripped unit lost ExecStart=; original left unchanged: $unit_file"; return 1
    fi
    sudo chmod --reference="$unit_file" "$tmp" && sudo chown --reference="$unit_file" "$tmp" && sudo mv -- "$tmp" "$unit_file"
}
gpu_dropin_content() {
    printf '[Service]\nEnvironment="CUDA_VISIBLE_DEVICES=%s"\nEnvironment="ROCR_VISIBLE_DEVICES=-1"\nEnvironment="OLLAMA_VULKAN=0"\nEnvironment="GGML_VK_VISIBLE_DEVICES=-1"\nEnvironment="OLLAMA_NUM_PARALLEL=%s"\n' "$1" "$OLLAMA_NUM_PARALLEL_VALUE"
}
save_gpu_state() {
    local unit_file=$1 backup=$2
    sudo mkdir -p "$DROPIN_DIR" || return 1
    sudo test -f "$unit_file" || { fail "Ollama unit file not found: $unit_file"; return 1; }
    if sudo test -L "$unit_file"; then fail 'Ollama unit file is a symlink; inspect manually'; return 1; fi
    if sudo test -L "$GPU_CONF"; then fail 'managed GPU drop-in is a symlink; inspect manually'; return 1; fi
    printf '%s' "$unit_file" > "$backup/unit-path" || return 1
    sudo cp -a -- "$unit_file" "$backup/original-unit" || return 1
    if sudo test -e "$GPU_CONF"; then
        sudo cp -a -- "$GPU_CONF" "$backup/original-dropin" || return 1
    fi
    if sudo test -e "$GPU_LEGACY_CONF"; then
        sudo cp -a -- "$GPU_LEGACY_CONF" "$backup/original-legacy-dropin" || return 1
    fi
}
restore_gpu_state() {
    local backup=$1 unit_file
    unit_file=$(cat -- "$backup/unit-path") || return 1
    sudo cp -a -- "$backup/original-unit" "$unit_file" || return 1
    if sudo test -e "$backup/original-dropin"; then
        sudo cp -a -- "$backup/original-dropin" "$GPU_CONF" || return 1
    else
        sudo rm -f -- "$GPU_CONF" || return 1
    fi
    if sudo test -e "$backup/original-legacy-dropin"; then
        sudo cp -a -- "$backup/original-legacy-dropin" "$GPU_LEGACY_CONF" || return 1
    else
        sudo rm -f -- "$GPU_LEGACY_CONF" || return 1
    fi
    sudo systemctl daemon-reload && sudo systemctl restart "$OLLAMA_UNIT" && wait_ollama_api
}
OLLAMA_NUM_PARALLEL_VALUE=${OLLAMA_NUM_PARALLEL:-2}
choose_num_parallel() {
    local answer
    read -r -p "OLLAMA_NUM_PARALLEL [2/4] (Enter = ${OLLAMA_NUM_PARALLEL_VALUE:-2}): " answer || return 1
    answer=${answer:-$OLLAMA_NUM_PARALLEL_VALUE}
    case $answer in
        2|4) OLLAMA_NUM_PARALLEL_VALUE=$answer ;;
        *) fail 'invalid OLLAMA_NUM_PARALLEL value (choose 2 or 4); nothing changed'; return 1 ;;
    esac
}
gpu_env_matches() {
    local configured
    configured=$(systemctl show "$OLLAMA_UNIT" -p Environment --value) || return 1
    python3 -c '
import shlex,sys
expected={"CUDA_VISIBLE_DEVICES":sys.argv[2],"ROCR_VISIBLE_DEVICES":"-1","OLLAMA_VULKAN":"0","GGML_VK_VISIBLE_DEVICES":"-1","OLLAMA_NUM_PARALLEL":sys.argv[3]}
found={}
for item in shlex.split(sys.argv[1]):
    if "=" not in item: continue
    k,v=item.split("=",1)
    if k in expected: found.setdefault(k,[]).append(v)
sys.exit(0 if found=={k:[v] for k,v in expected.items()} else 1)
' "$configured" "$1" "$OLLAMA_NUM_PARALLEL_VALUE"
}
verify_running_gpu_env() {
    local kv
    local expected=("CUDA_VISIBLE_DEVICES=$1" "ROCR_VISIBLE_DEVICES=-1" "OLLAMA_VULKAN=0" "GGML_VK_VISIBLE_DEVICES=-1" "OLLAMA_NUM_PARALLEL=$OLLAMA_NUM_PARALLEL_VALUE")
    for kv in "${expected[@]}"; do
        [[ $(running_env_var "${kv%%=*}") == "$kv" ]] || { fail "running Ollama environment mismatch; expected $kv"; return 1; }
    done
}
# Environment alone does not prove CUDA use: a model larger than VRAM still
# spills to CPU. Probe with a bounded inference and require size_vram > 0 in
# /api/ps; with no local model the configuration is reported as unverified,
# never as silently working on CPU.
verify_gpu_runtime() {
    local tags model payload
    tags=$(ollama_tags) || return 1
    if [[ -z $tags ]]; then
        echo '[ollama] GPU environment verified in the running process; GPU use NOT probed (no local model)'
        return 0
    fi
    model=$(printf '%s\n' "$tags" | head -n 1)
    payload=$(python3 -c 'import json,sys; print(json.dumps({"model":sys.argv[1],"prompt":"Say ok.","stream":False,"options":{"num_predict":4}}))' "$model") || return 1
    curl -fsS --max-time 120 "$OLLAMA_API/api/generate" -H 'Content-Type: application/json' -d "$payload" 2>/dev/null | python3 -c '
import json,sys
d=sys.stdin.read()
if not d.strip(): sys.exit(1)
try: x=json.loads(d)
except ValueError: sys.exit(1)
sys.exit(0 if x.get("done") is True and not x.get("error") else 1)
' || { fail 'GPU probe inference failed'; return 1; }
    curl -fsS --max-time 5 "$OLLAMA_API/api/ps" 2>/dev/null | python3 -c '
import json,sys
d=sys.stdin.read()
if not d.strip(): sys.exit(1)
try: x=json.loads(d)
except ValueError: sys.exit(1)
sys.exit(0 if any(m.get("name")==sys.argv[1] and (m.get("size_vram") or 0) > 0 for m in x.get("models", [])) else 1)
' "$model" || { fail "GPU probe: model not resident on GPU (CPU fallback): $model"; return 1; }
    echo "[ollama] GPU runtime verified: $model resident with size_vram > 0"
}
logging() {
    local mode=$1 backup rc=0 expected
    echo 'This restarts Ollama and briefly stops an idle BRAIN server.'
    if [[ $mode == off ]]; then
        echo 'WARNING: both stdout and stderr will be discarded, including diagnostic errors.'
        expected=null
    else
        echo 'Logging will be explicitly routed to journald; other drop-ins remain untouched.'
        expected=journal
    fi
    confirm "Set Ollama logging to $mode?" || return 0
    prepare_service_change; rc=$?
    if (( rc != 0 )); then return "$rc"; fi
    backup=$(mktemp -d) || { finish_service_change 1; return 1; }
    if ! save_override "$LOG_CONF" "$backup"; then
        finish_service_change 1; return 1
    fi
    if [[ $mode == off ]]; then
        printf '[Service]\nEnvironment="OLLAMA_DEBUG=0"\nStandardOutput=null\nStandardError=null\n' | sudo tee "$LOG_CONF" >/dev/null || rc=1
    else
        printf '[Service]\nStandardOutput=journal\nStandardError=journal\n' | sudo tee "$LOG_CONF" >/dev/null || rc=1
    fi
    if (( rc == 0 )) && sudo systemctl daemon-reload && sudo systemctl restart "$OLLAMA_UNIT" && wait_ollama &&
        [[ $(systemctl show "$OLLAMA_UNIT" -p StandardOutput --value) == "$expected" && $(systemctl show "$OLLAMA_UNIT" -p StandardError --value) == "$expected" ]]; then
        echo "[ollama] logging $mode verified"
    else
        rc=1
        fail 'logging change failed; restoring previous drop-in'
        restore_override "$LOG_CONF" "$backup" || fail "rollback failed; backup retained at $backup"
    fi
    finish_service_change "$rc"
}
# Read the actual running service environment, not a guessed model directory.
model_path() {
    local pid user home
    pid=$(systemctl show "$OLLAMA_UNIT" -p MainPID --value) && [[ $pid =~ ^[1-9][0-9]*$ ]] || return 1
    user=$(systemctl show "$OLLAMA_UNIT" -p User --value) && [[ -n $user ]] || return 1
    home=$(getent passwd "$user" | cut -d: -f6) && [[ $home == /* ]] || return 1
    sudo cat "/proc/$pid/environ" | python3 -c '
import os,sys
items=dict(x.split(b"=",1) for x in sys.stdin.buffer.read().split(b"\0") if b"=" in x)
p=items.get(b"OLLAMA_MODELS") or os.fsencode(os.path.join(os.fsdecode(items.get(b"HOME") or os.fsencode(sys.argv[1])), ".ollama/models"))
p=os.fsdecode(p)
if not os.path.isabs(p): sys.exit(1)
print(p)
' "$home"
}
# Print only the requested variable, never the full process environment.
running_model_env() {
    local pid value
    pid=$(systemctl show "$OLLAMA_UNIT" -p MainPID --value) && [[ $pid =~ ^[1-9][0-9]*$ ]] || return 1
    value=$(sudo cat "/proc/$pid/environ" | tr '\0' '\n' | grep '^OLLAMA_MODELS=') || return 1
    [[ $(systemctl show "$OLLAMA_UNIT" -p MainPID --value) == "$pid" ]] || return 1
    printf '%s\n' "$value"
}
show_model_location() {
    local actual
    if actual=$(running_model_env); then
        printf '%s\n' "$actual"
    else
        actual=$(model_path) || { fail 'cannot read running model storage'; return 1; }
        echo "Effective model path: $actual (OLLAMA_MODELS not confirmed)"
    fi
}
# Require the live service to be the API owner, not a second Ollama server.
verify_live_home() {
    local actual pid listeners
    systemctl is-active --quiet "$OLLAMA_UNIT" || { fail 'Ollama service inactive'; return 1; }
    pid=$(systemctl show "$OLLAMA_UNIT" -p MainPID --value) && [[ $pid =~ ^[1-9][0-9]*$ ]] || { fail 'invalid Ollama MainPID'; return 1; }
    actual=$(running_model_env) && [[ $actual == "OLLAMA_MODELS=$DEST" ]] || { fail 'running Ollama does not have OLLAMA_MODELS=/home/ollama-models'; return 1; }
    [[ $(sudo realpath -e -- "$DEST") == "$DEST" ]] || { fail 'destination missing or symlinked'; return 1; }
    listeners=$(sudo ss -H -ltnp 'sport = :11434') && [[ -n $listeners ]] || { fail 'Ollama API port has no verified listener'; return 1; }
    printf '%s\n' "$listeners" | python3 -c 'import re,sys; lines=sys.stdin.read().splitlines(); sys.exit(0 if lines and all(set(re.findall(r"pid=(\d+)",line))=={sys.argv[1]} for line in lines) else 1)' "$pid" || { fail 'API port ownership does not match Ollama MainPID'; return 1; }
    [[ $(systemctl show "$OLLAMA_UNIT" -p MainPID --value) == "$pid" ]] || { fail 'Ollama PID changed during verification'; return 1; }
    printf '%s\n' "$actual"
}
managed_home_config() {
    sudo test -f "$MODEL_CONF" && ! sudo test -L "$MODEL_CONF" || return 1
    [[ $(sudo cat -- "$MODEL_CONF") == "$(printf '[Service]\nEnvironment="OLLAMA_MODELS=%s"' "$DEST")" ]]
}
verify_home_storage() {
    local configured paths fragment
    verify_live_home || return 1
    [[ $(systemctl show "$OLLAMA_UNIT" -p NeedDaemonReload --value) == no ]] || { fail 'systemd configuration needs daemon-reload'; return 1; }
    managed_home_config || { fail "persistent override missing or unexpected: $MODEL_CONF"; return 1; }
    paths=$(systemctl show "$OLLAMA_UNIT" -p DropInPaths --value) || return 1
    [[ " $paths " == *" $MODEL_CONF "* ]] || { fail 'systemd has not loaded the persistent model override'; return 1; }
    fragment=$(systemctl show "$OLLAMA_UNIT" -p FragmentPath --value) || return 1
    [[ $fragment == /* && $fragment != /run/* && " $paths " != *" /run/"* ]] || { fail 'temporary systemd unit/override detected; cannot establish persistent storage'; return 1; }
    configured=$(systemctl show "$OLLAMA_UNIT" -p Environment --value) || return 1
    python3 -c 'import shlex,sys; v=[x for x in shlex.split(sys.argv[1]) if x.startswith("OLLAMA_MODELS=")]; sys.exit(0 if v==["OLLAMA_MODELS="+sys.argv[2]] else 1)' "$configured" "$DEST" || { fail 'effective systemd OLLAMA_MODELS conflicts with /home'; return 1; }
}
# Repair a previously migrated installation using a different override filename.
# Never edit the operator's other overrides. Restart to prove the persisted path.
ensure_home_config() {
    local backup
    verify_live_home || return 1
    if verify_home_storage; then return 0; fi
    echo '[ollama] repairing persistent /home model override (other overrides unchanged)'
    backup=$(mktemp -d) || return 1
    save_override "$MODEL_CONF" "$backup" || return 1
    if printf '[Service]\nEnvironment="OLLAMA_MODELS=%s"\n' "$DEST" | sudo tee "$MODEL_CONF" >/dev/null &&
        sudo systemctl daemon-reload && sudo systemctl restart "$OLLAMA_UNIT" && wait_ollama && verify_home_storage; then
        echo '[ollama] persistent /home configuration verified after restart'
        return 0
    fi
    fail 'persistent configuration repair failed; restoring previous override; old store retained'
    restore_override "$MODEL_CONF" "$backup" || fail "rollback failed; backup retained at $backup"
    return 1
}
# Distinguish a missing path from a failed privileged inspection.
legacy_state() {
    sudo sh -c 'if [ -e "$1" ] || [ -L "$1" ]; then echo present; else echo absent; fi' sh "$LEGACY"
}
show_store_sizes() {
    local state
    echo '--- model store sizes ---'
    state=$(legacy_state) || return 1
    case "$state" in
        present) sudo du -sh -- "$LEGACY" || return 1 ;;
        absent) echo "[ollama] legacy store absent: $LEGACY" ;;
        *) fail 'unknown legacy store state'; return 1 ;;
    esac
    if sudo test -d "$DEST"; then sudo du -sh -- "$DEST" || return 1; fi
}
# Every entry of a store is a directory, a regular file or a symlink, and
# every symlink must resolve INSIDE the same store to an existing regular
# file. Ollama's manifests-v2 entries are relative links into blobs/, so a
# legitimate store has symlinks; a link that is broken, leaves its store or
# points at a special file is refused. The scan stops at the first entry
# that is none of the three.
check_store_entries() {
    local store=$1 special
    special=$(sudo find "$store" -mindepth 1 ! -type d ! -type f ! -type l -print -quit) || return 1
    [[ -z $special ]] || { fail "unsupported special file in model store: $special; retained"; return 1; }
}
# Verify both copies before changing configuration or deleting anything.
# Do not compare uid/gid/mtime: migration deliberately changes ownership.
verify_legacy_copy() {
    local changes mounts root_dev home_dev src_dev dst_dev
    [[ $(sudo realpath -e -- "$LEGACY") == "$LEGACY" && $(sudo realpath -e -- "$DEST") == "$DEST" && $LEGACY != "$DEST" ]] || { fail 'unsafe model path; retained'; return 1; }
    sudo test -d "$LEGACY/manifests" && sudo test -d "$LEGACY/blobs" &&
        sudo test -d "$DEST/manifests" && sudo test -d "$DEST/blobs" || { fail 'invalid model store; retained'; return 1; }
    root_dev=$(stat -c %d /) && home_dev=$(stat -c %d /home) &&
        src_dev=$(sudo stat -c %d -- "$LEGACY") && dst_dev=$(sudo stat -c %d -- "$DEST") || return 1
    [[ $root_dev != "$home_dev" && $src_dev == "$root_dev" && $dst_dev == "$home_dev" ]] || { fail 'unexpected filesystem layout; old store retained'; return 1; }
    mounts=$(findmnt -rn -o TARGET) || return 1
    if printf '%s\n' "$mounts" | awk -v p="$LEGACY" -v d="$DEST" '($0==p || index($0,p"/")==1 || $0==d || index($0,d"/")==1){found=1} END{exit !found}'; then
        fail 'mount at or below either model store; retained'; return 1
    fi
    check_store_entries "$LEGACY" && check_store_entries "$DEST" || return 1
    links=$(sudo find "$LEGACY" "$DEST" -type l -print) || return 1
    if [[ -n $links ]]; then
        while IFS= read -r link; do
            target=$(sudo readlink -- "$link") || return 1
            # The link must resolve INSIDE its own store to a regular file:
            # a broken link, a link into the other store, or a link to a
            # device would make the deletion unsafe.
            resolved=$(sudo readlink -f -- "$link") || { fail "broken symbolic link: $link -> $target; retained"; return 1; }
            [[ -e $resolved ]] || { fail "broken symbolic link: $link -> $target; retained"; return 1; }
            [[ -f $resolved ]] || { fail "symbolic link target is not a regular file: $link -> $target; retained"; return 1; }
            if [[ $link == "$LEGACY"/* ]]; then
                [[ $resolved == "$LEGACY"/* ]] || { fail "symbolic link leaves the legacy store: $link -> $target; retained"; return 1; }
            else
                [[ $resolved == "$DEST"/* ]] || { fail "new store depends on the legacy store: $link -> $target; retained"; return 1; }
            fi
        done <<< "$links"
    fi
    # -l compares the symlink targets as text; --checksum compares every
    # regular file by content. Extra files in the new store are allowed.
    changes=$(sudo rsync -rlH --checksum --dry-run --itemize-changes -- "$LEGACY/" "$DEST/") || { fail 'rsync copy verification failed; old store retained'; return 1; }
    if [[ -n $changes ]]; then
        fail 'old and new model files differ; old store retained'
        printf '%s\n' "$changes" | head -30 >&2
        return 1
    fi
    echo '[ollama] every legacy file matches the /home copy (checksum)'
}
# Only the known Linux legacy directory is eligible for automatic deletion.
# No deletion of a custom path, symlink, nested mount, or unverified copy.
cleanup_legacy() {
    local src=$1 state
    if [[ $src != "$LEGACY" ]]; then
        fail "custom old store retained: $src (manual review required)"
        return 1
    fi
    state=$(legacy_state) || return 1
    if [[ $state == absent ]]; then
        echo '[ollama] no legacy store to remove'; return 0
    fi
    [[ $state == present ]] || return 1
    verify_home_storage || { fail 'live/persistent /home storage not verified; old store retained'; return 1; }
    ollama_ready && inference_ok || { fail 'Ollama model/inference verification failed; old store retained'; return 1; }
    verify_home_storage && verify_legacy_copy || return 1
    echo "[ollama] removing verified obsolete store: $LEGACY"
    sudo rm -rf --one-file-system -- "$LEGACY" || { fail 'old store removal failed; no rollback to old storage'; return 1; }
    state=$(legacy_state) && [[ $state == absent ]] || {
        fail 'old store removal not confirmed; no rollback to old storage'; return 1
    }
    echo '[ollama] old store removed; /home remains active'
    show_store_sizes || return 1
}
inference_ok() {
    local model payload
    model=$(project_model) || return 1
    payload=$(python3 -c 'import json,sys; print(json.dumps({"model":sys.argv[1],"prompt":"Say ok.","stream":False,"options":{"num_predict":4}}))' "$model") || return 1
    curl -fsS --max-time 120 "$OLLAMA_API/api/generate" -H 'Content-Type: application/json' -d "$payload" 2>/dev/null | python3 -c '
import json,sys
d=sys.stdin.read()
if not d.strip(): sys.exit(1)
try: x=json.loads(d)
except ValueError: sys.exit(1)
sys.exit(0 if x.get("done") is True and not x.get("error") else 1)
'
}
inventory_preserved() {
    local old=$1 new=$2 name
    while IFS= read -r name; do
        grep -Fxq -- "$name" <<< "$new" || { fail "model missing after migration: $name"; return 1; }
    done <<< "$old"
}
migrate_models() {
    local src dst user group before after changes avail need backup rc=0 actual state reuse=0
    echo "Moves models to $DEST; deletes the legacy store $LEGACY only after verified success."
    confirm "Move models to /home and remove the verified old store?" || { echo '[ollama] CANCELLED: models unchanged'; return 0; }
    admin || return 1
    command -v rsync >/dev/null || { fail 'rsync is required'; return 1; }
    systemctl is-active --quiet "$OLLAMA_UNIT" || { fail 'start Ollama first'; return 1; }
    src=$(model_path) && src=$(sudo realpath -e -- "$src") || return 1
    dst=$(sudo realpath -m -- "$DEST") || return 1
    echo "[ollama] running model directory: $src"
    show_store_sizes || return 1
    if [[ $src == "$dst" ]]; then
        echo '[ollama] already migrated; checking the remaining legacy store (no copy needed)'
        verify_live_home && ollama_ready || { fail 'cannot verify active /home store or required model; old store retained'; return 1; }
        state=$(legacy_state) || return 1
        if [[ $state == absent ]] && verify_home_storage; then
            echo '[ollama] no legacy store to remove'
            if [[ $(unit_prop LoadState) == not-found ]] && port_free; then
                echo '[brain] unit not installed yet'; return 0
            fi
            ready_line; return $?
        fi
        [[ $state == present || $state == absent ]] || return 1
        prepare_service_change; rc=$?
        if (( rc != 0 )); then return "$rc"; fi
        if ensure_home_config; then
            cleanup_legacy "$LEGACY" || rc=1
        else
            rc=1
        fi
        finish_service_change "$rc"; return $?
    fi
    [[ $src != / && $dst == "$DEST" && $dst != "$src/"* && $src != "$dst/"* ]] || { fail 'unsafe source/destination'; return 1; }
    sudo test -d "$src/manifests" && sudo test -d "$src/blobs" || { fail 'source is not an Ollama model store'; return 1; }
    [[ $(stat -c %d /home) != "$(stat -c %d /)" ]] || { fail '/home is not a separate filesystem'; return 1; }
    # Reuse a previously copied destination only if the entire legacy store matches.
    # Never merge or overwrite a different nonempty destination.
    if sudo test -e "$dst"; then
        changes=$(sudo find "$dst" -mindepth 1 -maxdepth 1 -print -quit) || return 1
        if [[ -n $changes ]]; then
            [[ $src == "$LEGACY" ]] && verify_legacy_copy || { fail 'existing destination not verified; refusing to overwrite'; return 1; }
            reuse=1
            echo '[ollama] verified existing /home copy; will reuse it'
        fi
    fi
    if (( ! reuse )); then
        avail=$(df -Pk /home | awk 'NR==2 {print $4}') || return 1
        need=$(sudo du -sk -- "$src" | cut -f1) || return 1
        [[ $avail =~ ^[0-9]+$ && $need =~ ^[0-9]+$ ]] && (( avail > need + 102400 )) || { fail 'insufficient destination space'; return 1; }
    fi
    user=$(systemctl show "$OLLAMA_UNIT" -p User --value) && [[ -n $user ]] || return 1
    group=$(systemctl show "$OLLAMA_UNIT" -p Group --value) || return 1
    [[ -n $group ]] || group=$(id -gn "$user") || return 1
    before=$(ollama_tags) && [[ -n $before ]] && ollama_ready || return 1
    echo "Copy $src -> $dst; only a verified legacy store may be deleted."
    prepare_service_change; rc=$?
    if (( rc != 0 )); then return "$rc"; fi
    backup=$(mktemp -d) || { finish_service_change 1; return 1; }
    if ! save_override "$MODEL_CONF" "$backup"; then finish_service_change 1; return 1; fi
    if sudo systemctl stop "$OLLAMA_UNIT" && sudo mkdir -p "$dst" &&
        { if (( reuse )); then verify_legacy_copy; else
            sudo rsync -aH --checksum -- "$src/" "$dst/" &&
            changes=$(sudo rsync -rlH --checksum --dry-run --itemize-changes -- "$src/" "$dst/") && [[ -z $changes ]];
          fi; } &&
        sudo chown -R "$user:$group" "$dst" &&
        printf '[Service]\nEnvironment="OLLAMA_MODELS=%s"\n' "$dst" | sudo tee "$MODEL_CONF" >/dev/null &&
        sudo systemctl daemon-reload && sudo systemctl start "$OLLAMA_UNIT" && wait_ollama &&
        actual=$(model_path) && actual=$(sudo realpath -e -- "$actual") && [[ $actual == "$dst" ]] &&
        after=$(ollama_tags) && [[ -n $after ]] && inventory_preserved "$before" "$after" && inference_ok && verify_home_storage; then
        echo "[ollama] migration verified: $dst"
        # Once deletion starts, never roll back to a potentially removed store.
        cleanup_legacy "$src" || rc=1
    else
        rc=1
        fail 'migration failed; restoring prior configuration; both stores retained'
        restore_override "$MODEL_CONF" "$backup" || fail "rollback failed; backup retained at $backup"
    fi
    finish_service_change "$rc"
}
# Cold start only: a fresh machine that has an NVIDIA GPU. Refuses when no
# NVIDIA device is visible instead of silently falling back to CPU/AMD/Vulkan.
configure_nvidia_cuda() {
    local rows devices choice idx uuid name driver mem unit_file backup rc=0
    command -v nvidia-smi >/dev/null || { fail 'nvidia-smi not found; no NVIDIA GPU detected, CUDA configuration NOT applied'; return 1; }
    rows=$(nvidia-smi --query-gpu=index,uuid,name,driver_version,memory.total --format=csv,noheader,nounits 2>/dev/null) || { fail 'nvidia-smi query failed (driver unavailable?); CUDA configuration NOT applied'; return 1; }
    [[ -n $rows ]] || { fail 'no NVIDIA GPU detected; CUDA configuration NOT applied'; return 1; }
    echo 'Detected NVIDIA GPUs:'
    printf '%s\n' "$rows"
    read -r -p 'GPUs to expose to Ollama (blank = all; or comma list of indices/UUIDs): ' choice || return 1
    devices=$(printf '%s\n' "$rows" | python3 -c '
import sys
rows=[]
for line in sys.stdin:
    parts=[p.strip() for p in line.split(",")]
    if len(parts) >= 2: rows.append((parts[0], parts[1]))
choice = sys.argv[1].strip()
if not choice:
    print(",".join(u for _, u in rows)); sys.exit(0)
by_index={i:u for i,u in rows}; by_uuid={u:u for _,u in rows}; out=[]
for tok in (t.strip() for t in choice.split(",")):
    if not tok: continue
    if tok in by_index: v=by_index[tok]
    elif tok in by_uuid: v=tok
    else: sys.exit(2)
    if v not in out: out.append(v)
if not out: sys.exit(2)
print(",".join(out))
' "$choice") || { fail "invalid GPU selection: $choice; nothing changed"; return 1; }
    choose_num_parallel || return 1
    unit_file=$(ollama_unit_path) || { fail 'cannot resolve ollama.service FragmentPath'; return 1; }
    echo "Devices: $devices"
    echo "Creates drop-in $GPU_CONF ([Service]): CUDA_VISIBLE_DEVICES, ROCR_VISIBLE_DEVICES=-1, OLLAMA_VULKAN=0, GGML_VK_VISIBLE_DEVICES=-1, OLLAMA_NUM_PARALLEL=$OLLAMA_NUM_PARALLEL_VALUE."
    echo "Does not edit $unit_file. Removes legacy $GPU_LEGACY_CONF and strips any CUDA lines previously written into $unit_file."
    echo 'Then: sudo systemctl daemon-reload && sudo systemctl restart ollama. This briefly stops an idle BRAIN server (if installed).'
    confirm 'Configure NVIDIA CUDA exclusively?' || { echo '[ollama] CANCELLED: GPU configuration unchanged'; return 0; }
    prepare_service_change; rc=$?
    (( rc == 0 )) || return "$rc"
    backup=$(mktemp -d) || { finish_gpu_change 1; return 1; }
    if ! save_gpu_state "$unit_file" "$backup"; then finish_gpu_change 1; return 1; fi
    if gpu_dropin_content "$devices" | sudo tee "$GPU_CONF" >/dev/null && sudo rm -f -- "$GPU_LEGACY_CONF" && strip_gpu_unit "$unit_file" && sudo systemctl daemon-reload && sudo systemctl restart "$OLLAMA_UNIT" && wait_ollama_api && gpu_env_matches "$devices" && verify_running_gpu_env "$devices" && verify_gpu_runtime; then
        echo "[ollama] NVIDIA CUDA configuration verified in $GPU_CONF: $devices"
        show_ollama_unit
    else
        rc=1
        fail 'NVIDIA CUDA configuration failed; restoring previous GPU configuration'
        restore_gpu_state "$backup" || fail "rollback failed; backup retained at $backup"
    fi
    finish_gpu_change "$rc"
}
mem_snapshot() {
    echo '--- memory before/after ---'
    free -h | head -n 2 || true
    if command -v nvidia-smi >/dev/null; then
        nvidia-smi --query-gpu=index,memory.used,memory.total --format=csv,noheader 2>/dev/null || echo '[ollama] nvidia-smi query unavailable'
    else
        echo '[ollama] nvidia-smi unavailable: VRAM usage not shown'
    fi
}
loaded_models() {
    curl -fsS --max-time 5 "$OLLAMA_API/api/ps" 2>/dev/null | python3 -c '
import json,sys
d=sys.stdin.read()
if not d.strip(): sys.exit(1)
try: x=json.loads(d)
except ValueError: sys.exit(1)
for m in x.get("models",[]):
    print("\t".join([str(m.get("name","")), str(m.get("size",0)), str(m.get("size_vram",0)), str(m.get("expires_at",""))]))
'
}
# Manual VRAM release: unload selected loaded models via keep_alive=0. The
# Ollama API has no busy/idle flag, so the operator must confirm nothing is
# using the selected models; nothing is killed and Ollama is not restarted.
release_vram() {
    local loaded count choice selected keep_alive before_model
    systemctl is-active --quiet "$OLLAMA_UNIT" && ollama_api_ready || { fail 'Ollama service/API not ready'; return 1; }
    loaded=$(loaded_models) || { fail 'cannot read loaded models from /api/ps'; return 1; }
    if [[ -z $loaded ]]; then echo '[ollama] no models currently loaded; nothing to release'; return 0; fi
    echo 'Loaded models (name, size bytes, VRAM bytes, expires_at):'
    printf '%s\n' "$loaded"
    count=$(printf '%s\n' "$loaded" | wc -l)
    mem_snapshot
    keep_alive=$(running_env_var OLLAMA_KEEP_ALIVE 2>/dev/null || echo 'OLLAMA_KEEP_ALIVE=(unset: server default)')
    echo "Keep-alive setting: $keep_alive"
    echo 'WARNING: Ollama cannot prove a loaded model is idle. Unloading forces a reload (slow) on next use.'
    read -r -p "Unload which? (number(s) 1-$count, 'a' = all, blank = cancel): " choice || return 1
    [[ -n $choice ]] || { echo '[ollama] CANCELLED: no model unloaded'; return 0; }
    selected=$(printf '%s\n' "$loaded" | python3 -c '
import sys
lines=[l for l in sys.stdin.read().splitlines() if l]
choice=sys.argv[1].strip()
if choice.lower()=="a": idx=list(range(len(lines)))
else:
    idx=[]
    for tok in choice.replace(","," ").split():
        if not tok.isdigit() or not (1 <= int(tok) <= len(lines)): sys.exit(2)
        if int(tok)-1 not in idx: idx.append(int(tok)-1)
if not idx: sys.exit(2)
for i in idx: print(lines[i].split("\t")[0])
' "$choice") || { fail "invalid selection: $choice; nothing unloaded"; return 1; }
    echo 'Models to unload:'
    printf '%s\n' "$selected"
    confirm 'Confirm NO active requests or workloads depend on these models?' || { echo '[ollama] CANCELLED: no model unloaded'; return 0; }
    confirm 'Unload selected models now (no restart)?' || { echo '[ollama] CANCELLED: no model unloaded'; return 0; }
    while IFS= read -r before_model; do
        [[ -n $before_model ]] || continue
        curl -fsS --max-time 30 "$OLLAMA_API/api/generate" -H 'Content-Type: application/json' \
            -d "{\"model\":$(printf '%s' "$before_model" | python3 -c 'import json,sys; print(json.dumps(sys.stdin.read()))'),\"prompt\":\"\",\"keep_alive\":0,\"stream\":false}" >/dev/null \
            || { fail "unload request failed: $before_model"; return 1; }
        echo "[ollama] unload requested: $before_model"
    done <<< "$selected"
    sleep 2
    echo 'Remaining loaded models:'
    loaded_models || true
    mem_snapshot
}
remove_gpu_conf() {
    local rc=0 unit_file backup
    unit_file=$(ollama_unit_path) || { fail 'cannot resolve ollama.service FragmentPath'; return 1; }
    echo "Undo option 6: sudo rm -f $GPU_CONF (and legacy $GPU_LEGACY_CONF if present), strips any CUDA lines left in $unit_file ([Service]), then: sudo systemctl daemon-reload && sudo systemctl restart ollama"
    echo 'Other Ollama drop-ins remain untouched. This briefly stops an idle BRAIN server (if installed).'
    confirm 'Undo NVIDIA CUDA configuration and restart Ollama?' || { echo '[ollama] CANCELLED: GPU configuration unchanged'; return 0; }
    prepare_service_change; rc=$?
    (( rc == 0 )) || return "$rc"
    backup=$(mktemp -d) || { finish_gpu_change 1; return 1; }
    if ! save_gpu_state "$unit_file" "$backup"; then finish_gpu_change 1; return 1; fi
    if sudo rm -f -- "$GPU_CONF" "$GPU_LEGACY_CONF" && strip_gpu_unit "$unit_file" && sudo systemctl daemon-reload && sudo systemctl restart "$OLLAMA_UNIT" && wait_ollama_api; then
        echo "[ollama] removed: $GPU_CONF"
        show_ollama_unit
    else
        rc=1
        fail 'undoing NVIDIA CUDA configuration or Ollama restart failed; restoring previous GPU configuration'
        restore_gpu_state "$backup" || fail "rollback failed; backup retained at $backup"
    fi
    finish_gpu_change "$rc"
}
maintenance_main() {
[[ $EUID != 0 ]] || { fail 'run as normal user, not sudo'; return 1; }
[[ $READY_TIMEOUT =~ ^[1-9][0-9]*$ ]] || { fail 'invalid readiness timeout'; return 2; }
while true; do
cat <<'MENU'
Ollama maintenance V4
  1) Check disk and logs
  2) Clean syslog and archived journals
  3) Disable Ollama logging
  4) Restore Ollama logging (journal)
  5) Move models to /home / remove verified old models on /
  6) Configure NVIDIA CUDA only (cold start)
  7) Undo option 6: remove zz-nvidia.conf + daemon-reload + restart
  8) Release VRAM: unload loaded models manually
  0) Exit
MENU
read -r -p 'Choice: ' choice || return 1
case "$choice" in
    1) inspect ;;
    2) clean_logs ;;
    3) logging off ;;
    4) logging on ;;
    5) migrate_models ;;
    6) configure_nvidia_cuda ;;
    7) remove_gpu_conf ;;
    8) release_vram ;;
    0) return 0 ;;
    *) fail 'invalid choice' ;;
esac
done
}
if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
    maintenance_main "$@"
fi
