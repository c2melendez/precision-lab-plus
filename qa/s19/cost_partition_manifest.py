"""Candidate cost-balanced planner; no scientific acceptance implied."""
import heapq
import math
from partition_manifest import plan


def balance(native, provenance, workers, fallback_seconds):
    if type(workers) is not int or workers < 1:
        raise ValueError("invalid worker count")
    if isinstance(fallback_seconds, bool) or not isinstance(fallback_seconds, (int, float)) or not math.isfinite(fallback_seconds) or fallback_seconds <= 0:
        raise ValueError("invalid fallback")
    manifest = plan(native["mutants"], provenance, 1)
    rows = native["native_rows"]
    ids = [r["id"] for r in rows]
    if len(ids) != len(set(ids)) or set(ids) != set(manifest["mutants"]):
        raise ValueError("inventory mismatch")
    costs = {}
    unknown = []
    for row in rows:
        cost = row.get("duration_seconds")
        if cost is None or cost == 0:
            cost = row.get("estimated_seconds")
        if cost is None or cost == 0:
            unknown.append(row["id"])
            cost = fallback_seconds
        if isinstance(cost, bool) or not isinstance(cost, (int, float)) or not math.isfinite(cost) or cost <= 0:
            raise ValueError("invalid estimated cost")
        costs[row["id"]] = cost
    count = min(workers, len(ids))
    queue = [(0.0, i) for i in range(count)]
    heapq.heapify(queue)
    partitions = [[] for _ in range(count)]
    for identity in sorted(ids, key=lambda i: (-costs[i], i)):
        total, index = heapq.heappop(queue)
        partitions[index].append(identity)
        heapq.heappush(queue, (total + costs[identity], index))
    manifest["partitions"] = partitions
    manifest["estimated_partition_seconds"] = [sum(costs[i] for i in p) for p in partitions]
    manifest["unknown_cost_ids"] = sorted(unknown)
    manifest["fallback_seconds"] = fallback_seconds
    manifest["scientific_acceptance"] = "NOT_ADJUDICATED"
    return manifest


if __name__ == "__main__":
    import json
    import sys
    from pathlib import Path
    native = json.loads(Path(sys.argv[1]).read_text())
    provenance = json.loads(Path(sys.argv[2]).read_text())
    print(json.dumps(balance(native, provenance, int(sys.argv[3]), float(sys.argv[4])), indent=2))
