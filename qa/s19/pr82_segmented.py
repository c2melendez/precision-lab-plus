"""Exact PR82 native S19 recovery. No accepted score or historical union."""
import hashlib
import json
import os
import signal
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

from shard_mutmut import identity, inventory_hash, parse_results, export_results, preflight, load_preflight, require, TERMINAL

OUT = Path("../segment-evidence")
CHECKOUT = "67f53e379d2022fceb55e684d8284b930c96f3a8"
LIMIT = 8 * 1024**3
FLOOR = 2 * 1024**2
WITNESS = "app.services.ast_validator.x_validate_ast_safety__mutmut_6"
RISK = {f"app.services.parsing.x__expand_sqrt_tokens__mutmut_{i}" for i in (10,72,91)}

def read(path):
    return json.loads(path.read_text())

def write(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(data,indent=2,sort_keys=True)+"\n")

def plan(inv):
    # Generate a new exact inventory; isolate known memory-risk names only
    # if present on this checkout. No previous terminal status is imported.
    risks=RISK & set(inv)
    names=sorted(set(inv)-risks)
    chunks=[names[i:i+100] for i in range(0,len(names),100)]
    chunks.extend([[k] for k in sorted(risks)])
    result={f"segment-{i:03d}":v for i,v in enumerate(chunks)}
    flat=[x for v in result.values() for x in v]
    require(len(flat)==len(set(flat))==len(inv) and set(flat)==set(inv) and len(result)<=256,"partition gap or overlap")
    return result

def verify_context():
    i=identity()
    require(i["checkout"]==CHECKOUT and i["mutmut"]=="3.8.0" and os.environ["GITHUB_RUN_ATTEMPT"]=="1","identity or attempt drift")
    return i

def prepare():
    i=verify_context()
    preflight(OUT/"preflight")
    pf,inv,_=load_preflight(OUT/"preflight",i)
    require(pf["witness"]==WITNESS and pf["status"]=="killed","control not killed")
    parts=plan(inv)
    write(OUT/"segments.json",parts)
    write(OUT/"context.json",{"authority":"RESOURCE_BOUNDED_REVIEW_ONLY","identity":i,"inventory_sha256":inventory_hash(inv),"run":os.environ["GITHUB_RUN_ID"],"attempt":1,"total":len(inv),"limit":LIMIT,"floor":FLOOR,"max_children":1})
    print("SCI_PR82_PLAN "+json.dumps({"total":len(inv),"segments":len(parts),"identity":i,"inventory_sha256":inventory_hash(inv)}))
    with open(os.environ["GITHUB_OUTPUT"],"a") as f:
        f.write("matrix="+json.dumps({"segment":list(parts)},separators=(",",":"))+"\n")

def run_segment(name):
    i=verify_context()
    historical=Path("../segment-plan")
    ctx=read(historical/"context.json")
    pf,inv,_=load_preflight(historical/"preflight",i)
    parts=read(historical/"segments.json")
    require(parts==plan(inv) and ctx["identity"]==i and ctx["inventory_sha256"]==inventory_hash(inv) and ctx["run"]==os.environ["GITHUB_RUN_ID"] and ctx["attempt"]==1,"plan provenance mismatch")
    selected=parts[name]
    OUT.mkdir(exist_ok=True)
    preflight(OUT/"preflight")
    fresh,initial,_=load_preflight(OUT/"preflight",i)
    require(fresh==pf and initial==inv and fresh["status"]=="killed","fresh preflight drift")
    before=parse_results(export_results())
    require(before==initial,"unexpected initial state")
    rec={"authority":"RESOURCE_BOUNDED_REVIEW_ONLY","historical_union_eligible":False,"identity":i,"inventory_sha256":inventory_hash(inv),"run":os.environ["GITHUB_RUN_ID"],"attempt":1,"segment":name,"selected":selected,"limit":LIMIT,"floor":FLOOR,"max_children":1,"terminal":False}
    write(OUT/"receipt.json",rec)
    cmd=["prlimit",f"--as={LIMIT}","--","timeout","--signal=INT","--kill-after=30s","65m","mutmut","run","--max-children","1",*selected]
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
    historical=Path("../segment-plan")
    ctx=read(historical/"context.json")
    pf,inv,_=load_preflight(historical/"preflight",verify_context())
    parts=read(historical/"segments.json")
    require(parts==plan(inv) and ctx["inventory_sha256"]==inventory_hash(inv),"plan drift")
    seen=set();combined={};partial=[];interrupted={};unverified=[]
    for path in sorted(Path("../all-segments").rglob("receipt.json")):
        row=read(path);name=row["segment"]
        require(name in parts and name not in seen and row["identity"]==ctx["identity"] and row["inventory_sha256"]==ctx["inventory_sha256"] and row["run"]==ctx["run"] and row["attempt"]==1 and row["selected"]==parts[name],"receipt identity/partition drift")
        require(row["limit"]==LIMIT and row["floor"]==FLOOR and row["max_children"]==1,"resource policy drift")
        seen.add(name)
        if not row["terminal"]:
            partial.append(name)
            # Preserve terminal native observations from interrupted receipts
            # separately; never grant the authority of a completed segment.
            raw=path.parent/"mutmut-results-all.txt"
            if not raw.is_file() or "results" not in row:
                unverified.append(name)
                continue
            native=parse_results(raw.read_text())
            require(set(native)==set(inv) and all(native[k]==inv[k] for k in native if k not in row["selected"]),"partial out-of-scope drift")
            require(row["results"]=={k:native[k] for k in parts[name]},"partial receipt mismatch")
            terminal={k:v for k,v in row["results"].items() if v in TERMINAL}
            require(not set(terminal)&set(interrupted),"duplicate interrupted coverage")
            interrupted.update(terminal)
            continue
        require(row["exit_code"]==0 and not row["supervisor_aborted"] and set(row["results"])==set(parts[name]) and set(row["results"].values())<=TERMINAL,"invalid terminal receipt")
        native=parse_results((path.parent/"mutmut-results-all.txt").read_text())
        require(set(native)==set(inv) and all(native[k]==inv[k] for k in native if k not in row["selected"]) and all(native[k]==v for k,v in row["results"].items()),"native receipt mismatch")
        require(not set(combined)&set(row["results"]),"duplicate terminal coverage")
        combined.update(row["results"])
    result={"authority":"RESOURCE_BOUNDED_REVIEW_ONLY_NO_PASS","identity":ctx["identity"],"inventory_sha256":ctx["inventory_sha256"],"total":len(inv),"terminal_observed":len(combined),"counts":dict(Counter(combined.values())),"missing_segments":sorted(set(parts)-seen),"partial_segments":partial,"remaining_names":sorted(set(inv)-set(combined)),"mutants":combined,"certification_pass_count":0,"historical_union_eligible":False}
    require(not set(combined)&set(interrupted),"overlapping observations")
    result.update(interrupted_terminal=len(interrupted),interrupted_mutants=interrupted,unverified_partial_segments=unverified,candidate_observed=len(combined)+len(interrupted),candidate_remaining_names=sorted(set(inv)-set(combined)-set(interrupted)))
    write(OUT/"aggregate.json",result)
    print("SCI_PR82_AGGREGATE "+json.dumps({k:v for k,v in result.items() if k not in ("remaining_names","mutants","interrupted_mutants","candidate_remaining_names")}))
    require(len(combined)==len(inv),"incomplete native union")

if __name__=="__main__":
    action=sys.argv[1]
    if action=="prepare":prepare()
    elif action=="segment":run_segment(sys.argv[2])
    elif action=="aggregate":aggregate()
    else:raise ValueError("unknown action")
