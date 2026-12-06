"""Exact PR81 residual execution after authenticated receipt audit. Review only."""
import hashlib
import io
import zipfile
import json
import os
import signal
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

from shard_mutmut import identity, inventory_hash, parse_results, export_results, preflight, load_preflight, require, TERMINAL

OUT = Path("../residual-evidence")
SOURCE_RUN = "47587611531"
AUDIT_RUN = "47628022096"
AUDIT_HEAD = "ed5505a48b62683f8261af1d510f031129e8d1c0"
INVENTORY_DIGEST = "a9b7e451dcfd5516901da75d821777200681d634d35eb9515f8ad338f4e39042"
CHECKOUT = "b7c979524733e9c1677503c2768972b3dcb50cb7"
LIMIT = 8 * 1024**3
FLOOR = 2 * 1024**2
WITNESS = "app.services.ast_validator.x_validate_ast_safety__mutmut_6"
RISK = {f"app.services.parsing.x__expand_sqrt_tokens__mutmut_{i}" for i in (10,72,91)}

def read(path):
    return json.loads(path.read_text())

def write(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(data,indent=2,sort_keys=True)+"\n")

def residual_plan(audit, inv):
    require(audit["authority"]=="INTERRUPTED_NATIVE_OBSERVATIONS_REVIEW_ONLY_NO_PASS" and audit["source_run"]==int(SOURCE_RUN) and audit["inventory_sha256"]==INVENTORY_DIGEST==inventory_hash(inv),"audit provenance")
    require(audit["total"]==len(inv)==6302 and audit["certification_pass_count"]==0 and audit["historical_union_eligible"] is False,"audit authority")
    complete=audit["complete"]; interrupted=audit["interrupted"]; remaining=audit["remaining"]
    require(not set(complete)&set(interrupted) and set(complete.values())<=TERMINAL and set(interrupted.values())<=TERMINAL,"invalid prior observations")
    require(len(remaining)==len(set(remaining)) and set(remaining)==set(inv)-set(complete)-set(interrupted),"residual identity")
    require(audit["remaining_count"]==len(remaining) and audit["complete_terminal"]==len(complete) and audit["interrupted_terminal"]==len(interrupted),"count mismatch")
    require(remaining,"nothing to recover")
    names=sorted(remaining)
    return {f"residual-{i//25:03d}":names[i:i+25] for i in range(0,len(names),25)}

def inputs():
    p=Path("../residual-plan")
    i=verify_context()
    pf,inv,_=load_preflight(p/"preflight",i)
    audit=read(p/"audit.json")
    require(audit["identity"]==i and pf["inventory_sha256"]==INVENTORY_DIGEST and pf["witness"]==WITNESS and pf["status"]=="killed","preflight/audit identity drift")
    parts=residual_plan(audit,inv)
    require(parts==read(p/"segments.json"),"residual plan mismatch")
    ctx={"identity":i,"inventory_sha256":INVENTORY_DIGEST,"run":os.environ["GITHUB_RUN_ID"],"attempt":1,"limit":LIMIT,"floor":FLOOR,"max_children":1}
    return ctx,pf,inv,parts,audit

def verify_context():
    i=identity()
    require(i["checkout"]==CHECKOUT and i["mutmut"]=="3.8.0" and os.environ["GITHUB_RUN_ATTEMPT"]=="1","identity or attempt drift")
    return i

def prepare():
    ctx,pf,inv,parts,audit=inputs()
    print("SCI_RESIDUAL_PLAN "+json.dumps({"remaining":audit["remaining_count"],"segments":len(parts),"inventory_sha256":INVENTORY_DIGEST}))
    with open(os.environ["GITHUB_OUTPUT"],"a") as f:
        f.write("matrix="+json.dumps({"segment":list(parts)},separators=(",",":"))+"\n")

def run_segment(name):
    ctx,pf,inv,parts,audit=inputs()
    i=ctx["identity"]
    selected=parts[name]
    OUT.mkdir(exist_ok=True)
    preflight(OUT/"preflight")
    fresh,initial,_=load_preflight(OUT/"preflight",i)
    require(fresh==pf and initial==inv and fresh["status"]=="killed","fresh preflight drift")
    before=parse_results(export_results())
    require(before==initial,"unexpected initial state")
    rec={"authority":"RESOURCE_BOUNDED_REVIEW_ONLY","historical_union_eligible":False,"identity":i,"inventory_sha256":inventory_hash(inv),"run":os.environ["GITHUB_RUN_ID"],"attempt":1,"segment":name,"audit_run":AUDIT_RUN,"source_run":SOURCE_RUN,"selected":selected,"limit":LIMIT,"floor":FLOOR,"max_children":1,"terminal":False}
    write(OUT/"receipt.json",rec)
    cmd=["prlimit",f"--as={LIMIT}","--","timeout","--signal=INT","--kill-after=30s","40m","mutmut","run","--max-children","1",*selected]
    proc=subprocess.Popen(cmd,start_new_session=True)
    start=time.monotonic()
    aborted=False
    with (OUT/"telemetry.jsonl").open("w") as log:
        while proc.poll() is None:
            available=int(next(s.split()[1] for s in Path("/proc/meminfo").read_text().splitlines() if s.startswith("MemAvailable:")))
            line=json.dumps({"seconds":round(time.monotonic()-start,2),"available_kib":available})
            log.write(line+"\n");log.flush()
            if available<FLOOR:
                aborted=True
                rec.update(supervisor_abort="host_memory_floor",last_available_kib=available)
                write(OUT/"receipt.json",rec)
                try:os.killpg(proc.pid,signal.SIGINT)
                except ProcessLookupError:pass
                try:proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    try:os.killpg(proc.pid,signal.SIGKILL)
                    except ProcessLookupError:pass
                break
            try:proc.wait(timeout=5)
            except subprocess.TimeoutExpired:pass
    rc=proc.wait()
    rec.update(exit_code=rc,supervisor_aborted=aborted,elapsed_s=round(time.monotonic()-start,2))
    write(OUT/"receipt.json",rec)
    raw=export_results()
    (OUT/"mutmut-results-all.txt").write_text(raw+"\n")
    post=parse_results(raw)
    require(set(post)==set(inv) and all(post[k]==before[k] for k in post if k not in selected),"inventory or out-of-scope change")
    rec["results"]={k:post[k] for k in selected}
    rec["terminal"]=not aborted and rc==0 and set(rec["results"].values())<=TERMINAL
    write(OUT/"receipt.json",rec)
    print("SCI_SEGMENT "+json.dumps({k:v for k,v in rec.items() if k not in ("selected","results")} | {"selected_count":len(selected),"counts":dict(Counter(rec["results"].values()))}))
    require(rec["terminal"],"incomplete segment; keep native partial evidence")

def aggregate():
    ctx,pf,inv,parts,audit=inputs()
    seen=set(); recovered={}; partial=[]
    for path in sorted(Path("../all-residuals").rglob("receipt.json")):
        row=read(path); name=row["segment"]
        require(name in parts and name not in seen and row["identity"]==ctx["identity"] and row["inventory_sha256"]==INVENTORY_DIGEST and row["run"]==ctx["run"] and row["attempt"]==1 and row["selected"]==parts[name],"receipt identity/partition drift")
        require(row["audit_run"]==AUDIT_RUN and row["source_run"]==SOURCE_RUN and row["limit"]==LIMIT and row["floor"]==FLOOR and row["max_children"]==1,"resource/provenance drift")
        seen.add(name)
        if not row["terminal"]:
            partial.append(name)
            continue
        require(row["exit_code"]==0 and not row["supervisor_aborted"] and set(row["results"])==set(parts[name]) and set(row["results"].values())<=TERMINAL,"invalid terminal receipt")
        native=parse_results((path.parent/"mutmut-results-all.txt").read_text())
        require(set(native)==set(inv) and all(native[k]==inv[k] for k in native if k not in row["selected"]) and all(native[k]==v for k,v in row["results"].items()),"native receipt mismatch")
        require(not set(recovered)&set(row["results"]),"duplicate residual coverage")
        recovered.update(row["results"])
    prior=audit["complete"]|audit["interrupted"]
    require(not set(prior)&set(recovered),"repeat of previously observed native name")
    candidate=prior|recovered
    result={"authority":"RESOURCE_BOUNDED_AND_INTERRUPTED_NATIVE_REVIEW_ONLY_NO_PASS","identity":ctx["identity"],"inventory_sha256":INVENTORY_DIGEST,"total":len(inv),"complete_original":len(audit["complete"]),"interrupted_original":len(audit["interrupted"]),"recovered_terminal":len(recovered),"candidate_observed":len(candidate),"candidate_counts":dict(Counter(candidate.values())),"missing_segments":sorted(set(parts)-seen),"partial_segments":partial,"remaining_names":sorted(set(inv)-set(candidate)),"recovered":recovered,"certification_pass_count":0,"historical_union_eligible":False,"source_run":SOURCE_RUN,"audit_run":AUDIT_RUN}
    write(OUT/"aggregate.json",result)
    print("SCI_PR81_RESIDUAL_AGGREGATE "+json.dumps({k:v for k,v in result.items() if k not in ("remaining_names","recovered")}))
    require(len(candidate)==len(inv),"incomplete candidate union")
 
if __name__=="__main__":
    action=sys.argv[1]
    if action=="prepare":prepare()
    elif action=="segment":run_segment(sys.argv[2])
    elif action=="aggregate":aggregate()
    else:raise ValueError("unknown action")
