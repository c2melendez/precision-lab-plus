"""Read-only adjudication of reviewed per-ID evidence.

Consumes existing batch_v2 report + independently reviewed acceptance
requirements and provider observations. Never writes continuity or a PASS.
The proposed decision must be accepted by the existing local authority.
"""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
from batch_v2 import report, ROOT

HEX = re.compile(r"[0-9a-f]{64}")
SHA = re.compile(r"[0-9a-f]{40}")
LAYERS = {"literal","domain","oracle","engine","http","ui","security","mutation","load","distributed","parity"}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def strict_json(text):
    """Reject ambiguous JSON at every depth, before any authority comparison."""
    def unique(pairs):
        result = {}
        for key, value in pairs:
            require(key not in result, "Duplicate JSON key: " + key)
            result[key] = value
        return result

    def reject_constant(value):
        raise ValueError("Non-standard JSON constant: " + value)

    return json.loads(text, object_pairs_hook=unique, parse_constant=reject_constant)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate_contract(root, contract, matrix, product, source_sha256):
    # Contract references are resolved to existing repository files. No inferred
    # mandatory layers, no authority from an observation report or test name.
    require(contract["matrix"] == matrix and contract["product"] == product,
            "Contract scope mismatch")
    require(bool(contract.get("authority")) and bool(contract.get("acceptance_revision")),
            "Missing local authority or revision")
    path = Path(contract["path"])
    require(not path.is_absolute() and ".." not in path.parts
            and path.parts[:2] == ("qa", "certification"), "Invalid authority path")
    absolute = (root / path).resolve()
    require(absolute.is_relative_to((root/"qa/certification").resolve())
            and absolute.is_file() and digest(absolute)==contract["sha256"],
            "Unverified acceptance contract")
    # An existing prose document's hash does not authorize caller-selected
    # scope or weakened requirements. Consume only an explicit machine-readable
    # acceptance specification stored by the local authority, with exact
    # field equality. This adapter never creates authority or a PASS ledger.
    require(absolute.suffix==".json","No explicit structured acceptance specification")
    try:
        declared=strict_json(absolute.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("Invalid structured acceptance specification") from exc
    required={"schema","matrix","product","ids","authority","acceptance_revision",
              "source_sha256","required_layers","required_gates"}
    require(isinstance(declared,dict) and set(declared)==required and
            declared.get("schema")=="scientific-acceptance-spec-v1",
            "Missing explicit acceptance scope")
    require(set(contract)==required|{"path","sha256"} and
            all(contract[k]==declared[k] for k in required),
            "Acceptance requirements differ from local specification")
    require(declared["source_sha256"]==source_sha256 and
            HEX.fullmatch(str(source_sha256)),"Acceptance/source mismatch")
    ids=declared["ids"]
    require(isinstance(ids,list) and bool(ids) and
            all(isinstance(v,str) and bool(v) for v in ids) and
            len(set(ids))==len(ids),"Invalid declared case scope")
    layers = contract["required_layers"]
    require(isinstance(layers,list) and len(layers)==len(set(layers)) and
            {"literal","domain","oracle"} <= set(layers) <= LAYERS,
            "Missing/invalid required layers")
    gates=contract["required_gates"]
    require(isinstance(gates,list) and len(gates)==len(set(gates)) and all(isinstance(g,str) and g for g in gates),
            "Invalid gate requirements")
    return set(layers),set(gates)


def provider_id(value):
    # GitHub's IDs are positive JSON integers, excluding bool and decimal.
    return type(value) is int and value > 0


def nonblank_string(value):
    return isinstance(value, str) and bool(value.strip())


def reviewed_receipt(receipt, live, expected_sha, product, revision):
    # Strict v1: no REUSE, retry, skipped or inferred evidence. The external
    # reviewer must establish logs, independent oracle, and execution.
    if not isinstance(receipt,dict):
        return False
    if not all(provider_id(receipt.get(key)) for key in ("run_id", "job_id", "artifact_id")):
        return False
    artifact_sha = receipt.get("artifact_sha256")
    if not (receipt.get("checkout_sha")==expected_sha and
            receipt.get("product")==product and receipt.get("acceptance_revision")==revision and
            receipt.get("logs_reviewed") is True and receipt.get("evidence_executed") is True and
            provider_id(receipt.get("run_attempt")) and receipt["run_attempt"]==1 and
            nonblank_string(receipt.get("reviewer")) and
            isinstance(artifact_sha, str) and HEX.fullmatch(artifact_sha)):
        return False
    runs=[r for r in live if r.get("id")==receipt.get("run_id") and r.get("run_attempt")==1]
    if len(runs)!=1:
        return False
    run=runs[0]
    if not (provider_id(run.get("id")) and provider_id(run.get("run_attempt")) and
            run.get("checkout_sha")==expected_sha and run.get("status")=="completed"
            and run.get("conclusion")=="success" and run.get("product")==product):
        return False
    jobs=[j for j in run.get("jobs",[]) if j.get("id")==receipt.get("job_id")]
    artifacts=[a for a in run.get("artifacts",[]) if a.get("id")==receipt.get("artifact_id")]
    if len(jobs)!=1 or len(artifacts)!=1:
        return False
    job,artifact=jobs[0],artifacts[0]
    if not provider_id(job.get("id")) or not provider_id(artifact.get("id")):
        return False
    steps=receipt.get("required_steps")
    if (not isinstance(steps,list) or not steps or
            not all(nonblank_string(name) for name in steps) or len(steps)!=len(set(steps))):
        return False
    actual=job.get("steps",[])
    # Count every matching step before testing its outcome. A successful
    # duplicate cannot mask a failed, skipped or unfinished required step.
    for name in steps:
        matches=[s for s in actual if s.get("name")==name]
        if (len(matches)!=1 or matches[0].get("status")!="completed"
                or matches[0].get("conclusion")!="success"):
            return False
    return (job.get("status")=="completed" and job.get("conclusion")=="success"
            and artifact.get("expired") is False
            and artifact.get("digest")==receipt["artifact_sha256"]
            and artifact.get("bytes_verified") is True)



def scope_matches(receipt, matrix, row, contract, kind, key):
    """Bind reviewed evidence to the actual acceptance unit, not just a run."""
    if not isinstance(receipt,dict):
        return False
    scope=receipt.get("scope")
    expected={"matrix":matrix, "id":row["id"],
              "source_sha256":row["source_sha256"],
              "fixture_row_sha256":row["fixture_row_sha256"],
              "contract_sha256":contract["sha256"],
              "kind":kind,"key":key}
    return scope == expected


def observation_witness(receipt, row, observation):
    if not isinstance(receipt,dict) or receipt.get("run_id")!=int(observation["run"]):
        return False
    if receipt.get("junit_sha256")!=observation["junit_sha256"]:
        return False
    witness=receipt.get("observed_test")
    if not isinstance(witness,dict):
        return False
    return any(witness=={"classname":t["classname"],"name":t["name"]}
               and t["status"]=="TEST_OK_OBSERVED" for t in row["tests"])

def adjudicate(root, observation, xml, reviews, live):
    require(observation.get("schema")=="certification-observation-v2","Unknown observation schema")
    product,matrix,sha=observation["product"],observation["matrix"],observation["sha"]
    require(product in ("lite","plus") and SHA.fullmatch(sha),"Invalid product/checkout")
    require(observation["certification_pass_count"]==0,"Observation cannot certify")
    # Reconstruct from actual JUnit and frozen sources instead of trusting counts.
    regenerated=report(root,xml,product,sha,observation["run"],observation["attempt"],
                       observation["test_exit_code"],matrix)
    require(regenerated==observation,"Observation/source/JUnit mismatch")
    by={}
    for review in reviews:
        key=review["id"]
        require(key not in by,"Duplicate review")
        by[key]=review
    require(set(by)<= {row["id"] for row in observation["rows"]},"Review outside source")
    results=[]
    for row in observation["rows"]:
        case=row["id"]
        missing=[]
        verified=[]
        gates=[]
        proposal="REVIEW"
        review=by.get(case)
        if row["observation"]=="FAIL_OBSERVED":
            proposal="FAIL"
            missing=["diagnose observed failure"]
        elif row["observation"]!="REVIEW_TEST_OK":
            missing=[row["observation"]]
        elif str(observation["attempt"])!="1" or observation["test_exit_code"]!=0:
            missing=["clean first-attempt evidence"]
        elif review is None:
            missing=["reviewed acceptance contract","literal/domain/oracle/channel evidence","required gate evidence"]
        else:
            require(review["source_sha256"]==row["source_sha256"] and
                    review["fixture_row_sha256"]==row["fixture_row_sha256"] and
                    review["junit_sha256"]==observation["junit_sha256"],"Review/source drift")
            contract=review["contract"]
            layers,required_gates=validate_contract(root,contract,matrix,product,row["source_sha256"])
            require(case in contract["ids"],"Case outside explicit contract scope")
            revision=contract["acceptance_revision"]
            for layer in sorted(layers):
                evidence=review.get("layers",{}).get(layer)
                ok=(reviewed_receipt(evidence,live,sha,product,revision) and
                    scope_matches(evidence,matrix,row,contract,"layer",layer))
                if ok and layer=="oracle":
                    ok=evidence.get("independent_oracle_reviewed") is True
                if ok:
                    # Bind at least one reviewed layer to the actual observation run.
                    if evidence.get("run_id")==int(observation["run"]):
                        if not observation_witness(evidence,row,observation):
                            ok=False
                if ok:
                    verified.append(layer)
                else:
                    missing.append("layer:"+layer)
            for gate in sorted(required_gates):
                evidence=review.get("gates",{}).get(gate)
                if (reviewed_receipt(evidence,live,sha,product,revision) and
                    scope_matches(evidence,matrix,row,contract,"gate",gate)):
                    gates.append(gate)
                else:
                    missing.append("gate:"+gate)
            origin=any(observation_witness(review["layers"][k],row,observation) for k in verified)
            if not origin:
                missing.append("reviewed origin of observation")
            # No proposal even scoped without a verified witness for this case.
            # Local authority, not a new ledger, owns the final decision.
            if verified and origin:
                proposal="PASS_PROPOSAL" if not missing else "PASS_SCOPED_PROPOSAL"
        results.append({"id":case,"observation":row["observation"],"proposed_status":proposal,
                        "verified_layers":verified,"verified_gates":gates,"missing":missing,
                        "certification":"REVIEW"})
    return {"schema":"adjudication-review-v1","product":product,"matrix":matrix,"sha":sha,
            "run":observation["run"],"counts":dict(Counter(r["proposed_status"] for r in results)),
            "certification_pass_count":0,"rows":results,
            "authority":"PROPOSALS_ONLY_EXISTING_LOCAL_ACCEPTANCE_REQUIRED"}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--observation",type=Path,required=True)
    p.add_argument("--xml",type=Path,required=True)
    p.add_argument("--reviews",type=Path)
    p.add_argument("--live",type=Path)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    read=lambda path:strict_json(path.read_text(encoding="utf-8")) if path else []
    result=adjudicate(ROOT,read(a.observation),a.xml,read(a.reviews),read(a.live))
    a.output.write_text(json.dumps(result,indent=2,sort_keys=True)+"\n")
    print(json.dumps(result["counts"],sort_keys=True))


if __name__=="__main__":
    main()
