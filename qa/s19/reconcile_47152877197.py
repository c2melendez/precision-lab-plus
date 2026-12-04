"""Review-only union of source run 47152877197 and exact recovery 47282555778.
Verify ZIPs against provider SHA256 metadata before supplying them here.
This is a diagnostic tool, not a gate or acceptance ledger.
"""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile

SOURCE = 47152877197
RECOVERY = "47282555778"
RESIDUAL = "47285398133"
CHUNK4 = "47290835002"
FINAL20 = "47298826964"
FINAL_PARENTS = [(47285398133,2,144881030976,10),(47285398133,3,144881031013,15),(47290835002,1,144899334662,85),(47285398133,5,144881031004,105)]
FAILED_PARENTS = {0: 144871497147, 5: 144871497236}
TARGET = "e8c13e1b424a2ca25df9db8ef26b658c6be79636"
DIGEST = "1892f0276b7f970fd5cc0e3a9ba58bd1e98356b20bf8d707d4ab72a4348e3dc5"
TERMINAL = {"killed", "survived", "no tests", "timeout", "caught by type check"}
STATUSES = TERMINAL | {"not checked", "skipped", "suspicious", "check was interrupted by user", "segfault"}

def require(ok, message):
    if not ok:
        raise ValueError(message)

def unique(pairs):
    out = {}
    for k, v in pairs:
        require(k not in out, "duplicate JSON key: "+k)
        out[k] = v
    return out

def read(path, member):
    with ZipFile(path) as z:
        require(z.testzip() is None, "bad ZIP CRC")
        names = [n for n in z.namelist() if n.rsplit("/",1)[-1] == member]
        require(len(names) == 1, "missing/duplicate "+member)
        return json.loads(z.read(names[0]), object_pairs_hook=unique)

def reconcile(pf, prior, recovery, residual=(), chunk4=(), final20=()):
    identity, plan = pf["identity"], pf["partitions"]
    require(pf["acceptance"] == "PREFLIGHT_ONLY" and identity["checkout"] == TARGET and identity["mutmut"] == "3.8.0" and identity["python"] == "3.12.16", "wrong preflight identity")
    names = [k for group in plan.values() for k in group]
    universe = set(names)
    require(len(plan) == 26 and len(names) == len(universe) == pf["total"] == 7769, "partition coverage")
    require(hashlib.sha256("\n".join(sorted(universe)).encode()).hexdigest() == pf["inventory_sha256"] == DIGEST, "inventory digest")
    missing = plan["parsing-01"]
    require(len(missing) == 400, "missing geometry")
    by = {r["shard"]: r for r in prior}
    require(len(prior) == len(by) == 25 and set(by) == set(plan)-{"parsing-01"}, "original receipt coverage")
    combined = {}
    def inspect(row, selected):
        require(row["identity"] == identity and row["preflight_inventory_sha256"] == DIGEST and row["patterns"] == selected, "receipt identity/filter drift")
        inv = row["inventory"]
        require(set(inv) == universe and set(inv.values()) <= STATUSES, "receipt inventory/status drift")
        require(not set(selected) & combined.keys(), "overlap")
        require(all(v == "not checked" for k,v in inv.items() if k not in selected), "out-of-scope execution")
        require(row["exit_code"] == 0 and all(inv[k] in TERMINAL for k in selected), "incomplete receipt")
        combined.update({k: inv[k] for k in selected})
    for name, row in by.items():
        require(row["schema"] == 2, "prior schema")
        inspect(row, plan[name])
    indices = set()
    for row in recovery:
        require(row["schema"] == 1 and row["authority"] == "RECOVERY_ONLY_NO_PASS" and row["source_run"] == SOURCE and row["source_job"] == 144777750247 and row["parent_shard"] == "parsing-01" and row["recovery_run"] == RECOVERY and row["recovery_attempt"] == "1", "wrong recovery provenance")
        i = row["index"]
        require(type(i) is int and 0 <= i < 20 and i not in indices, "invalid/duplicate recovery index")
        inspect(row, missing[20*i:20*(i+1)])
        indices.add(i)
    residual_indices = set()
    for row in residual:
        require(row["schema"] == 1 and row["authority"] == "RECOVERY_ONLY_NO_PASS" and row["source_run"] == SOURCE and row["source_job"] == 144777750247 and row["parent_shard"] == "parsing-01" and row["recovery_run"] == RESIDUAL and row["recovery_attempt"] == "1", "wrong residual provenance")
        i = row["index"]
        require(type(i) is int and 0 <= i < 8 and i not in residual_indices, "invalid/duplicate residual index")
        parent = (0, 5)[i // 4]
        require(parent not in indices and row["parent_recovery_run"] == int(RECOVERY) and row["parent_recovery_index"] == parent and row["parent_recovery_failed_job"] == FAILED_PARENTS[parent], "residual parent mismatch or overlap")
        offset = 20*parent + 5*(i % 4)
        inspect(row, missing[offset:offset+5])
        residual_indices.add(i)
    chunk4_indices = set()
    for row in chunk4:
        require(row["schema"] == 1 and row["authority"] == "RECOVERY_ONLY_NO_PASS" and row["source_run"] == SOURCE and row["source_job"] == 144777750247 and row["parent_shard"] == "parsing-01" and row["recovery_run"] == CHUNK4 and row["recovery_attempt"] == "1", "wrong chunk4 provenance")
        i = row["index"]
        require(type(i) is int and 0 <= i < 4 and i not in chunk4_indices, "invalid/duplicate chunk4 index")
        require(4 not in indices and row["parent_recovery_run"] == int(RECOVERY) and row["parent_recovery_index"] == 4 and row["parent_recovery_failed_job"] == 144871497232, "chunk4 parent mismatch or overlap")
        offset = 80 + 5*i
        inspect(row, missing[offset:offset+5])
        chunk4_indices.add(i)
    final_indices = set()
    for row in final20:
        require(row["schema"] == 1 and row["authority"] == "RECOVERY_ONLY_NO_PASS" and row["source_run"] == SOURCE and row["source_job"] == 144777750247 and row["parent_shard"] == "parsing-01" and row["recovery_run"] == FINAL20 and row["recovery_attempt"] == "1", "wrong final20 provenance")
        i = row["index"]
        require(type(i) is int and 0 <= i < 20 and i not in final_indices, "invalid/duplicate final20 index")
        run,parent,job,offset = FINAL_PARENTS[i//5]
        offset += i % 5
        require(row["parent_recovery_run"] == run and row["parent_recovery_index"] == parent and row["parent_recovery_failed_job"] == job and row["original_offset"] == offset, "wrong final20 parent/offset")
        require(parent not in (residual_indices if run == int(RESIDUAL) else chunk4_indices), "final20 parent already recovered")
        inspect(row, missing[offset:offset+1])
        final_indices.add(i)
    remaining = sorted(universe-combined.keys())
    require(set(remaining) == set(missing)-combined.keys(), "unexpected uncovered names")
    return {"authority":"REVIEW_REQUIRED_NO_PASS","source_run":SOURCE,"recovery_run":RECOVERY,"identity":identity,"inventory_sha256":DIGEST,"total":7769,"observed":len(combined),"counts":dict(Counter(combined.values())),"completed_indices":sorted(indices),"residual_run":RESIDUAL,"residual_indices":sorted(residual_indices),"chunk4_run":CHUNK4,"chunk4_indices":sorted(chunk4_indices),"final20_run":FINAL20,"final20_indices":sorted(final_indices),"remaining_names":remaining,"status":"EXECUTION_COMPLETE_NOT_ACCEPTANCE" if not remaining else "RECOVERY_INCOMPLETE_NO_PASS","mutants":combined}

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--preflight", type=Path, required=True)
    p.add_argument("--prior", type=Path, nargs=25, required=True)
    p.add_argument("--recovery", type=Path, nargs="*", default=[])
    p.add_argument("--residual", type=Path, nargs="*", default=[])
    p.add_argument("--chunk4", type=Path, nargs="*", default=[])
    p.add_argument("--final20", type=Path, nargs="*", default=[])
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    result = reconcile(read(a.preflight,"preflight.json"),[read(f,"shard.json") for f in a.prior],[read(f,"recovery.json") for f in a.recovery],[read(f,"recovery.json") for f in a.residual],[read(f,"recovery.json") for f in a.chunk4],[read(f,"recovery.json") for f in a.final20])
    a.output.write_text(json.dumps(result,sort_keys=True,indent=2)+"\n")
    print(json.dumps({k:v for k,v in result.items() if k not in {"mutants","remaining_names"}},sort_keys=True))
if __name__ == "__main__":
    main()
