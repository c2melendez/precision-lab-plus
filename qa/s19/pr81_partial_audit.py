"""Audit actual PR81 segment ZIPs, including partial terminal native results.

Interrupted results are separately classified as review-only; never an accepted
score or a replacement for the original cancelled S19 gate.
"""
import collections
import hashlib
import io
import json
import os
import re
import subprocess
import zipfile
from pathlib import Path

REPO = "c2melendez/precision-lab-plus"
RUN = 47587611531
HEAD = "5b8962f50f047e4b9eb01bf4e87ee02af27e11c3"
CHECKOUT = "b7c979524733e9c1677503c2768972b3dcb50cb7"
DIGEST = "a9b7e451dcfd5516901da75d821777200681d634d35eb9515f8ad338f4e39042"
TERMINAL = {"killed","survived","no tests","timeout","caught by type check"}
STATUSES = TERMINAL | {"not checked","skipped","suspicious","check was interrupted by user","segfault"}
EXPECTED_PARTIAL = {"segment-003","segment-017","segment-018","segment-019","segment-020","segment-028"}

def need(ok,msg):
    if not ok: raise ValueError(msg)

def api(path):
    return subprocess.check_output(["gh","api",f"repos/{REPO}/actions/{path}"])

def get(path):
    return json.loads(api(path))

def sha(data):
    return hashlib.sha256(data).hexdigest()

def native(raw):
    rows={}
    for line in raw.decode().splitlines():
        if not line.strip(): continue
        match=re.fullmatch(r"\s*(\S+): ([a-z ]+)\s*",line)
        need(match is not None,"unexpected native line: "+repr(line))
        k,v=match.groups()
        need(k not in rows and v in STATUSES,"duplicate or invalid native status")
        rows[k]=v
    return rows

def archive(a):
    need(a["workflow_run"]["id"]==RUN and a["workflow_run"]["head_sha"]==HEAD and not a["expired"],"artifact provenance drift")
    raw=api(f'artifacts/{a["id"]}/zip')
    need(a["digest"]=="sha256:"+sha(raw) and len(raw)<32*1024*1024,"provider digest mismatch")
    z=zipfile.ZipFile(io.BytesIO(raw))
    files=[x for x in z.infolist() if not x.is_dir()]
    need(len(files)==len({x.filename for x in files}) and sum(x.file_size for x in files)<64*1024*1024 and z.testzip() is None,"ZIP integrity")
    return {x.filename:z.read(x) for x in files}

def one(data,suffix):
    hits=[v for k,v in data.items() if k==suffix or k.endswith("/"+suffix)]
    need(len(hits)==1,"missing/ambiguous "+suffix)
    return hits[0]

def j(data,suffix):
    return json.loads(one(data,suffix))

def main():
    need(os.environ["GITHUB_REPOSITORY"]==REPO and os.environ["GITHUB_RUN_ATTEMPT"]=="1","run identity")
    run=get(f"runs/{RUN}")
    need(run["head_sha"]==HEAD and run["run_attempt"]==1 and run["status"]=="completed" and run["conclusion"]=="failure","parent drift")
    p=get(f"runs/{RUN}/attempts/1/jobs?per_page=100")
    need(p["total_count"]==len(p["jobs"]),"incomplete jobs")
    jobs={x["name"]:x for x in p["jobs"]}
    need(len(jobs)==len(p["jobs"]),"duplicate jobs")
    p=get(f"runs/{RUN}/artifacts?per_page=100")
    need(p["total_count"]==len(p["artifacts"]),"incomplete artifacts")
    arts={a["name"]:a for a in p["artifacts"]}
    need(len(arts)==len(p["artifacts"]),"duplicate artifacts")
    z=archive(arts["sci-pr81-segment-plan"])
    ctx=j(z,"context.json"); pf=j(z,"preflight/preflight.json"); plan=j(z,"segments.json")
    inv=native(one(z,"preflight/mutmut-results-all.txt"))
    need(ctx["identity"]==pf["identity"] and ctx["identity"]["checkout"]==CHECKOUT and ctx["identity"]["mutmut"]=="3.8.0" and ctx["identity"]["python"]=="3.12.16","identity drift")
    actual_digest=sha("\n".join(sorted(inv)).encode())
    print("SCI_PR81_INVENTORY_CHECK "+json.dumps({"context":ctx["inventory_sha256"],"preflight":pf["inventory_sha256"],"expected":DIGEST,"actual":actual_digest,"total":len(inv)}),flush=True)
    need(ctx["inventory_sha256"]==pf["inventory_sha256"]==DIGEST==actual_digest and len(inv)==6302,"inventory drift")
    need(ctx["run"]==str(RUN) and ctx["attempt"]==1 and ctx["limit"]==8589934592 and ctx["floor"]==2097152 and ctx["max_children"]==1,"policy drift")
    flat=[k for v in plan.values() for k in v]
    need(len(plan)==35 and len(flat)==len(set(flat))==len(inv) and set(flat)==set(inv),"plan overlap/gap")
    witness=pf["witness"]
    need(pf["status"]=="killed" and inv[witness]=="killed" and all(v=="not checked" for k,v in inv.items() if k!=witness),"preflight state drift")
    need(jobs["prepare"]["conclusion"]=="success","prepare failure")
    completed={}; partial={}; missing=[]; sources=[]
    for name,selected in sorted(plan.items()):
        job=jobs[f"segment ({name})"]
        a=arts["sci-pr81-native-"+name]
        z=archive(a)
        row=j(z,"receipt.json")
        fresh=j(z,"preflight/preflight.json")
        before=native(one(z,"preflight/mutmut-results-all.txt"))
        post=native(z["mutmut-results-all.txt"])
        need(fresh==pf and before==inv,"fresh preflight mismatch "+name)
        need(row["identity"]==ctx["identity"] and row["inventory_sha256"]==DIGEST and row["run"]==str(RUN) and row["attempt"]==1 and row["segment"]==name and row["selected"]==selected,"receipt provenance "+name)
        need(row["limit"]==ctx["limit"] and row["floor"]==ctx["floor"] and row["max_children"]==1 and row["historical_union_eligible"] is False,"resource mismatch "+name)
        need(set(post)==set(inv) and all(post[k]==inv[k] for k in inv if k not in selected),"scope violation "+name)
        need(row["results"]=={k:post[k] for k in selected},"receipt/native disagreement "+name)
        observed={k:post[k] for k in selected if post[k] in TERMINAL}
        absent=sorted(set(selected)-set(observed))
        if name in EXPECTED_PARTIAL:
            need(job["conclusion"]=="failure" and row["terminal"] is False and row["exit_code"]==137 and row["supervisor_aborted"] is False and 3895<=row["elapsed_s"]<=3910 and absent,"unexpected partial cause "+name)
            partial.update(observed)
            missing.extend(absent)
        else:
            need(job["conclusion"]=="success" and row["terminal"] is True and row["exit_code"]==0 and row["supervisor_aborted"] is False and not absent,"nonterminal "+name)
            completed.update(observed)
        sources.append({"segment":name,"job":job["id"],"artifact":a["id"],"digest":a["digest"],"exit_code":row["exit_code"],"elapsed_s":row["elapsed_s"],"counts":dict(collections.Counter(row["results"].values())),"remaining":absent})
    need(not set(completed)&set(partial) and len(completed)+len(partial)+len(missing)==len(inv) and set(missing)==set(inv)-set(completed)-set(partial),"union mismatch")
    # Check the original aggregate too. It may have downloaded artifacts
    # before all jobs were visible; do not replace its result silently.
    original=archive(arts["sci-pr81-segment-aggregate-review"])
    agg=j(original,"aggregate.json")
    need(agg["identity"]==ctx["identity"] and agg["inventory_sha256"]==DIGEST and agg["certification_pass_count"]==0,"aggregate provenance")
    need(all(completed.get(k)==v for k,v in agg["mutants"].items()),"aggregate contradicts terminal receipts")
    result={"authority":"INTERRUPTED_NATIVE_OBSERVATIONS_REVIEW_ONLY_NO_PASS","identity":ctx["identity"],"source_run":RUN,"inventory_sha256":DIGEST,"total":len(inv),"complete_segment_count":len(plan)-len(EXPECTED_PARTIAL),"partial_segment_count":len(EXPECTED_PARTIAL),"complete_terminal":len(completed),"interrupted_terminal":len(partial),"candidate_observed":len(completed)+len(partial),"remaining_count":len(missing),"complete_counts":dict(collections.Counter(completed.values())),"interrupted_counts":dict(collections.Counter(partial.values())),"original_aggregate_observed":agg["terminal_observed"],"historical_union_eligible":False,"certification_pass_count":0,"complete":completed,"interrupted":partial,"remaining":sorted(missing),"sources":sources}
    out=Path("audit-output");out.mkdir()
    (out/"report.json").write_text(json.dumps(result,indent=2,sort_keys=True)+"\n")
    # Smaller exact chunks of missing names only; all other observations
    # remain untouched. Do not call these terminal until execution completes.
    chunks=[sorted(missing)[i:i+25] for i in range(0,len(missing),25)]
    (out/"residual-plan.json").write_text(json.dumps({f"residual-{i:03d}":v for i,v in enumerate(chunks)},indent=2)+"\n")
    print("SCI_PR81_PARTIAL_AUDIT "+json.dumps({k:v for k,v in result.items() if k not in ("complete","interrupted","remaining","sources")}))
    print("SCI_PR81_RESIDUAL_SEGMENTS "+json.dumps([{"segment":x["segment"],"remaining":len(x["remaining"])} for x in sources if x["remaining"]]))

if __name__=="__main__":
    main()
