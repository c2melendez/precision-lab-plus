"""SCI-DEP-07: classify execution/evidence, never modify acceptance.

The current local contract requires exact checkout and attempt=1 for PASS.
This module distinguishes operational recovery from acceptance. A reviewed
retry or equivalent receipt remains REVIEW until local authority decides.
S25 must be fresh. Never convert an incomplete attempt into a PASS.
"""
import re

SHA=re.compile(r"[0-9a-f]{40}")
HEX=re.compile(r"[0-9a-f]{64}")
INFRA={"RUNNER_SHUTDOWN","PROVIDER_CANCELLATION","PROVIDER_OUTAGE"}


def classify(*,checkout,criterion,attempts,review=None,previous=None):
    if not SHA.fullmatch(checkout) or not criterion:
        raise ValueError("Invalid scope")
    if not isinstance(attempts,list):
        raise ValueError("Missing attempts")
    identities=set()
    for a in attempts:
        if type(a.get("run_id")) is not int or type(a.get("attempt")) is not int or a["attempt"]<1:
            raise ValueError("Invalid provider identity")
        key=(a["run_id"],a["attempt"])
        if key in identities:
            raise ValueError("Duplicate attempt")
        identities.add(key)
    def result(decision,reason):
        return {"decision":decision,"reason":reason,"criterion":criterion,
                "checkout":checkout,"acceptance":"REVIEW","certification_pass_count":0}
    if any(a.get("checkout")!=checkout for a in attempts):
        return result("REVIEW","Mixed checkout; separate evidence histories")
    if any(a.get("status")!="completed" for a in attempts):
        return result("WAIT","Active or incomplete attempt; do not duplicate")
    if criterion.upper() in ("S25","SECURITY"):
        return result("REVIEW" if attempts else "REFRESH","Fresh native security evidence required; never REUSE")
    if not attempts:
        if previous is None:
            return result("RUN","No observed attempt")
        equivalence=(previous.get("reviewed") is True and previous.get("executed") is True
                     and previous.get("local_authority") and previous.get("criterion")==criterion
                     and HEX.fullmatch(str(previous.get("input_fingerprint","")))
                     and previous.get("input_fingerprint")==previous.get("current_fingerprint")
                     and previous.get("acceptance_revision")
                     and previous.get("acceptance_revision")==previous.get("current_acceptance_revision")
                     and SHA.fullmatch(str(previous.get("checkout",""))))
        return result("REVIEW" if equivalence else "RUN",
                      "Equivalent reviewed receipt candidate; no transfer of PASS" if equivalence else "No authorized equivalent evidence")
    failures=[a for a in attempts if a.get("conclusion")!="success"]
    if not failures:
        if len(attempts)==1 and attempts[0]["attempt"]==1:
            return result("REVIEW","First attempt completed; contract and layer adjudication remain required")
        return result("REVIEW","Repeated green does not establish first-attempt acceptance")
    # A reviewer must bind the diagnosis to each failing provider run/job/attempt,
    # not just claim that a red result was an infrastructure issue.
    if not isinstance(review,dict) or not review.get("reviewer") or not review.get("local_authority"):
        return result("DIAGNOSE","Failure or cancellation requires reviewed diagnosis")
    by={(x.get("run_id"),x.get("attempt")):x for x in review.get("failures",[])}
    if len(by)!=len(review.get("failures",[])):
        return result("DIAGNOSE","Ambiguous diagnosis")
    for a in failures:
        d=by.get((a["run_id"],a["attempt"]),{})
        if not (d.get("cause") in INFRA and d.get("checkout")==checkout and d.get("logs_reviewed") is True
                and type(d.get("job_id")) is int and HEX.fullmatch(str(d.get("log_sha256","")))
                and d.get("no_product_failure_observed") is True):
            return result("DIAGNOSE","Unresolved product failure or unverified infrastructure cause")
    if any(a.get("conclusion")=="success" for a in attempts):
        return result("REVIEW","Recovered execution requires local acceptance review; original failure retained")
    return result("REFRESH","Reviewed infrastructure interruption; recover only missing scope, preserve attempts")
