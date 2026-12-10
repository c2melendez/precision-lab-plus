"""Prepare and reconcile a bounded recovery of the frozen Plus backend campaign."""

import argparse
import hashlib
import json
from pathlib import Path

from backend_campaign import aggregate, make_plan, read, recovery_plan, write


def prepare(source, receipts, run, artifacts, size):
    manifest = read(source / "manifest.json")
    if manifest != make_plan(read(source / "inventory.json"), read(source / "provenance.json")):
        raise ValueError("source manifest differs from the pinned inventory and planner")
    residual = recovery_plan(manifest, receipts, run, artifacts)
    source_report = aggregate(manifest, receipts, run["id"], 1, "full")
    missing = [identity for group in residual["groups"].values() for identity in group]
    if sorted(missing) != source_report["missing_without_native_observation"]:
        raise ValueError("recovery groups differ from exact missing identities")

    groups = {}
    for parent, identities in sorted(residual["groups"].items()):
        for offset in range(0, len(identities), size):
            groups[f"{parent}-{offset // size:02}"] = identities[offset:offset + size]
    return {
        **manifest,
        "groups": groups,
        "recovery": {
            "source_run": run["id"],
            "source_head": run["head_sha"],
            "source_counts": source_report["counts"],
            "source_quarantined": source_report["blocked"],
            "selected": len(missing),
            "selected_sha256": hashlib.sha256(
                "".join(f"{identity}\n" for identity in sorted(missing)).encode()
            ).hexdigest(),
        },
    }


def reconcile_residual(manifest, artifacts, run, attempt):
    recovered = aggregate(manifest, artifacts, run, attempt, "full")
    source = manifest["recovery"]
    counts = {key: count + recovered["counts"][key] for key, count in source["source_counts"].items()}
    quarantined = source["source_quarantined"] + recovered["blocked"]
    previously_accounted = sum(source["source_counts"].values()) + len(source["source_quarantined"])
    accounted = previously_accounted + recovered["accounted"]
    if previously_accounted + source["selected"] != recovered["expected"] or accounted > recovered["expected"]:
        raise ValueError("source and recovery receipts do not describe the same universe")

    # The full inventory allows each worker to verify the checkout. Only the
    # assigned residual identities belong in the pending list for this run.
    selected = {identity for group in manifest["groups"].values() for identity in group}
    missing = sorted(selected.intersection(recovered["missing_without_native_observation"]))
    if len(missing) != recovered["expected"] - accounted:
        raise ValueError("reconciliation counts do not match the exact remaining identities")
    return {
        "source_run": source["source_run"],
        "recovery_run": run,
        "fingerprint": manifest["fingerprint"],
        "counts": counts,
        "expected": recovered["expected"],
        "terminal": sum(counts.values()),
        "new_terminal": recovered["observed"],
        "quarantined": quarantined,
        "missing": missing,
        "missing_artifacts": recovered["missing_artifacts"],
        "scientific_acceptance": "NOT_ADJUDICATED",
    }


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(dest="command", required=True)
    plan = commands.add_parser("prepare")
    plan.add_argument("source", type=Path)
    plan.add_argument("receipts", type=Path)
    plan.add_argument("run", type=Path)
    plan.add_argument("artifacts", type=Path)
    plan.add_argument("output", type=Path)
    plan.add_argument("size", type=int, choices=range(1, 401), metavar="1..400")
    reconcile = commands.add_parser("reconcile")
    reconcile.add_argument("manifest", type=Path)
    reconcile.add_argument("receipts", type=Path)
    reconcile.add_argument("run", type=int)
    reconcile.add_argument("attempt", type=int, choices=[1])
    reconcile.add_argument("output", type=Path)
    args = cli.parse_args()
    if args.command == "prepare":
        manifest = prepare(args.source, args.receipts, read(args.run), read(args.artifacts), args.size)
        write(args.output, manifest)
        print(json.dumps(list(manifest["groups"]), separators=(",", ":")))
    else:
        result = reconcile_residual(read(args.manifest), args.receipts, args.run, args.attempt)
        write(args.output, result)
        print({key: result[key] for key in ("expected", "terminal", "new_terminal", "counts")})
        if result["missing"]:
            raise SystemExit(f'{len(result["missing"])} identities lack observations')


if __name__ == "__main__":
    main()
