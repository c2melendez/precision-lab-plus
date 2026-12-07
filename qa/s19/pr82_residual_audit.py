"""Independent byte-level audit of the 2 recovered PR82 segments, no promotion."""
import collections
import hashlib
import io
import json
import os
import subprocess
import zipfile
from pathlib import Path
from pr82_partial_audit import native, need, TERMINAL, DIGEST, CHECKOUT

REPO="c2melendez/precision-lab-plus"
RUN=47768685885
HEAD="dff266509e6bca112a0ae6e9a967baff9329c5f8"
AUDIT=47768401537
AUDIT_HEAD="bf08604eacda3b039d3acc707bbcd6f7216b8b2f"

def api(path):
    return subprocess.check_output(["gh","api",f"repos/{REPO}/actions/{path}"])

def get(path):
    return json.loads(api(path))

def sha(data):
    return hashlib.sha256(data).hexdigest()

def archive(a,run,head):
    need(a["workflow_run"]["id"]==run and a["workflow_run"]["head_sha"]==head and not a["expired"],"artifact provenance")
    raw=api(f'artifacts/{a["id"]}/zip')
    need(a["digest"]=="sha256:"+sha(raw) and len(raw)<32*1024*1024,"artifact digest")
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        files=[x for x in z.infolist() if not x.is_dir()]
        need(len(files)==len({x.filename for x in files}) and sum(x.file_size for x in files)<64*1024*1024 and z.testzip() is None,"ZIP integrity")
        return {x.filename:z.read(x) for x in files}

def main():
    need(os.environ["GITHUB_REPOSITORY"]==REPO and os.environ["GITHUB_RUN_ATTEMPT"]=="1","audit identity")
    for n,h in [(RUN,HEAD),(AUDIT,AUDIT_HEAD)]:
        r=get(f"runs/{n}")
        need(r["head_sha"]==h and r["run_attempt"]==1 and r["status"]=="completed" and r["conclusion"]=="success","source run drift")
    a=get("artifacts/16037461399")
    need(a["digest"]=="sha256:eb8cabc4784ed208781a975fea377f0827536093c2d9770f10545f26f96eac8a","prior audit digest")
    old=archive(a,AUDIT,AUDIT_HEAD)
    prior=json.loads(old["report.json"]); parts=json.loads(old["residual-plan.json"])
    a=get("artifacts/16037144219")
    need(a["digest"]=="sha256:1f82a6ebd900265980611890735fbd0262cd21159a3949ba100fbb0dbd6a91aa","authenticated plan digest")
    z=archive(a,RUN,HEAD)
    need(z["audit.json"]==old["report.json"] and z["segments.json"]==old["residual-plan.json"],"plan changed")
    pf=json.loads(z["preflight/preflight.json"])
    inv=native(z["preflight/mutmut-results-all.txt"])
    need(pf["identity"]==prior["identity"] and pf["identity"]["checkout"]==CHECKOUT and pf["inventory_sha256"]==prior["inventory_sha256"]==DIGEST==sha("\n".join(sorted(inv)).encode()) and len(inv)==6333,"inventory drift")
    need(prior["authority"]=="INTERRUPTED_NATIVE_OBSERVATIONS_REVIEW_ONLY_NO_PASS" and prior["certification_pass_count"]==0 and prior["historical_union_eligible"] is False,"prior authority")
    complete=prior["complete"]; interrupted=prior["interrupted"]
    need(len(complete)==6133 and len(interrupted)==174 and not set(complete)&set(interrupted),"prior observation partition")
    pending=set(inv)-set(complete)-set(interrupted)
    flat=[k for names in parts.values() for k in names]
    need(len(pending)==26 and pending==set(prior["remaining"])==set(flat) and len(flat)==26 and len(parts)==2,"residual partition")
    p=get(f"runs/{RUN}/attempts/1/jobs?per_page=100")
    need(p["total_count"]==len(p["jobs"])==4 and all(j["conclusion"]=="success" and j["status"]=="completed" for j in p["jobs"]),"incomplete jobs")
    jobs={j["name"]:j for j in p["jobs"]}
    need(len(jobs)==4,"ambiguous jobs")
    p=get(f"runs/{RUN}/artifacts?per_page=100")
    need(p["total_count"]==len(p["artifacts"])==4,"incomplete artifacts")
    arts={a["name"]:a for a in p["artifacts"]}
    need(len(arts)==4,"ambiguous artifacts")
    recovered={}; receipts=[]
    for name,selected in sorted(parts.items()):
        job=jobs[f"segment ({name})"]
        for step in ["Verify original mutation-selected tests","Recover only exact unresolved mutant names","Run actions/upload-artifact@v4"]:
            found=[s for s in job["steps"] if s["name"]==step]
            need(len(found)==1 and found[0]["conclusion"]=="success" and found[0]["status"]=="completed","step provenance")
        a=arts["sci-pr82-native-"+name]
        z=archive(a,RUN,HEAD)
        row=json.loads(z["receipt.json"])
        need(json.loads(z["preflight/preflight.json"])==pf and native(z["preflight/mutmut-results-all.txt"])==inv,"fresh preflight")
        need(row["identity"]==pf["identity"] and row["inventory_sha256"]==DIGEST and row["run"]==str(RUN) and row["attempt"]==1 and row["segment"]==name and row["selected"]==selected,"receipt identity")
        need(row["source_run"]=="47747773171" and row["audit_run"]==str(AUDIT) and row["limit"]==8589934592 and row["floor"]==2097152 and row["max_children"]==1 and row["historical_union_eligible"] is False,"resource identity")
        need(row["terminal"] is True and row["exit_code"]==0 and row["supervisor_aborted"] is False,"nonterminal")
        post=native(z["mutmut-results-all.txt"])
        need(set(post)==set(inv) and all(post[k]==inv[k] for k in inv if k not in selected),"out of scope change")
        own={k:post[k] for k in selected}
        need(own==row["results"] and set(own.values())<=TERMINAL and not set(own)&set(recovered),"residual native mismatch")
        recovered.update(own)
        receipts.append({"segment":name,"job":job["id"],"artifact":a["id"],"digest":a["digest"],"elapsed_s":row["elapsed_s"],"counts":dict(collections.Counter(own.values()))})
    candidate=complete|interrupted|recovered
    need(set(recovered)==pending and set(candidate)==set(inv) and len(candidate)==6333,"terminal union")
    a=arts["sci-pr82-residual-aggregate-review"]
    need(a["id"]==16039530829 and a["digest"]=="sha256:b9dc35ac27cda245e2a059cea0f90980ced0eecab11a1e2ed96062425dab4a61","aggregate identity")
    agg=json.loads(archive(a,RUN,HEAD)["aggregate.json"])
    counts=dict(collections.Counter(candidate.values()))
    need(agg["identity"]==pf["identity"] and agg["inventory_sha256"]==DIGEST and agg["recovered"]==recovered and agg["candidate_counts"]==counts and agg["candidate_observed"]==6333 and agg["certification_pass_count"]==0 and not agg["remaining_names"] and not agg["missing_segments"] and not agg["partial_segments"],"aggregate contradiction")
    need(counts=={"killed":3701,"survived":2608,"timeout":10,"no tests":14},"unexpected observed totals")
    by_module=collections.defaultdict(collections.Counter)
    families=collections.defaultdict(list)
    for name,status in candidate.items():
        module,fn=name.rsplit(".",1)
        by_module[module][status]+=1
        if status in ("survived","no tests","timeout"):
            families[module+"."+fn.split("__mutmut_")[0]].append({"name":name,"status":status,"origin":"interrupted" if name in interrupted else "residual" if name in recovered else "complete"})
    result={"authority":"COMPARABILITY_REVIEW_ONLY_NO_PASS","identity":pf["identity"],"inventory_sha256":DIGEST,"total":len(inv),"candidate_observed":len(candidate),"counts":counts,"complete_original":6133,"interrupted_original":174,"recovered_terminal":26,"certification_pass_count":0,"historical_union_eligible":False,"comparability_blockers":["resource-bounded execution differs from original monolithic workflow","174 terminal statuses originate in interrupted receipts","distinct checkout and inventory from historical S19 baseline"],"by_module":{k:dict(v) for k,v in by_module.items()},"receipts":receipts,"mutants":candidate}
    out=Path("audit-output");out.mkdir()
    (out/"union.json").write_text(json.dumps(result,indent=2,sort_keys=True)+"\n")
    (out/"oracle-queue.json").write_text(json.dumps(dict(sorted(families.items())),indent=2)+"\n")
    print("SCI_PR82_COMPARABILITY "+json.dumps({k:v for k,v in result.items() if k not in ("receipts","mutants")}))
    print("SCI_ORACLE_FAMILIES "+json.dumps([{"family":k,"count":len(v)} for k,v in sorted(families.items(),key=lambda x:(-len(x[1]),x[0]))[:20]]))

if __name__=="__main__":
    main()
