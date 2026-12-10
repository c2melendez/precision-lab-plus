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


def recovery_plan(manifest, artifacts, source_run, source_artifacts):
    if (source_run["status"] != "completed"
            or source_run["run_attempt"] != 1
            or source_run["path"] != ".github/workflows/s19-backend-campaign.yml"
            or source_run["repository"]["full_name"] != "c2melendez/precision-lab-plus"):
        raise ValueError("recovery requires a completed first attempt of the Plus backend campaign")

    run = source_run["id"]
    published = source_artifacts["artifacts"]
    if len(published) != source_artifacts["total_count"]:
        raise ValueError("incomplete GitHub artifact listing")
    prefix = f"s19-receipt-{run}-1-"
    receipt_names = set()
    for item in published:
        name = item["name"]
        if not name.startswith("s19-receipt-"):
            continue
        origin = item["workflow_run"]
        if (origin["id"] != run or origin["head_sha"] != source_run["head_sha"]
                or not name.startswith(prefix) or name[len(prefix):] not in manifest["groups"]
                or name in receipt_names or item["expired"]):
            raise ValueError(f"unexpected, duplicate or expired campaign receipt: {name}")
        receipt_names.add(name)
    local_receipts = {path.parent.name for path in artifacts.glob("*/receipt.json")}
    if receipt_names != local_receipts:
        raise ValueError("downloaded receipts differ from the GitHub artifact listing")

    pilot = aggregate(manifest, artifacts, run, 1, "pilot")
    if not pilot["pilot_verified"]:
        raise ValueError("recovery requires both verified campaign controls")
    report = aggregate(manifest, artifacts, run, 1, "full")
    missing = set(report["missing_without_native_observation"])
    groups = {}
    for part, assigned in manifest["groups"].items():
        residual = [identity for identity in assigned if identity in missing]
        if residual:
            groups[part] = residual
    return {
        "source_run": run,
        "source_attempt": 1,
        "source_head": source_run["head_sha"],
        "fingerprint": manifest["fingerprint"],
        "provenance": manifest["provenance"],
        "inventory_sha256": manifest["inventory_sha256"],
        "verified_terminal": report["observed"],
        "quarantined": report["blocked"],
        "missing_artifacts": report["missing_artifacts"],
        "groups": groups,
        "scientific_acceptance": "NOT_ADJUDICATED",
    }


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
    recover = sub.add_parser("recovery-plan")
    recover.add_argument("manifest_dir", type=Path)
    recover.add_argument("artifacts", type=Path)
    recover.add_argument("source_run", type=Path)
    recover.add_argument("source_artifacts", type=Path)
    recover.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.command == "plan":
        result = make_plan(read(args.evidence / "inventory.json"),
                           read(args.evidence / "provenance.json"))
        write(args.output, result)
        print(json.dumps([name for name in result["groups"] if name.startswith("batch-")]))
    elif args.command == "aggregate":
        result = aggregate(read(args.manifest), args.artifacts, args.run, args.attempt, args.phase)
        write(args.output, result)
        print({key: result[key] for key in ("expected", "observed", "accounted", "counts")})
        if args.phase == "pilot" and not result["pilot_verified"]:
            raise SystemExit("Pilot failed: full partitions will not execute")
        if args.phase == "full" and result["accounted"] != result["expected"]:
            raise SystemExit("Campaign incomplete: retain and reconcile the uploaded receipts")
    else:
        root = args.manifest_dir
        manifest = read(root / "manifest.json")
        if manifest != make_plan(read(root / "inventory.json"), read(root / "provenance.json")):
            raise ValueError("campaign manifest does not match the pinned inventory and planner")
        result = recovery_plan(manifest, args.artifacts, read(args.source_run), read(args.source_artifacts))
        write(args.output, result)


if __name__ == "__main__":
    main()
