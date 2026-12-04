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
        if policy.get("status") != "ALLOWED" or not policy.get("authority"):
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



def correlate_dispatch(runs, sha, token):
    """Find the exact request, not another workflow at the same revision."""
    if not token or not isinstance(runs, list):
        raise ValueError("Invalid dispatch observations")
    matches = [r for r in runs if r.get("displayTitle") == token]
    if not matches:
        return None
    if len(matches) != 1:
        raise ValueError("Ambiguous dispatch token; do not attribute a run")
    run = matches[0]
    if run.get("headSha") != sha or run.get("event") != "workflow_dispatch":
        raise ValueError("Dispatch token has unexpected revision or event")
    rid = run.get("databaseId")
    if type(rid) is not int or rid <= 0:
        raise ValueError("Invalid provider run ID")
    return rid

if __name__ == "__main__":
    command = sys.argv[1]
    if command == "resolve":
        with open("qa/certification/continuity.json") as stream:
            print(resolve_gate(json.load(stream), sys.argv[2]))
    elif command == "decide":
        with open(sys.argv[2]) as stream:
            decision, origin = decide_exact_runs(json.load(stream), sys.argv[3], sys.argv[4])
        print(decision, origin or "")
    elif command == "correlate":
        with open(sys.argv[2]) as stream:
            origin = correlate_dispatch(json.load(stream), sys.argv[3], sys.argv[4])
        print(origin or "")
    else:
        raise SystemExit("Unknown command")
