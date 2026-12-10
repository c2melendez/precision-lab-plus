"""Convert pinned Mutmut 3.8.0 native observations to candidate S19 receipts.

Code mapping is validated only for killed=1 and survived=0 by an isolated
fixture. Other exit codes must be reviewed against native Mutmut sources.
No observation means missing, not a passing or terminal mutation.
"""
import json
import sys
from pathlib import Path

VALIDATED = {1: "killed", 0: "survived"}


def receipt(manifest, native, allowed):
    fingerprint = manifest["fingerprint"]
    universe = set(manifest["mutants"])
    allowed = list(allowed)
    if not fingerprint or not universe or len(universe) != len(manifest["mutants"]):
        raise ValueError("invalid manifest")
    if not allowed or len(allowed) != len(set(allowed)) or not set(allowed) <= universe:
        raise ValueError("invalid exact partition")
    rows = native["native_rows"]
    identities = [r["id"] for r in rows]
    if len(identities) != len(set(identities)) or set(identities) != universe:
        raise ValueError("native inventory differs from frozen manifest")
    results = []
    for row in rows:
        if row["id"] not in allowed:
            continue
        code = row["raw_exit_code"]
        if code is None:
            continue
        if type(code) is not int or code not in VALIDATED:
            raise ValueError("unverified Mutmut native code for " + row["id"])
        if row.get("duration_seconds") is None:
            raise ValueError("terminal observation without duration for " + row["id"])
        results.append({"id": row["id"], "status": VALIDATED[code]})
    return {"fingerprint": fingerprint, "results": sorted(results, key=lambda x: x["id"]),
            "scientific_acceptance": "NOT_ADJUDICATED"}


def self_test():
    manifest = {"fingerprint": "synthetic", "mutants": ["a", "b"]}
    rows = {"native_rows": [
        {"id": "a", "raw_exit_code": 1, "duration_seconds": 0.01},
        {"id": "b", "raw_exit_code": None, "duration_seconds": None}]}
    assert receipt(manifest, rows, ["a"])["results"] == [{"id": "a", "status": "killed"}]
    assert receipt(manifest, rows, ["b"])["results"] == []
    completed = {"native_rows": [rows["native_rows"][0],
        {"id": "b", "raw_exit_code": 0, "duration_seconds": 0.02}]}
    assert receipt(manifest, completed, ["b"])["results"] == [{"id": "b", "status": "survived"}]
    broken = [
        (manifest, {"native_rows": [{"id": "a", "raw_exit_code": 2, "duration_seconds": 0.01}, completed["native_rows"][1]]}, ["a"]),
        (manifest, {"native_rows": [completed["native_rows"][0]]}, ["a"]),
        (manifest, {"native_rows": [completed["native_rows"][0], completed["native_rows"][0]]}, ["a"]),
        (manifest, completed, ["a", "a"]),
        (manifest, completed, ["c"]),
    ]
    for m, n, p in broken:
        try:
            receipt(m, n, p)
        except ValueError:
            continue
        raise AssertionError("invalid native receipt accepted")
    print("S19 native-receipt synthetic checks passed")


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]:
        self_test()
    else:
        manifest = json.loads(Path(sys.argv[1]).read_text())
        native = json.loads(Path(sys.argv[2]).read_text())
        selected = json.loads(Path(sys.argv[3]).read_text())
        print(json.dumps(receipt(manifest, native, selected), indent=2))
