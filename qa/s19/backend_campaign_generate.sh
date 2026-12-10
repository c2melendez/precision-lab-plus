#!/usr/bin/env bash
set -euo pipefail

checkout_dir=$1
tool_dir=$2
output=$3
cd "$checkout_dir/backend"
if [ -e mutants ]; then
    exit 1
fi
set +e
mutmut run s19_inventory_probe_nonexistent_identity > "$output/inventory.log" 2>&1
status=$?
set -e
if [ "$status" -ne 1 ] || ! grep -Fxq "AssertionError: Filtered for specific mutants, but nothing matches" "$output/inventory.log"; then
    tail -60 "$output/inventory.log"
    exit 1
fi
python "$tool_dir/export_native_inventory.py" mutants > "$output/inventory.json"
