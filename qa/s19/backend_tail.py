"""Isolate the still-unobserved identities from the previous S19 recovery."""

import hashlib
import json
import sys
from pathlib import Path

from backend_campaign import read, write
from backend_residual import reconcile_residual

PREVIOUS_RUN = 48516518693


def prepare(manifest, receipts, report):
    if report != reconcile_residual(manifest, receipts, PREVIOUS_RUN, 1):
        raise ValueError("previous summary disagrees with its native receipts")
    missing = report["missing"]
    if not missing or len(missing) != len(set(missing)):
        raise ValueError("expected a nonempty set of unique residual identities")
    # Spread related native names across jobs and limit the loss of any one runner.
    workers = (len(missing) + 2) // 3
    groups = {f"tail-{i:02}": missing[i::workers] for i in range(workers)}
    return {
        **manifest,
        "groups": groups,
        "recovery": {
            "source_run": PREVIOUS_RUN,
            "source_counts": report["counts"],
            "source_quarantined": report["quarantined"],
            "selected": len(missing),
            "selected_sha256": hashlib.sha256(
                "".join(f"{identity}\n" for identity in missing).encode()
            ).hexdigest(),
        },
    }


if __name__ == "__main__":
    manifest, receipts, report, output = map(Path, sys.argv[1:])
    planned = prepare(read(manifest), receipts, read(report))
    write(output, planned)
    print(json.dumps(list(planned["groups"]), separators=(",", ":")))
