"""Exact retry of the missing parsing-01 partition. No PASS authority."""
import argparse
import json
import sys
from pathlib import Path
import subprocess

sys.path.insert(0, str(Path.cwd().parent / "qa/s19"))
from shard_mutmut import (identity, load_preflight, partition_members, require,
                          parse_results, export_results, TERMINAL)

def run(index, output, preflight_dir):
    require(index in (5,6,7,8,9,10,11,12,13,14,40,41,42,43,44,50,51,52,53,54), "Only the 40 unadjudicated historical names")
    require(not Path("mutants").exists(), "Fresh target checkout required")
    provenance = identity()
    require(provenance["checkout"] == "1bd4b924ce6ea1e8d62455cf589771de951c715f", "Wrong historical checkout")
    preflight, expected, plan = load_preflight(preflight_dir, provenance)
    require(preflight["inventory_sha256"] == "64d1d205db4f6093d3659884ad96645d69d0fed1dedac14a95bca759fac8384c", "Wrong frozen universe")
    partition_members(plan, expected)
    original = plan["parsing-01"]
    require(len(original) == 400, "Wrong missing partition size")
    names = original[index*2:(index+1)*2]
    require(len(set(names)) == 2, "Invalid exact subpartition")
    output.mkdir(parents=True, exist_ok=True)
    rc = subprocess.call(["timeout", "--signal=INT", "--kill-after=30s", "15m", "mutmut", "run", *names])
    (output/"mutmut-exit-code.txt").write_text(str(rc)+"\n")
    raw=export_results()
    (output/"mutmut-results-all.txt").write_text(raw+"\n")
    inventory=parse_results(raw)
    require(set(inventory)==set(expected), "Native inventory drift")
    own={k:inventory[k] for k in names}
    record={"schema":1,"authority":"RECOVERY_ONLY_NO_PASS","source_run":46608638195,
            "parent_shard":"parsing-01","index":index,"chunk_size":2,"identity":provenance,
            "preflight_inventory_sha256":preflight["inventory_sha256"],
            "patterns":names,"exit_code":rc,"inventory":inventory}
    (output/"recovery.json").write_text(json.dumps(record,sort_keys=True,indent=2)+"\n")
    require(all(v=="not checked" for k,v in inventory.items() if k not in own),"Out-of-subpartition execution")
    require(rc==0 and set(own.values())<=TERMINAL,"Incomplete subpartition, retain evidence")
    print("S19_RECOVERY "+json.dumps({"index":index,"count":len(own),"counts":{v:list(own.values()).count(v) for v in sorted(set(own.values()))}}))

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("index",type=int)
    p.add_argument("output",type=Path)
    p.add_argument("preflight",type=Path)
    args=p.parse_args()
    run(args.index,args.output,args.preflight)
