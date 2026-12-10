"""Plan the exact Plus S19 inventory and verify provider receipts."""
import argparse
import hashlib
import json
from pathlib import Path

from cost_partition_manifest import balance
from native_receipt import receipt
from reconcile_partition_receipts import reconcile

CHECKOUT = "736ed9195603bef530c46188cc1adb840a421f09"
BACKEND = "b988f744937609324e7c0956691d71a67ebd87cd"
INVENTORY_DIGEST = "3b64663c21a9a11fd34993ed68d08b5edfdda09b8b06c0f21d7b0b50df0ecd21"
CONTROLS = {
    "app.routers.evaluate.x__computation_failure_message__mutmut_1": "killed",
    "app.services.parsing.x__calculator_log__mutmut_1": "survived",
}


def read(path):
    return json.loads(path.read_text())


def write(path, data):
    path.write_text(json.dumps(data, sort_keys=True, indent=2) + "\n")


def make_plan(native, provenance):
    ids = sorted(native["mutants"])
    digest = hashlib.sha256(("\n".join(ids) + "\n").encode()).hexdigest()
    if len(ids) != 6414 or len(set(ids)) != 6414 or digest != INVENTORY_DIGEST:
        raise ValueError("native inventory mismatch on the pinned checkout")
    if (provenance["checkout"], provenance["backend_tree"]) != (CHECKOUT, BACKEND):
        raise ValueError("unexpected S19 checkout or backend tree")
    if any(row["raw_exit_code"] is not None for row in native["native_rows"]):
        raise ValueError("expected a fresh native inventory")

    # Distribute the remaining work, with at most twenty jobs active at a time.
    # Two separately uploaded controls are also part of the exact universe.
    result = balance(native, provenance, 40, 47.812384)
    groups = {f"pilot-{i}": [identity] for i, identity in enumerate(CONTROLS)}
    for i, part in enumerate(result.pop("partitions")):
        groups[f"batch-{i:02}"] = [identity for identity in part if identity not in CONTROLS]
    flattened = [identity for part in groups.values() for identity in part]
    if sorted(flattened) != ids or any(not part for part in groups.values()):
        raise ValueError("partitions do not exactly cover the native inventory")
    # Removing the pilot controls invalidates the original per-batch cost totals.
    result.pop("estimated_partition_seconds")
    result["groups"] = groups
    result["inventory_sha256"] = digest
    return result


def aggregate(manifest, artifacts, run, attempt, phase):
    pilot = phase == "pilot"
    expected = {name for name in manifest["groups"] if not pilot or name.startswith("pilot-")}
    records, blocked, missing_artifacts, incomplete = [], [], [], []
    for part in sorted(expected):
        folder = artifacts / f"s19-receipt-{run}-{attempt}-{part}"
        if not (folder / "receipt.json").is_file():
            missing_artifacts.append(part)
            continue
        if read(folder / "identity.json") != {
            **manifest["provenance"], "run": run, "attempt": attempt, "partition": part
        }:
            raise ValueError(f"provider evidence identity mismatch for {part}")
        native = read(folder / "native.json")
        assigned = manifest["groups"][part]
        actual = read(folder / "receipt.json")
        if actual != receipt(manifest, native, assigned):
            raise ValueError(f"receipt no longer matches native evidence for {part}")
        if any(row["raw_exit_code"] is not None and row["id"] not in assigned
               for row in native["native_rows"]):
            raise ValueError(f"native run selected outside its partition: {part}")
        records.append(actual)
        blocked.extend(actual["blocked"])
        if len(actual["results"]) + len(actual["blocked"]) < len(assigned):
            incomplete.append(part)

    result = reconcile(manifest, records)
    result["blocked"] = blocked
    result["missing_artifacts"] = missing_artifacts
    result["incomplete_partitions"] = incomplete
    result["accounted"] = result["observed"] + len(blocked)
    result["missing_without_native_observation"] = sorted(
        set(result["missing"]) - {row["id"] for row in blocked}
    )
    if pilot:
        statuses = {row["id"]: row["status"] for record in records for row in record["results"]}
        result["pilot_verified"] = statuses == CONTROLS and not missing_artifacts and not blocked
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    plan = sub.add_parser("plan")
    plan.add_argument("evidence", type=Path)
    plan.add_argument("output", type=Path)
    collect = sub.add_parser("aggregate")
    collect.add_argument("manifest", type=Path)
    collect.add_argument("artifacts", type=Path)
    collect.add_argument("output", type=Path)
    collect.add_argument("run", type=int)
    collect.add_argument("attempt", type=int, choices=[1])
    collect.add_argument("phase", choices=["pilot", "full"])
    args = parser.parse_args()
    if args.command == "plan":
        result = make_plan(read(args.evidence / "inventory.json"),
                           read(args.evidence / "provenance.json"))
        write(args.output, result)
        print(json.dumps([name for name in result["groups"] if name.startswith("batch-")]))
    else:
        result = aggregate(read(args.manifest), args.artifacts, args.run, args.attempt, args.phase)
        write(args.output, result)
        print({key: result[key] for key in ("expected", "observed", "accounted", "counts")})
        if args.phase == "pilot" and not result["pilot_verified"]:
            raise SystemExit("Pilot failed: full partitions will not execute")
        if args.phase == "full" and result["accounted"] != result["expected"]:
            raise SystemExit("Campaign incomplete: retain and reconcile the uploaded receipts")


if __name__ == "__main__":
    main()
