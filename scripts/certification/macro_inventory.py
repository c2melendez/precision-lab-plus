"""Read-only SCI source census and STEM-08 projection. No acceptance authority."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
from ci_guard import GitHub

ROOT=Path(__file__).resolve().parents[2]
SOURCES=ROOT/"qa/certification/legacy_sources"
EXPECTED={"AS229":229,"AS114":114,"IN309":309,"IN625":625,"TR324":324,"LER":540,"MV153":153,"EDCX":638,"GR519":519}
# These are examples in the source's recording template, not exercise rows.
# Pin the source line, exact ID, and blank-checkbox marker; do not deduplicate
# genuine exercise rows silently. Frozen source hashes are checked first.
TEMPLATES={"IN625":{919:"EN-EX-01",920:"EN-TC-01",921:"EN-RE-01"},
           "GR519":{749:"GA-01",750:"GP-01",751:"SR-01"}}
ID=re.compile(r"[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)*-\d+")
HEX=re.compile(r"[0-9a-f]{64}")
SHA=re.compile(r"[0-9a-f]{40}")
PACE_BLOB="abf3d1284f5c9cde6c86c3b264d0291cce6cb8fa"
PACE_COMMIT="ae4df88d5017e101a597bbe612e1c0e1454fc4f8"
PAIRS={"lite":(47056828035,47056827911,"626c5767dee58fb7f343a99503f07703e0814642"),
       "plus":(47056838708,47056838573,"c6df5860063f74e2d24498169e3ba461dca55a70")}

def require(ok,message):
    if not ok: raise ValueError(message)

def sha(data): return hashlib.sha256(data).hexdigest()

def canonical(data): return json.dumps(data,sort_keys=True,ensure_ascii=False,separators=(",",":")).encode()

def source_rows(key,raw):
    rows=[]; examples=[]; seen=set()
    for number,line in enumerate(raw.decode("utf-8-sig").splitlines(),1):
        if not line.lstrip().startswith("|"): continue
        cells=line.split("|")
        token=cells[1].strip().strip(chr(96))
        if not ID.fullmatch(token): continue
        if number in TEMPLATES.get(key,{}):
            require(token==TEMPLATES[key][number] and line.count("☐")==2 and token in seen,
                    "Unexpected recording template: "+key+":"+str(number))
            examples.append({"id":token,"line":number,"row_sha256":sha(line.encode())})
            continue
        require(token not in seen,"Duplicate scientific ID: "+key+":"+token)
        seen.add(token)
        rows.append({"id":token,"line":number,"row_sha256":sha(line.encode())})
    require(len(rows)==EXPECTED[key],"Frozen source row count changed: "+key)
    require(len(examples)==len(TEMPLATES.get(key,{})),"Missing recording example: "+key)
    return rows,examples

def inventory(directory=SOURCES):
    manifest=json.loads((directory/"MANIFEST.json").read_text(encoding="utf-8"))
    require(len(manifest)==len(EXPECTED) and {x["key"] for x in manifest}==set(EXPECTED),"Nine distinct sources required")
    matrices={}
    for m in manifest:
        key=m["key"]; name=m["canonical_gz"]
        require(Path(name).name==name and name.endswith(".md.gz"),"Invalid source path")
        gz=(directory/name).read_bytes()
        raw=gzip.decompress(gz)
        require(len(raw)==m["bytes_raw"] and len(gz)==m["bytes_gz"] and sha(raw)==m["sha256_raw"],"Source integrity failure "+key)
        rows,examples=source_rows(key,raw)
        matrices[key]={"source":name,"source_sha256":sha(raw),"rows":rows,"recording_examples":examples}
    cohort=[{"matrix":k,"id":r["id"],"row_sha256":r["row_sha256"],"source_sha256":m["source_sha256"]}
            for k,m in sorted(matrices.items()) for r in m["rows"]]
    return {"schema":"sci-frozen-source-census-v1","matrices":matrices,"cohort_sha256":sha(canonical(cohort)),
            "source_case_count":len(cohort),"template_rows":sum(len(m["recording_examples"]) for m in matrices.values()),
            "source_id_table_rows":sum(len(m["rows"])+len(m["recording_examples"]) for m in matrices.values()),
            "contractual_denominator":None,"contractual_pass_count":None,"global_percentage":None,
            "global_status":"UNKNOWN","authority":"SOURCE_INVENTORY_ONLY_NO_PASS"}

def elapsed(step):
    a=datetime.fromisoformat(step["started_at"].replace("Z","+00:00"))
    b=datetime.fromisoformat(step["completed_at"].replace("Z","+00:00"))
    require(b>=a,"Invalid provider timing")
    return (b-a).total_seconds()

def one_step(job,name):
    match=[s for s in job["steps"] if s["name"]==name]
    require(len(match)==1,"Missing/ambiguous phase: "+name)
    return match[0]

def ci_pair(producer,consumer,origin_id,consumer_id,checkout,receipt_origin=None):
    """Operational measurement only. No inference of causal savings."""
    names=("Install dependencies","Typecheck","Unit and parity tests","Production build")
    other=("Install dependencies","Typecheck","Unit and parity regression","Production build")
    p=[one_step(producer,n) for n in names]; c=[one_step(consumer,n) for n in other]
    guard=one_step(consumer,"Check exact CI frontend core receipt")
    require(producer["conclusion"]==consumer["conclusion"]==guard["conclusion"]=="success","Unsuccessful measurement jobs")
    require(all(s["conclusion"]=="success" for s in p),"Producer incomplete")
    statuses={s["conclusion"] for s in c}
    require(statuses in ({"success"},{"skipped"}),"Mixed consumer phase outcomes")
    reused=statuses=={"skipped"}
    require(not reused or receipt_origin==origin_id,"Skipped phases without reviewed receipt origin")
    return {"checkout":checkout,"producer_run":origin_id,"consumer_run":consumer_id,
            "producer_job":producer["id"],"consumer_job":consumer["id"],
            "producer_core_seconds":sum(elapsed(s) for s in p),
            "consumer_core_seconds":sum(elapsed(s) for s in c if s["conclusion"]=="success"),
            "guard_seconds":elapsed(guard),"duplicate_phases_executed":0 if reused else 4,
            "phases_omitted_with_receipt":4 if reused else 0,
            "decision":"REUSE_CORE" if reused else "RUN_CORE",
            "active_development_hours":None,"causal_savings_seconds":None,"scientific_pass_delta":None}

def capture_ci(api,product):
    producer,consumer,checkout=PAIRS[product]
    expected_head={"lite":"4eb1e1c0a15e7db5ae821f4c913e0d952103557f",
                   "plus":"1532f8e3aff6a9faf3886ad3caf06dfd3bdd17b9"}[product]
    for rid in (producer,consumer):
        r=api.get(f"/actions/runs/{rid}")
        require(r["head_sha"]==expected_head and r["event"]=="pull_request" and r["run_attempt"]==1
                and r["status"]=="completed" and r["conclusion"]=="success","Provider identity mismatch")
    # Actual checkout verified from the merge commit in the earlier reviewed log.
    # Verify that its first/second parents refer to a genuine PR merge.
    commit=api.get(f"/git/commits/{checkout}")
    require(len(commit["parents"])==2 and commit["parents"][1]["sha"]==expected_head,"Wrong merge checkout")
    def job(rid,name):
        matches=[j for j in api.jobs(rid,1) if j["name"]==name]
        require(len(matches)==1,"Ambiguous provider job")
        return matches[0]
    # Lite receipt origin was independently reviewed in job 144082182875 log.
    return ci_pair(job(producer,"frontend"),job(consumer,"cumulative" if product=="lite" else "frontend"),
                   producer,consumer,checkout,producer if product=="lite" else None)

def pace_input(census, projections):
    """Adapter for the existing coordinator. Accept explicit reviewed paired
    ledger projections only; do not derive acceptance from JUnit or counts."""
    known={(k,r["id"]) for k,m in census["matrices"].items() for r in m["rows"]}
    windows=[]
    for w in projections:
        require(w.get("source_kind")=="REVIEWED_LOCAL_LEDGER" and w.get("reviewed") is True,
                "Not a reviewed ledger projection")
        require(w["scope"] in census["matrices"],"Unreconciled macro applicability; use authorized matrix scope")
        matrix=w["scope"]
        ids={i for k,i in known if k==matrix}
        require(w["denominator"]==len(ids) and w["cohort_sha256"]==sha(canonical(census["matrices"][matrix])),
                "Scope/cohort mismatch")
        require(set(w["accepted_before"])<=ids and set(w["accepted_after"])<=ids,"Foreign IDs")
        require(w["criterion"] in ("PASS","PASS_SCOPED") and w.get("contractual_scope_reviewed") is True,
                "Missing contractual criterion/scope review")
        windows.append({k:v for k,v in w.items() if k not in ("reviewed","contractual_scope_reviewed")})
    return {"windows":windows}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--product",choices=("lite","plus"),required=True)
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--pace-script",type=Path,required=True)
    p.add_argument("--reviewed-projections",type=Path)
    a=p.parse_args()
    census=inventory()
    a.output.mkdir(parents=True,exist_ok=True)
    projection=pace_input(census,json.loads(a.reviewed_projections.read_text()) if a.reviewed_projections else [])
    source=a.pace_script.read_bytes()
    git_blob=hashlib.sha1(b"blob "+str(len(source)).encode()+b"\0"+source).hexdigest()
    require(git_blob==PACE_BLOB,"Coordinator pace.py blob mismatch")
    pin=a.output/"pace-input.json";pin.write_text(json.dumps(projection,indent=2)+"\n")
    pace=json.loads(subprocess.check_output(["python3",str(a.pace_script),str(pin)],text=True))
    operational=capture_ci(GitHub(os.environ["GITHUB_REPOSITORY"],os.environ["GITHUB_TOKEN"]),a.product)
    result={"product":a.product,"observed_at":datetime.now(timezone.utc).isoformat(),
            "checkout":subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip(),
            "inventory":census,"operational_ci":operational,"pace":pace,
            "pace_coordinator_commit":PACE_COMMIT,"pace_blob":PACE_BLOB,
            "reviewed_windows":len(projection["windows"]),
            "macro_decision":"MEASURE_MISSING_CONTRACTUAL_PROJECTION"}
    (a.output/"macro-observation.json").write_text(json.dumps(result,indent=2,ensure_ascii=False)+"\n")
    print(json.dumps({"source_cases":census["source_case_count"],"recording_examples":census["template_rows"],
                      "cohort_sha256":census["cohort_sha256"],"matrix_counts":{k:len(v["rows"]) for k,v in census["matrices"].items()},
                      "operational_ci":operational,"pace":pace,"reviewed_windows":result["reviewed_windows"],
                      "contractual_denominator":None,"global_percentage":None},sort_keys=True))

if __name__=="__main__": main()
