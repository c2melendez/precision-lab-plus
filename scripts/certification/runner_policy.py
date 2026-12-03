"""Dispatch decisions, not certification decisions.
A completed workflow is a review candidate, never a PASS. S25 remains fresh.
No writes or network access here; the caller obtains fresh provider observations.
"""
import json
import sys


def resolve_gate(state, gate):
    record = state["gates"].get(gate)
    if not record:
        raise ValueError("Unknown gate: " + gate)
    policy = record.get("dispatch_policy")
    if state["repository"].endswith("-plus") and gate == "security" and policy is None:
        raise ValueError("Combined security dispatch requires explicit local authority")
    if policy is not None:
        if (policy.get("status") != "ALLOWED" or not isinstance(policy.get("authority"), str)
                or not policy["authority"].strip()):
            raise ValueError("Gate dispatch blocked: " + str(policy.get("reason", "authority absent")))
    return record["workflow"]


def decide_exact_runs(runs, sha, reason=""):
    """Conservative exact-event guard. No cross-SHA REUSE is claimed here."""
    matches = [r for r in runs if r.get("headSha") == sha and
               r.get("event") in ("push", "workflow_dispatch")]
    active = [r for r in matches if r.get("status") != "completed"]
    if active:
        return "WAIT_EXISTING", min(active, key=lambda r: r["createdAt"])["databaseId"]
    if not matches:
        return "RUN", None
    latest = max(matches, key=lambda r: (r["createdAt"], r["databaseId"]))
    if reason.strip():
        # Explicit exception/revalidation request; not an acceptance decision.
        return "RUN", None
    if latest.get("conclusion") in ("failure", "timed_out", "action_required"):
        return "DIAGNOSE", latest["databaseId"]
    return "REVIEW", latest["databaseId"]


if __name__ == "__main__":
    command = sys.argv[1]
    if command == "resolve":
        with open("qa/certification/continuity.json") as stream:
            print(resolve_gate(json.load(stream), sys.argv[2]))
    elif command == "decide":
        with open(sys.argv[2]) as stream:
            decision, origin = decide_exact_runs(json.load(stream), sys.argv[3], sys.argv[4])
        print(decision, origin or "")
    else:
        raise SystemExit("Unknown command")
