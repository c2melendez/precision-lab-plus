"""Fail-closed focused S19 receipt. Never infer killed from absence."""
import argparse
from collections import Counter
from fnmatch import fnmatchcase
import hashlib
import json
from pathlib import Path
from shard_mutmut import identity, parse_results, require, TERMINAL, load_preflight

def validate(inventory, patterns, rc, expected_names):
    require(set(inventory) == set(expected_names), "incomplete or foreign inventory")
    require(bool(patterns) and len(set(patterns)) == len(patterns), "invalid selectors")
    selected = {n for n in inventory if any(fnmatchcase(n,p) for p in patterns)}
    require(all(any(fnmatchcase(n,p) for n in inventory) for p in patterns), "unmatched selector")
    require(all(v == "not checked" for n,v in inventory.items() if n not in selected), "outside focus")
    require(rc == 0 and all(inventory[n] in TERMINAL for n in selected), "incomplete focus")
    return {"authority":"REVIEW_ONLY_NO_PASS", "selected":len(selected), "total":len(inventory),
            "inventory_sha256":hashlib.sha256("\n".join(sorted(inventory)).encode()).hexdigest(),
            "patterns":patterns,"counts":dict(Counter(inventory[n] for n in selected)),
            "inventory":inventory}

def main():
    p=argparse.ArgumentParser()
    p.add_argument("results",type=Path)
    p.add_argument("patterns",type=Path)
    p.add_argument("exit_code",type=int)
    p.add_argument("output",type=Path)
    p.add_argument("preflight",type=Path)
    a=p.parse_args()
    provenance=identity()
    pf,expected,_=load_preflight(a.preflight,provenance)
    result=validate(parse_results(a.results.read_text()),a.patterns.read_text().splitlines(),a.exit_code,expected)
    result["identity"]=provenance
    require(result["inventory_sha256"] == pf["inventory_sha256"], "preflight digest drift")
    a.output.write_text(json.dumps(result,sort_keys=True)+"\n")
if __name__=="__main__":
    main()
