"""SCI-DEP-06: recover only an absent S19 partition from immutable receipts.

This harness does not change the historical target's mutation script, inventory,
environment identity, or score policy. It never grants certification PASS.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

TARGET = "6ec12a677fc81822305303de1ed47d41900a7644"
SOURCE_RUN = 46940337143
SOURCE_JOB = 143677316457
DIGEST = "83f40e266ae96436da7a1a32a40d1343e46058f813e4a145a9c98d523ade2091"
MISSING = "parsing-01"
CHUNK = 10
SECOND_RUN = "47055733811"
SECOND_INDICES = {1,2,5}
MISSING_SECOND = (0,3,4)
PREVIOUS_RUN = "47049486489"
PREVIOUS_INDICES = {3,4,5,6,7}
THIRD_RUN = "47065192435"
THIRD_INDICES = {0,3,5,7,8}
FOURTH_RUN = "47075756152"
FOURTH_INDICES = {4,5}
FIFTH_RUN = "47092780014"
FIFTH_INDICES = {0,1,3,4,5,8,9,11,12}
SIXTH_RUN = "47101441150"
RECOVERY_CHUNK = 1

sys.path.insert(0, str(Path.cwd().parent / "qa/s19"))
from shard_mutmut import (identity, load_preflight, partition_members, require,
                         parse_results, export_results, TERMINAL, STATUSES, aggregate)

def context(preflight_dir):
    preflight, expected, plan = load_preflight(preflight_dir)
    require(preflight["identity"]["checkout"] == TARGET, "Wrong historical checkout")
    require(preflight["inventory_sha256"] == DIGEST and len(expected) == 7138, "Wrong historical universe")
    members = partition_members(plan, expected)
    return preflight, expected, plan, members

def load_rows(path, name):
    return [json.loads(p.read_text()) for p in sorted(path.rglob(name))]

def validate_prior(prior, preflight, expected, plan, members):
    require(len(prior) == len(plan)-1, "Unexpected original receipt count")
    by = {r["shard"]:r for r in prior}
    require(len(by)==len(prior) and set(by)==set(plan)-{MISSING}, "Not exactly the absent shard")
    for name,r in by.items():
        require(r["schema"]==2 and r["identity"]==preflight["identity"] and r["exit_code"]==0,"Stale prior receipt")
        require(r["preflight_inventory_sha256"]==DIGEST and r["patterns"]==plan[name],"Prior filters/digest mismatch")
        inventory=r["inventory"]
        require(set(inventory)==set(expected) and set(inventory.values())<=STATUSES,"Wrong prior universe/status")
        require(all(inventory[k] in TERMINAL for k in members[name]),"Incomplete prior shard")
        require(all(v=="not checked" for k,v in inventory.items() if k not in members[name]),"Out-of-shard execution")

def third_chunks(plan):
    names=plan[MISSING]
    require(len(names)==len(set(names)) and names, "Invalid missing membership")
    require(len(names)==400, 'Unexpected historical partition size')
    return [names[i:i+CHUNK if i+CHUNK<end else end]
            for old in MISSING_SECOND for end in [(old+1)*25]
            for i in range(old*25,end,CHUNK)]


def fourth_chunks(plan):
    prior_groups=third_chunks(plan)
    require(len(prior_groups)==9 and sum(map(len,prior_groups))==75,
            "Unexpected third-run partition geometry")
    remaining=[name for index,group in enumerate(prior_groups)
               if index not in THIRD_INDICES for name in group]
    require(len(remaining)==35 and len(set(remaining))==35,
            "Unexpected missing exact mutant membership")
    return [remaining[i:i+5] for i in range(0,len(remaining),5)]

def fifth_chunks(plan):
    previous = fourth_chunks(plan)
    require(len(previous)==7 and sum(map(len,previous))==35,"Unexpected fourth-run partition geometry")
    remaining=[name for index,group in enumerate(previous)
               if index not in FOURTH_INDICES for name in group]
    require(len(remaining)==25 and len(set(remaining))==25,"Unexpected fifth-run membership")
    return [remaining[i:i+2] for i in range(0,len(remaining),2)]

def sixth_chunks(plan):
    groups=fifth_chunks(plan)
    require(len(groups)==13 and sum(map(len,groups))==25,"Unexpected fifth partition")
    remaining=[name for i,group in enumerate(groups) if i not in FIFTH_INDICES for name in group]
    require(len(remaining)==8 and len(set(remaining))==8,"Unexpected sixth partition")
    return [[name] for name in remaining]

SEVENTH_RUN = "47106338522"

def chunks(plan):
    # Each result gets its own provider artifact before another mutant starts.
    # The first two exact names are a bounded pilot, not a new full campaign.
    # Retain all eight groups for partial aggregation; unlaunched = incomplete.
    return sixth_chunks(plan)

def validate_seventh_aggregate(directory,plan):
    rows=load_rows(directory,"aggregate.json")
    require(len(rows)==1,"Missing shared-batch aggregate")
    row=rows[0]
    require(row["schema"]==1 and row["status"]=="RECOVERY_INCOMPLETE_NO_PASS" and
            row["source_run"]==SOURCE_RUN and row["checkout"]==TARGET and
            row["inventory_sha256"]==DIGEST and str(row["recovery_run"])==SEVENTH_RUN and
            row["recovery_attempt"]=="1","Wrong shared-batch provenance")
    require(row["partition_recovered"]==392 and row["total_partition_names"]==400 and
            row["remaining_names"]==[name for group in chunks(plan) for name in group] and
            row["completed_chunks"]==[] and row["incomplete_chunks"]==[0] and
            row["aggregate_score"] is None and row["acceptance"]=="REVIEW_REQUIRED",
            "Shared-batch has additional evidence; reconcile before execution")

def validate_sixth_incomplete(directory,preflight,expected,plan):
    rows=load_rows(directory,"recovery.json")
    by={r["index"]:r for r in rows}
    groups=sixth_chunks(plan)
    require(len(rows)==len(by)==8 and set(by)==set(range(8)),"Missing sixth diagnostic receipts")
    for i,row in by.items():
        require(row["schema"]==1 and row["authority"]=="RECOVERY_ONLY_NO_PASS" and row["source_run"]==SOURCE_RUN and row["source_job"]==SOURCE_JOB and row["parent_shard"]==MISSING,"Wrong sixth origin")
        require(row["identity"]==preflight["identity"] and row["preflight_inventory_sha256"]==DIGEST and row["patterns"]==groups[i],"Sixth identity/filter drift")
        require(row["recovery_run"]==SIXTH_RUN and row["recovery_attempt"]=="1" and row["exit_code"]!=0,"Unexpected sixth completion")
        inv=row["inventory"]
        require(set(inv)==set(expected) and set(inv.values())<=STATUSES,"Sixth universe drift")
        require(all(v=="not checked" for k,v in inv.items() if k not in groups[i]),"Sixth out-of-chunk execution")
        require(not any(inv[k] in TERMINAL for k in groups[i]),"Sixth receipt contains terminal evidence; review before retry")
    return len(rows)

def recover(index, output, preflight_dir):
    preflight, expected, plan, _=context(preflight_dir)
    provenance=identity()
    require(provenance==preflight["identity"],"Environment or checkout drift")
    require(not Path("mutants").exists(),"Fresh checkout required")
    groups=chunks(plan)
    require(0<=index<len(groups),"Invalid recovery index")
    names=groups[index]
    output.mkdir(parents=True,exist_ok=True)
    # Measured preparation took up to 152 seconds in the shared batch.
    # Isolate a single exact mutant with enough native wall time, then
    # immediately export and upload the complete native receipt.
    import time
    started=time.monotonic()
    print("S19_EXACT_NAMES "+json.dumps(names),flush=True)
    rc=subprocess.call(["timeout","--signal=INT","--kill-after=30s","6m","mutmut","run",*names])
    print("S19_NATIVE_EXIT "+json.dumps({"exit_code":rc,"elapsed_seconds":round(time.monotonic()-started,3),"names":len(names)}),flush=True)
    (output/"mutmut-exit-code.txt").write_text(str(rc)+"\n")
    raw=export_results()
    (output/"mutmut-results-all.txt").write_text(raw+"\n")
    inventory=parse_results(raw)
    require(set(inventory)==set(expected),"Recovery inventory drift")
    record={"schema":1,"authority":"RECOVERY_ONLY_NO_PASS","source_run":SOURCE_RUN,
            "source_job":SOURCE_JOB,"parent_shard":MISSING,"index":index,"identity":provenance,
            "preflight_inventory_sha256":DIGEST,"patterns":names,"exit_code":rc,"inventory":inventory,
            "recovery_run":os.environ["GITHUB_RUN_ID"],"recovery_attempt":os.environ["GITHUB_RUN_ATTEMPT"]}
    (output/"recovery.json").write_text(json.dumps(record,indent=2,sort_keys=True)+"\n")
    require(all(v=="not checked" for k,v in inventory.items() if k not in names),"Unexpected execution outside chunk")
    require(rc==0 and all(inventory[k] in TERMINAL for k in names),"Incomplete chunk; preserve receipt")

def validate_recovery(row, names, preflight, expected, run):
    require(row["schema"]==1 and row["authority"]=="RECOVERY_ONLY_NO_PASS" and row["source_run"]==SOURCE_RUN and row["source_job"]==SOURCE_JOB and row["parent_shard"]==MISSING,"Wrong recovery origin")
    require(row["identity"]==preflight["identity"] and row["preflight_inventory_sha256"]==DIGEST and row["patterns"]==names and row["exit_code"]==0,"Recovery identity/filter drift")
    require(row["recovery_run"]==run and row["recovery_attempt"]=="1","Recovery run/attempt mismatch")
    inv=row["inventory"]
    require(set(inv)==set(expected) and set(inv.values())<=STATUSES,"Wrong recovered universe/status")
    require(all(inv[k] in TERMINAL for k in names),"Incomplete recovery")
    require(all(v=="not checked" for k,v in inv.items() if k not in names),"Out-of-chunk execution")
    return {k:inv[k] for k in names}

def prior_recovery(directory,preflight,expected,plan):
    rows=load_rows(directory,"recovery.json")
    by={r["index"]:r for r in rows}
    require(len(rows)==len(by)==5 and set(by)==PREVIOUS_INDICES,"Missing/extra prior recovery")
    restored={}
    for i,row in by.items():
        part=validate_recovery(row,plan[MISSING][i*50:(i+1)*50],preflight,expected,PREVIOUS_RUN)
        require(not set(restored)&set(part),"Prior overlap")
        restored.update(part)
    return restored

def second_recovery(directory,preflight,expected,plan):
    rows=load_rows(directory,"recovery.json")
    by={r["index"]:r for r in rows}
    require(len(rows)==len(by)==3 and set(by)==SECOND_INDICES,"Missing/extra second recovery")
    restored={}
    for i,row in by.items():
        part=validate_recovery(row,plan[MISSING][i*25:(i+1)*25],preflight,expected,SECOND_RUN)
        require(not set(restored)&set(part),"Second recovery overlap")
        restored.update(part)
    return restored


def third_recovery(directory,preflight,expected,plan):
    rows=load_rows(directory,"recovery.json")
    by={r["index"]:r for r in rows}
    require(len(rows)==len(by)==len(THIRD_INDICES) and set(by)==THIRD_INDICES,
            "Missing/extra third recovery receipts")
    restored={}
    groups=third_chunks(plan)
    for i,row in by.items():
        part=validate_recovery(row,groups[i],preflight,expected,THIRD_RUN)
        require(not set(restored)&set(part),"Third recovery overlap")
        restored.update(part)
    require(len(restored)==40,"Unexpected third-run restored names")
    return restored

def fourth_recovery(directory,preflight,expected,plan):
    rows=load_rows(directory,"recovery.json")
    by={r["index"]:r for r in rows}
    require(len(rows)==len(by)==2 and set(by)==FOURTH_INDICES,"Missing/extra fourth recovery receipts")
    restored={}
    groups=fourth_chunks(plan)
    for i,row in by.items():
        part=validate_recovery(row,groups[i],preflight,expected,FOURTH_RUN)
        require(not set(restored)&set(part),"Fourth recovery overlap")
        restored.update(part)
    require(len(restored)==10,"Unexpected fourth-run recovered names")
    return restored

def fifth_recovery(directory,preflight,expected,plan):
    rows=load_rows(directory,"recovery.json")
    by={r["index"]:r for r in rows}
    require(len(rows)==len(by)==len(FIFTH_INDICES) and set(by)==FIFTH_INDICES,"Missing/extra fifth recovery receipts")
    restored={}
    groups=fifth_chunks(plan)
    for i,row in by.items():
        part=validate_recovery(row,groups[i],preflight,expected,FIFTH_RUN)
        require(not set(restored)&set(part),"Fifth recovery overlap")
        restored.update(part)
    require(len(restored)==17,"Unexpected fifth-run recovered names")
    return restored

def prior_restored(previous,second,third,fourth,fifth,preflight,expected,plan):
    result={}
    for group in (prior_recovery(previous,preflight,expected,plan),
                  second_recovery(second,preflight,expected,plan),
                  third_recovery(third,preflight,expected,plan),
                  fourth_recovery(fourth,preflight,expected,plan),
                  fifth_recovery(fifth,preflight,expected,plan)):
        require(not set(result)&set(group),"Overlap across historical recovery runs")
        result.update(group)
    missing=set(plan[MISSING])-set(result)
    selected=[name for group in chunks(plan) for name in group]
    require(len(selected)==len(set(selected)) and set(selected)==missing,
            "Recovery selection is not exactly the remaining names")
    require(len(result)==392 and len(missing)==8,
            "Unexpected recovered/missing partition size")
    return result

EIGHTH_RUN = "47110582259"

def eighth_recovery(directory,preflight,expected,plan):
    rows=load_rows(directory,"recovery.json")
    require(len(rows)==1 and rows[0]["index"]==1,"Expected exactly the successful pilot receipt")
    return validate_recovery(rows[0],chunks(plan)[1],preflight,expected,EIGHTH_RUN)

NINTH_RUN = "47114086967"
NINTH_INDICES = {3, 4}
# Index 6 exhausted the unchanged six-minute native budget; diagnose
# separately rather than repeating it to obtain green.
NEXT_INDICES = {0, 2, 5, 7}

def ninth_recovery(directory,preflight,expected,plan):
    rows=load_rows(directory,"recovery.json")
    by={r["index"]:r for r in rows}
    require(len(rows)==len(by)==len(NINTH_INDICES) and set(by)==NINTH_INDICES,
            "Missing/extra ninth-run complete receipts")
    restored={}
    for i,row in by.items():
        part=validate_recovery(row,chunks(plan)[i],preflight,expected,NINTH_RUN)
        require(not set(restored)&set(part),"Ninth recovery overlap")
        restored.update(part)
    return restored

def combine(prior_dir,recovery_dir,preflight_dir,output,previous_dir,second_dir,third_dir,fourth_dir,fifth_dir,eighth_dir,ninth_dir):
    preflight,expected,plan,members=context(preflight_dir)
    prior=load_rows(prior_dir,"shard.json")
    validate_prior(prior,preflight,expected,plan,members)
    restored={k:"not checked" for k in expected}
    restored.update(prior_restored(previous_dir,second_dir,third_dir,fourth_dir,fifth_dir,preflight,expected,plan))
    part=eighth_recovery(eighth_dir,preflight,expected,plan)
    require(all(restored[k]=="not checked" for k in part),"Pilot receipt overlaps prior recovery")
    restored.update(part)
    ninth=ninth_recovery(ninth_dir,preflight,expected,plan)
    require(all(restored[k]=="not checked" for k in ninth),"Ninth receipt overlaps prior recovery")
    restored.update(ninth)
    records=load_rows(recovery_dir,"recovery.json")
    groups=chunks(plan)
    by={r["index"]:r for r in records}
    require(len(by)==len(records) and set(by)<=set(range(len(groups))),"Duplicate or unknown recovery chunks")
    require(set(by)<=NEXT_INDICES,"Unexpected or duplicate recovery index")
    completed=sorted({1}|NINTH_INDICES)
    incomplete=[]
    for index,names in enumerate(groups):
        if index in completed:
            continue
        if index not in by:
            incomplete.append(index)
            continue
        row=by[index]
        # Incomplete receipt is never a terminal result or score. Preserve its
        # existence in the report, and require a fresh reviewed recovery.
        if row.get("exit_code")!=0 or not all(row.get("inventory",{}).get(k) in TERMINAL for k in names):
            incomplete.append(index)
            continue
        part=validate_recovery(row,names,preflight,expected,os.environ["GITHUB_RUN_ID"])
        for k,value in part.items():
            require(restored[k]=="not checked","Duplicate recovered mutant")
            restored[k]=value
        completed.append(index)
    remaining=[k for k in plan[MISSING] if restored[k]=="not checked"]
    if remaining:
        result={"schema":1,"status":"RECOVERY_INCOMPLETE_NO_PASS","source_run":SOURCE_RUN,
                "checkout":TARGET,"inventory_sha256":DIGEST,"recovery_run":os.environ["GITHUB_RUN_ID"],
                "recovery_attempt":os.environ["GITHUB_RUN_ATTEMPT"],
                "completed_chunks":completed,"incomplete_chunks":incomplete,
                "partition_recovered":400-len(remaining),"remaining_names":remaining,
                "total_partition_names":400,"aggregate_score":None,"acceptance":"REVIEW_REQUIRED"}
        output.parent.mkdir(parents=True,exist_ok=True)
        output.write_text(json.dumps(result,indent=2,sort_keys=True)+"\n")
        print("S19_PARTIAL_RECOVERY "+json.dumps(result))
        return
    # A composite receipt derives only from complete actual subpartition receipts.
    # Preserve provenance separately; it is not an original run/job receipt.
    composite={"schema":2,"shard":MISSING,"identity":preflight["identity"],"exit_code":0,
               "preflight_inventory_sha256":DIGEST,"patterns":plan[MISSING],"inventory":restored}
    result=aggregate(prior+[composite],TARGET,preflight_dir)
    result["recovery_provenance"]={"source_run":SOURCE_RUN,"source_failed_job":SOURCE_JOB,
                                   "recovery_run":os.environ["GITHUB_RUN_ID"],"recovery_attempt":os.environ["GITHUB_RUN_ATTEMPT"],
                                   "restored_partition":MISSING,"previous_recovery_run":PREVIOUS_RUN,"previous_chunks":sorted(PREVIOUS_INDICES),"second_recovery_run":SECOND_RUN,"second_chunks":sorted(SECOND_INDICES),"third_recovery_run":THIRD_RUN,"third_chunks":sorted(THIRD_INDICES),"fourth_recovery_run":FOURTH_RUN,"fourth_chunks":sorted(FOURTH_INDICES),"fifth_recovery_run":FIFTH_RUN,"fifth_chunks":sorted(FIFTH_INDICES),"sixth_incomplete_run":SIXTH_RUN,"seventh_incomplete_run":SEVENTH_RUN,"eighth_pilot_run":EIGHTH_RUN,"ninth_run":NINTH_RUN,"ninth_chunks":sorted(NINTH_INDICES),"chunks":len(groups),"acceptance":"REVIEW_REQUIRED"}
    output.parent.mkdir(parents=True,exist_ok=True)
    output.write_text(json.dumps(result,indent=2,sort_keys=True)+"\n")
    print("S19_RECOVERED_AGGREGATE "+json.dumps({k:v for k,v in result.items() if k!="mutants"}))

def main():
    p=argparse.ArgumentParser()
    sub=p.add_subparsers(dest="action",required=True)
    a=sub.add_parser("plan");a.add_argument("preflight",type=Path);a.add_argument("prior",type=Path);a.add_argument("previous",type=Path);a.add_argument("second",type=Path);a.add_argument("third",type=Path);a.add_argument("fourth",type=Path);a.add_argument("fifth",type=Path);a.add_argument("sixth",type=Path);a.add_argument("seventh",type=Path);a.add_argument("eighth",type=Path);a.add_argument("ninth",type=Path)
    a=sub.add_parser("recover");a.add_argument("index",type=int);a.add_argument("output",type=Path);a.add_argument("preflight",type=Path)
    a=sub.add_parser("combine");a.add_argument("prior",type=Path);a.add_argument("recovered",type=Path);a.add_argument("preflight",type=Path);a.add_argument("output",type=Path);a.add_argument("previous",type=Path);a.add_argument("second",type=Path);a.add_argument("third",type=Path);a.add_argument("fourth",type=Path);a.add_argument("fifth",type=Path);a.add_argument("sixth",type=Path);a.add_argument("seventh",type=Path);a.add_argument("eighth",type=Path);a.add_argument("ninth",type=Path)
    args=p.parse_args()
    if args.action=="plan":
        pf,expected,plan,members=context(args.preflight)
        validate_prior(load_rows(args.prior,"shard.json"),pf,expected,plan,members)
        prior_restored(args.previous,args.second,args.third,args.fourth,args.fifth,pf,expected,plan)
        validate_sixth_incomplete(args.sixth,pf,expected,plan)
        validate_seventh_aggregate(args.seventh,plan)
        eighth_recovery(args.eighth,pf,expected,plan)
        ninth_recovery(args.ninth,pf,expected,plan)
        print(json.dumps({"index":sorted(NEXT_INDICES)}))
    elif args.action=="recover":
        recover(args.index,args.output,args.preflight)
    else:
        pf,expected,plan,_=context(args.preflight)
        validate_sixth_incomplete(args.sixth,pf,expected,plan)
        validate_seventh_aggregate(args.seventh,plan)
        combine(args.prior,args.recovered,args.preflight,args.output,args.previous,args.second,args.third,args.fourth,args.fifth,args.eighth,args.ninth)

if __name__=="__main__":
    main()
