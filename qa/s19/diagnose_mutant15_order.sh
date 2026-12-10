#!/usr/bin/env bash
set -euo pipefail

evidence=$1
identity=$2
unit="s19-native-diagnostic.service"
children="${S19_DIAGNOSTIC_MAX_CHILDREN:-1}"
[[ "$children" == 1 || "$children" == 4 ]]
export SYSTEMD_COLORS=0
trace_env=()
if [[ -n "${S19_TRACE_DIR:-}" ]]; then
    trace_env=(--setenv="S19_TRACE_DIR=$S19_TRACE_DIR"
        --setenv="PYTHONPATH=$S19_TRACE_PLUGIN_DIR"
        --setenv=PYTEST_PLUGINS=s19_pytest_trace)
fi
if [[ -n "${S19_CASE_NODEID:-}" ]]; then
    trace_env+=(--setenv="S19_CASE_NODEID=$S19_CASE_NODEID" --setenv="S19_EXPECTED_MUTANT=$identity")
fi
if [[ -n "${S19_DIAGNOSTIC_HASH_SEED:-}" ]]; then
    [[ "$S19_DIAGNOSTIC_HASH_SEED" =~ ^[0-9]+$ ]]
    trace_env+=(--setenv="PYTHONHASHSEED=$S19_DIAGNOSTIC_HASH_SEED")
fi

# A cgroup limit protects the hosted runner while preserving native discovery and tests.
# The configured memory and time limits make this a diagnostic, not campaign evidence.
sudo systemd-run --unit="$unit" --wait --pipe \
    --uid="$(id -u)" --gid="$(id -g)" --working-directory="$PWD" \
    --setenv="PATH=$PATH" --setenv="HOME=$HOME" \
    --setenv="CORS_ORIGINS=$CORS_ORIGINS" --setenv=PYTHONUNBUFFERED=1 \
    "${trace_env[@]}" \
    --property=MemoryAccounting=yes --property=MemoryMax=3G --property=MemorySwapMax=0 \
    --property=OOMPolicy=continue --property=RuntimeMaxSec=185s \
    --property=TimeoutStopSec=10s \
    "$(command -v mutmut)" run --max-children "$children" "$identity" \
    > "$evidence/run.log" 2>&1 &
runner=$!
watcher=""
if [[ -n "${S19_CASE_BUDGET_SCRIPT:-}" ]]; then
    python "$S19_CASE_BUDGET_SCRIPT" "$evidence" --mutant "$identity" --runner-pid "$runner" &
    watcher=$!
fi
set +e
while kill -0 "$runner" 2>/dev/null; do
    {
        date -u +%FT%T.%NZ
        systemctl show "$unit" -p MainPID -p ActiveState -p SubState -p MemoryCurrent -p MemoryPeak
        group="$(systemctl show "$unit" -p ControlGroup --value)"
        if [[ "$group" == /system.slice/s19-native-diagnostic.service ]]; then
            for file in memory.current memory.peak memory.events; do
                if [[ -r "/sys/fs/cgroup$group/$file" ]]; then
                    printf '%s\n' "$file"
                    cat "/sys/fs/cgroup$group/$file"
                fi
            done
        fi
    } >> "$evidence/resources.log" 2>&1
    sleep 1
done
wait "$runner"
result=$?
set -e
if [[ -n "$watcher" ]]; then wait "$watcher"; fi
echo "$result" > "$evidence/runner-exit.txt"
sudo systemctl show "$unit" -p Result -p ExecMainCode -p ExecMainStatus -p MemoryPeak \
    > "$evidence/service-result.txt" || true
sudo journalctl --dmesg --since "$(cat "$evidence/started.txt")" --no-pager \
    | awk 'tolower($0) ~ /out of memory|oom.kill|killed process|s19-native/' \
    > "$evidence/oom-journal.txt" || true
tail -12 "$evidence/run.log"
cat "$evidence/service-result.txt"
