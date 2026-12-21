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


ORACLE_REFERENCE_FIELDS = {"reference","source","version","independent_of_engine",
                           "domain","channel","conditions","branches","limits","negatives"}
ORACLE_BRANCH_FIELDS = {"declared","covered","unseen"}
ORACLE_UNSEEN_FIELDS = {"branch","reason"}


def oracle_reference(receipt, channel, producer=()):
    """Validate an independent symbolic reference, never the engine as its oracle.

    Covers source, domain, channel, conditions, declared branches with covered
    and explicitly unseen variants, limits and negatives. ``channel`` None
    means the contract does not declare one (legacy v1); the reference still
    must name its channel. ``producer`` lists generator identities (workflow,
    job, engine keys) that cannot serve as their own oracle.
    """
    if not isinstance(receipt, dict) or receipt.get("independent_oracle_reviewed") is not True:
        return False
    ref = receipt.get("oracle_reference")
    if not isinstance(ref, dict) or set(ref) != ORACLE_REFERENCE_FIELDS:
        return False
    if ref["independent_of_engine"] is not True:
        return False
    for field in ("reference","source","version","domain","channel"):
        if not concrete(ref[field]):
            return False
    if channel is not None and ref["channel"] != channel:
        return False
    identity = ref["reference"].strip().lower()
    if any(concrete(item) and identity == item.strip().lower() for item in producer):
        return False
    for field in ("conditions","limits","negatives"):
        if not distinct_strings(ref[field]):
            return False
    branches = ref["branches"]
    if not isinstance(branches, dict) or set(branches) != ORACLE_BRANCH_FIELDS:
        return False
    declared, covered, unseen = branches["declared"], branches["covered"], branches["unseen"]
    if not distinct_strings(declared):
        return False
    if (not isinstance(covered, list) or not isinstance(unseen, list)
            or any(not concrete(branch) for branch in covered)
            or len(covered) != len(set(covered))
            or not set(covered) <= set(declared)):
        return False
    accounted = set(covered)
    for item in unseen:
        if (not isinstance(item, dict) or set(item) != ORACLE_UNSEEN_FIELDS
                or not concrete(item["branch"]) or not concrete(item["reason"])
                or item["branch"] not in declared or item["branch"] in accounted):
            return False
        accounted.add(item["branch"])
    # Completeness: every declared branch is exercised or explicitly justified.
    return accounted == set(declared)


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

# Candidate v2 reader: explicit per-ID/channel/domain obligations.  The existing
# local authority must supply the specification; this reader never activates one.
SCOPED_SCHEMA = "scientific-acceptance-spec-v2"
OBLIGATION_FIELDS = {"kind","key","channel","domain","workflow","job","steps","receipt_type"}


def concrete(value):
    return nonblank_string(value) and not any(c in value for c in "*?\n\r") and value.strip() == value


def distinct_strings(values):
    return (isinstance(values,list) and bool(values) and
            all(concrete(v) for v in values) and len(values)==len(set(values)))


def validate_scoped_contract(root, contract, matrix, product, source_sha256):
    required={"schema","matrix","product","source_sha256","authority","acceptance_revision","cases"}
    require(isinstance(contract,dict) and set(contract)==required|{"path","sha256"},
            "Invalid scoped specification fields")
    require(contract["schema"]==SCOPED_SCHEMA and contract["matrix"]==matrix
            and contract["product"]==product and contract["source_sha256"]==source_sha256
            and isinstance(source_sha256,str) and HEX.fullmatch(source_sha256)
            and concrete(contract["authority"]) and concrete(contract["acceptance_revision"]),
            "Scoped authority/source mismatch")
    path=Path(contract["path"])
    require(not path.is_absolute() and ".." not in path.parts
            and path.parts[:2]==("qa","certification") and path.suffix==".json",
            "Invalid scoped authority path")
    file=(root/path).resolve()
    require(file.is_relative_to((root/"qa/certification").resolve()) and file.is_file()
            and digest(file)==contract["sha256"],"Unverified scoped authority")
    declared=strict_json(file.read_text(encoding="utf-8"))
    require(isinstance(declared,dict) and set(declared)==required
            and all(declared[k]==contract[k] for k in required),
            "Scoped requirements differ from local specification")
    cases=declared["cases"]
    require(isinstance(cases,dict) and bool(cases),"Missing explicit case requirements")
    for case,scope in cases.items():
        require(concrete(case) and isinstance(scope,dict)
                and set(scope)=={"fixture_row_sha256","obligations"}
                and isinstance(scope["fixture_row_sha256"],str)
                and HEX.fullmatch(scope["fixture_row_sha256"]),"Invalid case scope")
        obs=scope["obligations"]
        require(isinstance(obs,dict) and bool(obs),"Empty case obligations")
        layers=set()
        identities=set()
        for oid,req in obs.items():
            require(concrete(oid) and isinstance(req,dict) and set(req)==OBLIGATION_FIELDS
                    and all(concrete(req[k]) for k in OBLIGATION_FIELDS-{"steps"})
                    and distinct_strings(req["steps"]),"Invalid scoped obligation")
            require(req["kind"] in ("layer","gate")
                    and (req["kind"]!="layer" or req["key"] in LAYERS)
                    and re.fullmatch(r"\.github/workflows/[A-Za-z0-9_.-]+\.ya?ml",req["workflow"])
                    and req["receipt_type"] in ("artifact","native_job_log")
                    and (req["receipt_type"]!="native_job_log" or req["kind"]=="gate"),
                    "Invalid scoped receipt requirements")
            identity=tuple(req[k] for k in ("kind","key","channel","domain","workflow","job"))
            require(identity not in identities,"Duplicate scoped obligation")
            identities.add(identity)
            if req["kind"]=="layer":
                layers.add(req["key"])
        require({"literal","domain","oracle"}<=layers and bool(layers & {"engine","http","ui"}),
                "Missing mathematical obligations")
    return cases


def scoped_provider(receipt, live, sha, product, revision, req):
    if not isinstance(receipt,dict) or not all(provider_id(receipt.get(k)) for k in ("run_id","job_id","run_attempt")):
        return None
    if not (receipt["run_attempt"]==1 and receipt.get("checkout_sha")==sha
            and receipt.get("product")==product and receipt.get("acceptance_revision")==revision
            and receipt.get("logs_reviewed") is True and receipt.get("evidence_executed") is True
            and nonblank_string(receipt.get("reviewer"))
            and receipt.get("workflow_path")==req["workflow"] and receipt.get("job_name")==req["job"]
            and receipt.get("required_steps")==req["steps"]
            and receipt.get("receipt_type")==req["receipt_type"]):
        return None
    runs=[r for r in live if r.get("id")==receipt["run_id"] and r.get("run_attempt")==1]
    if len(runs)!=1:
        return None
    run=runs[0]
    if not (provider_id(run.get("id")) and provider_id(run.get("run_attempt"))
            and run.get("checkout_sha")==sha and run.get("product")==product
            and run.get("workflow_path")==req["workflow"]
            and run.get("status")=="completed" and run.get("conclusion")=="success"):
        return None
    jobs=[j for j in run.get("jobs",[]) if j.get("id")==receipt["job_id"]]
    if len(jobs)!=1:
        return None
    job=jobs[0]
    if not (provider_id(job.get("id")) and job.get("name")==req["job"]
            and job.get("status")=="completed" and job.get("conclusion")=="success"):
        return None
    for name in req["steps"]:
        matches=[s for s in job.get("steps",[]) if s.get("name")==name]
        if len(matches)!=1 or matches[0].get("status")!="completed" or matches[0].get("conclusion")!="success":
            return None
    return run,job


def native_log_digest(raw, sha, guard_required, cache):
    # Pure verification is shared across a batch; never cache an acceptance
    # decision or provider flags. Raw log text is input, not persisted output.
    key=(raw,sha,guard_required)
    if key in cache:
        return cache[key]
    lines=re.sub(r"\x1b\[[0-9;]*m","",raw).splitlines()
    checkouts=[lines[i+1].split()[-1] for i,line in enumerate(lines[:-1])
               if "git log -1 --format=%H" in line and lines[i+1].split()]
    guards=[]
    for line in lines:
        if '"checkout_sha"' not in line or '"skip"' not in line:
            continue
        try:
            record=strict_json(line[line.index("{"):])
        except (ValueError,TypeError):
            if sha in line:
                cache[key]=None
                return None
            continue
        if isinstance(record,dict) and record.get("checkout_sha")==sha:
            guards.append(record)
    ok=(checkouts==[sha] and (not guard_required or len(guards)==1)
        and all(g.get("skip")=="false" and g.get("evidence_run_id")=="" for g in guards)
        and len(guards)<=1)
    result=hashlib.sha256(raw.encode("utf-8")).hexdigest() if ok else None
    cache[key]=result
    return result


def scoped_receipt(receipt, live, sha, product, revision, req, log_cache):
    provider=scoped_provider(receipt,live,sha,product,revision,req)
    if provider is None:
        return False
    run,job=provider
    if req["receipt_type"]=="artifact":
        if not reviewed_receipt(receipt,live,sha,product,revision):
            return False
        artifact=next(a for a in run["artifacts"] if a["id"]==receipt["artifact_id"])
        # Run-level artifacts must be attributed to the reviewed producer job.
        return (provider_id(artifact.get("source_job_id"))
                and artifact["source_job_id"]==receipt["job_id"])
    # A native log is allowed only for a gate explicitly designated as such by
    # local authority. No fallback when an artifact is required or unavailable.
    if req["kind"]!="gate" or {"artifact_id","artifact_sha256"} & set(receipt):
        return False
    raw=job.get("native_log")
    digest_=receipt.get("log_sha256")
    if not (nonblank_string(raw) and isinstance(digest_,str) and HEX.fullmatch(digest_)
            and job.get("log_bytes_verified") is True and job.get("log_execution_verified") is True
            and job.get("log_sha256")==digest_):
        return False
    return native_log_digest(raw,sha,"Reuse only verified evidence for this checkout" in req["steps"],log_cache)==digest_


def scoped_witness(receipt, row, observation, req):
    if not observation_witness(receipt,row,observation):
        return False
    witness=receipt["observed_test"]
    return any(witness=={"classname":t["classname"],"name":t["name"]}
               and t.get("status")=="TEST_OK_OBSERVED" and t.get("channel")==req["channel"]
               and t.get("layer")==req["key"] for t in row["tests"])


def scoped_row(root, row, observation, review, live, contract_cache, log_cache):
    matrix,product,sha=observation["matrix"],observation["product"],observation["sha"]
    contract=review["contract"]
    try:
        require(review.get("source_sha256")==row["source_sha256"]
                and review.get("fixture_row_sha256")==row["fixture_row_sha256"]
                and review.get("junit_sha256")==observation["junit_sha256"],"Review/source drift")
        key=(contract["path"],contract["sha256"])
        if key not in contract_cache:
            cases=validate_scoped_contract(root,contract,matrix,product,row["source_sha256"])
            source_rows={r["id"]:r["fixture_row_sha256"] for r in observation["rows"]}
            require(all(source_rows.get(case)==scope["fixture_row_sha256"]
                        for case,scope in cases.items()),"Scoped contract outside frozen observation")
            contract_cache[key]=(contract,cases)
        declared,cases=contract_cache[key]
        require(contract==declared,"Conflicting contract in batch")
        scope=cases.get(row["id"])
        require(scope is not None,"Case outside explicit scoped contract")
        evidence=review.get("scoped_evidence",{})
        require(isinstance(evidence,dict) and set(evidence)<=set(scope["obligations"]),
                "Evidence outside declared obligations")
    except (ValueError,KeyError,TypeError,OSError,UnicodeError) as exc:
        return {"id":row["id"],"observation":row["observation"],"proposed_status":"REVIEW",
                "verified_layers":[],"verified_gates":[],"verified_obligations":[],
                "missing":["scoped authority: "+str(exc)],"certification":"REVIEW"}
    verified=[]; missing=[]; layers=set(); gates=set(); origin=False
    for oid,req in sorted(scope["obligations"].items()):
        receipt=evidence.get(oid)
        expected={"matrix":matrix,"id":row["id"],"source_sha256":row["source_sha256"],
                  "fixture_row_sha256":row["fixture_row_sha256"],"contract_sha256":contract["sha256"],
                  "obligation_id":oid,"kind":req["kind"],"key":req["key"],
                  "channel":req["channel"],"domain":req["domain"]}
        ok=(isinstance(receipt,dict) and receipt.get("scope")==expected
            and scoped_receipt(receipt,live,sha,product,contract["acceptance_revision"],req,log_cache))
        if ok and req["kind"]=="layer":
            if req["key"]=="oracle":
                ok=oracle_reference(receipt,req["channel"],(req["workflow"],req["job"]))
            if ok and receipt.get("run_id")==int(observation["run"]):
                ok=scoped_witness(receipt,row,observation,req)
                origin=origin or ok
        if ok:
            verified.append(oid)
            (layers if req["kind"]=="layer" else gates).add(req["key"])
        else:
            missing.append("obligation:"+oid)
    if not origin:
        missing.append("reviewed scoped origin of observation")
    proposal=("PASS_PROPOSAL" if not missing else "PASS_SCOPED_PROPOSAL") if origin and verified else "REVIEW"
    return {"id":row["id"],"observation":row["observation"],"proposed_status":proposal,
            "verified_layers":sorted(layers),"verified_gates":sorted(gates),
            "verified_obligations":verified,"missing":missing,"certification":"REVIEW"}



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
    scoped_contract_cache={}
    scoped_log_cache={}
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
            contract=review["contract"]
            if isinstance(contract,dict) and contract.get("schema")==SCOPED_SCHEMA:
                results.append(scoped_row(root,row,observation,review,live,scoped_contract_cache,scoped_log_cache))
                continue
            require(review["source_sha256"]==row["source_sha256"] and
                    review["fixture_row_sha256"]==row["fixture_row_sha256"] and
                    review["junit_sha256"]==observation["junit_sha256"],"Review/source drift")
            layers,required_gates=validate_contract(root,contract,matrix,product,row["source_sha256"])
            require(case in contract["ids"],"Case outside explicit contract scope")
            revision=contract["acceptance_revision"]
            for layer in sorted(layers):
                evidence=review.get("layers",{}).get(layer)
                ok=(reviewed_receipt(evidence,live,sha,product,revision) and
                    scope_matches(evidence,matrix,row,contract,"layer",layer))
                if ok and layer=="oracle":
                    ok=oracle_reference(evidence,None,(evidence.get("workflow_path"),evidence.get("job_name")))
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
