"""S19 candidate receipt reconciler; not an acceptance gate."""
import json
import sys
from pathlib import Path

TERMINAL = {"killed", "survived", "no_tests", "timeout", "suspicious", "skipped"}

def reconcile(manifest, receipts):
    fingerprint = manifest["fingerprint"]
    expected = manifest["mutants"]
    if not fingerprint or not expected or len(expected) != len(set(expected)):
        raise ValueError("invalid manifest")
    universe = set(expected)
    observed = {}
    for receipt in receipts:
        if receipt["fingerprint"] != fingerprint:
            raise ValueError("incompatible fingerprint")
        for row in receipt["results"]:
            identity, status = row["id"], row["status"]
            if identity not in universe or identity in observed:
                raise ValueError("foreign or duplicate mutant: " + identity)
            if status not in TERMINAL:
                raise ValueError("nonterminal or unknown status: " + status)
            observed[identity] = status
    missing = sorted(universe - observed.keys())
    counts = {status: sum(v == status for v in observed.values())
              for status in sorted(TERMINAL)}
    return {"fingerprint": fingerprint, "expected": len(expected),
            "observed": len(observed), "missing": missing,
            "counts": counts, "complete": not missing,
            "scientific_acceptance": "NOT_ADJUDICATED"}

def self_test():
    m = {"fingerprint": "fixture", "mutants": ["a", "b"]}
    a = {"fingerprint": "fixture", "results": [{"id": "a", "status": "killed"}]}
    b = {"fingerprint": "fixture", "results": [{"id": "b", "status": "timeout"}]}
    assert reconcile(m, [a])["missing"] == ["b"]
    assert reconcile(m, [a, b])["complete"]
    assert reconcile(m, [a, b])["counts"]["timeout"] == 1
    for bad in [a, {"fingerprint": "other", "results": []},
                {"fingerprint": "fixture", "results": [{"id": "c", "status": "killed"}]},
                {"fingerprint": "fixture", "results": [{"id": "b", "status": "pending"}]}]:
        try:
            reconcile(m, [a, bad])
        except ValueError:
            continue
        raise AssertionError("invalid receipt accepted")
    print("S19 synthetic reconciliation checks passed")

if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]:
        self_test()
    else:
        manifest = json.loads(Path(sys.argv[1]).read_text())
        receipts = [json.loads(Path(p).read_text()) for p in sys.argv[2:]]
        result = reconcile(manifest, receipts)
        print(json.dumps(result, indent=2))
        sys.exit(0 if result["complete"] else 2)
