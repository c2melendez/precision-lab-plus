"""DEP04: inspect original cumulative logs and bind current per-ID witnesses.
Reports reviewed evidence candidates, not an acceptance decision or REUSE.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
from historical_ler_scope import COHORT, require, checkout
from ler_archive_verify import get_bytes

SUITES={
    "lite":{"L":("tests/trigonometryEvL01to14.audit.test.ts",6),
            "E":("tests/logExpEvE01to14.audit.test.ts",6),
            "R":("tests/radicalsEvR01to14.audit.test.ts",6),
            "M":("tests/logExpEvM01to13.audit.test.ts",7),
            "T":("tests/logExpEvT01to12.audit.test.ts",8)},
    "plus":{"L":("tests/test_log_matrix_ev_l01_l14.py",5),
            "E":("tests/test_log_exp_matrix_ev_e01_l14.py",6),
            "R":("tests/test_radical_matrix_ev_r01_l14.py",6),
            "M":("tests/test_log_exp_matrix_ev_m01_l13.py",6),
            "T":("tests/test_log_exp_matrix_ev_t01_l12.py",7)}}
ANSI=re.compile(r"\x1b\[[0-9;]*m")

def sha(raw):
    return hashlib.sha256(raw).hexdigest()

def inspect_log(raw, expected, suite, count, product):
    lines=ANSI.sub("",raw.decode("utf-8")).splitlines()
    hits=[lines[i+1].split()[-1] for i,line in enumerate(lines[:-1])
          if "git log -1 --format=%H" in line and lines[i+1].split()]
    require(hits==[expected],"historical checkout log mismatch")
    guards=[]
    for line in lines:
        if '"checkout_sha"' not in line or '"skip"' not in line:
            continue
        try:
            data=json.loads(line[line.index("{"):])
        except (ValueError,TypeError):
            continue
        if isinstance(data,dict) and data.get("checkout_sha")==expected:
            guards.append(data)
    require(len(guards)==1 and guards[0].get("skip")=="false"
            and guards[0].get("evidence_run_id")=="","historical guard did not execute fresh")
    if product=="lite":
        pattern=r"\s✓\s+"+re.escape(suite)+r"\s+\((\d+) tests\)"
        names=[line for line in lines if re.search(pattern,line)]
        require(len(names)==1 and int(re.search(pattern,names[0]).group(1))==count,
                "historical Lite suite count mismatch")
    else:
        pattern=r"\s"+re.escape(suite)+r"::(\S+)\s+PASSED\s+\["
        names=[m.group(1) for line in lines if (m:=re.search(pattern,line))]
        require(len(names)==len(set(names))==count,"historical Plus suite count mismatch")
        require(not any(re.search(r"\s"+re.escape(suite)+r"::.*\s(?:FAILED|SKIPPED|XFAIL|XPASS|ERROR)\b",s)
                        for s in lines),"nonpositive historical suite result")
    return {"log_sha256":sha(raw),"historical_suite":suite,"historical_suite_test_count":count,
            "historical_suite_test_names":names if product=="plus" else [],
            "exact_checkout_log":True,"fresh_guard":True}

def historical_receipt(repo,product,group,fetch=get_bytes):
    refs=[r for r in group["local_runs"] if r["gate"]=="cumulative"]
    require(len(refs)==1 and refs[0]["provider_metadata_verified"] is True,
            "missing verified cumulative reference")
    rid=refs[0]["run_id"]
    page=json.loads(fetch(repo,f"actions/runs/{rid}/attempts/1/jobs?per_page=100"))
    require(page["total_count"]==len(page["jobs"]),"incomplete job inventory")
    name="cumulative" if product=="lite" else "backend"
    step="Unit and parity regression" if product=="lite" else "Backend regression"
    jobs=[j for j in page["jobs"] if j["name"]==name]
    require(len(jobs)==1,"missing native cumulative job")
    job=jobs[0]
    require(job["status"]=="completed" and job["conclusion"]=="success","native job not successful")
    for required in ("Run actions/checkout@v4","Reuse only verified evidence for this checkout",step):
        steps=[s for s in job["steps"] if s["name"]==required]
        require(len(steps)==1 and steps[0]["status"]=="completed" and steps[0]["conclusion"]=="success",
                "required historical step not executed")
    family=group["ids"][0].split("-")[1]
    suite,count=SUITES[product][family]
    inspected=inspect_log(fetch(repo,f"actions/jobs/{job['id']}/logs"),
                          group["historical_technical_sha"],suite,count,product)
    return {"run_id":rid,"job_id":job["id"],"required_step":step,**inspected}

def witness(row,group,observed,target,product):
    family=row["id"].split("-")[1]
    suite=SUITES[product][family][0]
    path=target/(suite if product=="lite" else "backend/"+suite)
    require(path.is_file() and path.resolve().is_relative_to(target.resolve()),"missing current native suite")
    names=[]
    for t in observed.get("tests",[]):
        if t.get("status")!="TEST_OK_OBSERVED":
            continue
        klass=t["classname"]
        leaf=t["name"].rsplit(" > ",1)[-1]
        # Scope uses the reconstructed native manifest, not name substring alone.
        expected=suite.rsplit("/",1)[-1].removesuffix(".py")
        if product=="lite":
            require(klass.endswith(suite),"foreign current suite")
        else:
            require(klass.split(".")[-1]==expected,"foreign current suite")
        names.append({k:t[k] for k in ("classname","name","status","channel","layer","evidence_role")})
    require(len(names)>0 and len({(t["classname"],t["name"]) for t in names})==len(names),
            "missing or duplicate current positive witness")
    return {"id":row["id"],"source_sha256":observed["source_sha256"],
            "fixture_row_sha256":observed["fixture_row_sha256"],"historical_record_sha256":group["record_sha256"],
            "current_suite_path":path.relative_to(target).as_posix(),"current_suite_sha256":sha(path.read_bytes()),
            "current_tests":names,"historical_gate_run":group["cumulative_receipt"]["run_id"],
            "historical_gate_job":group["cumulative_receipt"]["job_id"],
            "status":"CURRENT_NATIVE_WITNESS_AND_HISTORICAL_CUMULATIVE_REVIEW",
            "missing":["explicit current structured acceptance specification","independent oracle and domain review",
                       "required current channel and applicable gate receipts","local authority decision"],
            "certification":"REVIEW"}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("historical","archive","target","output"):
        p.add_argument("--"+name,type=Path,required=True)
    a=p.parse_args()
    history=json.loads(a.historical.read_text())
    archive=json.loads(a.archive.read_text())
    target=a.target.resolve()
    repo=history["repository"]
    product=repo.rsplit("-",1)[-1]
    require(product in SUITES and repo=="c2melendez/precision-lab-"+product
            and archive["repository"]==repo and history["current_checkout"]==archive["checkout"]==checkout(target)
            and history["current_run"]==archive["run"]
            and history["current_artifact_sha256"]==archive["artifact_sha256"]
            and history["authority"]=="HISTORICAL_REFERENCE_ONLY_NO_PASS_NO_REUSE"
            and archive["archive_bytes_verified"] is True and archive["reconstructed"] is True
            and history["certification_pass_count"]==archive["certification_pass_count"]==0,"evidence origin mismatch")
    require(len(history["groups"])==len(COHORT) and len(history["rows"])==67,"historical cohort mismatch")
    groups={}
    for group in history["groups"]:
        group["cumulative_receipt"]=historical_receipt(repo,product,group)
        for id_ in group["ids"]:
            require(id_ not in groups,"duplicate historical group")
            groups[id_]=group
    observed={r["id"]:r for r in archive["per_id"]}
    require(len(observed)==len(archive["per_id"])==540 and len(groups)==67,"current source mismatch")
    rows=[]
    for row in history["rows"]:
        id_=row["id"]
        o=observed[id_]
        group=groups[id_]
        require(o["observation"]=="REVIEW_TEST_OK" and row["current_observation"]==o["observation"]
                and row["fixture_row_sha256"]==o["fixture_row_sha256"]
                and row["record_sha256"]==group["record_sha256"],"current/historical witness mismatch")
        rows.append(witness(row,group,o,target,product))
    require(len({r["id"] for r in rows})==67,"duplicate result")
    result={"schema":"sci-historical-layer-review-v1","authority":"RECEIPT_REVIEW_ONLY_NO_PASS_NO_REUSE",
            "repository":repo,"current_checkout":archive["checkout"],"current_run":archive["run"],
            "current_job":archive["job"],"current_artifact":archive["artifact"],
            "current_artifact_sha256":archive["artifact_sha256"],"junit_sha256":archive["junit_sha256"],
            "historical_cumulative_raw_logs_verified":len(history["groups"]),
            "native_positive_witness_ids":len(rows),"historical_other_gate_logs_reviewed":0,
            "structured_acceptance_authority":"MISSING","certification_pass_count":0,
            "groups":history["groups"],"rows":rows}
    a.output.write_text(json.dumps(result,sort_keys=True,indent=2)+"\n")
    print(json.dumps({k:v for k,v in result.items() if k not in ("groups","rows")},sort_keys=True))

if __name__=="__main__":
    main()
