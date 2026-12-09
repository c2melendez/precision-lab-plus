"""Candidate planner. Input inventory must be independently exported by Mutmut."""
import hashlib
import json
import sys
from pathlib import Path

def plan(identities, provenance, size):
    if size < 1 or not identities or len(set(identities)) != len(identities):
        raise ValueError("invalid inventory or partition size")
    if any(not isinstance(i, str) or not i or any(c in i for c in "*?[]") for i in identities):
        raise ValueError("invalid exact identity")
    required = {"checkout", "config_sha256", "environment_sha256", "mutmut_version"}
    if not required <= provenance.keys() or any(not provenance[k] for k in required):
        raise ValueError("missing provenance")
    if provenance["mutmut_version"] != "3.8.0":
        raise ValueError("unexpected mutmut version")
    ids = sorted(identities)
    canonical = json.dumps({"mutants": ids, "provenance": provenance},
                           sort_keys=True, separators=(",", ":")).encode()
    fingerprint = hashlib.sha256(canonical).hexdigest()
    return {"fingerprint": fingerprint, "provenance": provenance, "mutants": ids,
            "partitions": [ids[i:i+size] for i in range(0, len(ids), size)]}

if __name__ == "__main__":
    source = json.loads(Path(sys.argv[1]).read_text())
    print(json.dumps(plan(source["mutants"], source["provenance"], int(sys.argv[2])), indent=2))
