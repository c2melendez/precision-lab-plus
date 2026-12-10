#!/usr/bin/env bash
set -euo pipefail

receipt_dir=$1
tool_dir=$2
manifest=$3
mapfile -t selected < "$receipt_dir/selected.txt"
test "${#selected[@]}" -eq 1
test "${selected[0]}" = app.services.parsing.x__expand_sqrt_tokens__mutmut_15

# Keep the campaign's native selector and wall-clock ceiling. Store metadata
# inside the service as soon as Mutmut returns, independently of runner cleanup.
set +e
timeout --signal=TERM --kill-after=20s 85m mutmut run --max-children 4 "${selected[@]}" 2>&1 | tee "$receipt_dir/mutmut.log"
status=${PIPESTATUS[0]}
set -e
echo "$status" > "$receipt_dir/exit-code.txt"
python "$tool_dir/export_native_inventory.py" mutants > "$receipt_dir/native.json"
python "$tool_dir/persist_receipt.py" "$manifest" "$receipt_dir/native.json" \
  "$receipt_dir/selected.json" "$receipt_dir/receipt.json"
exit "$status"
