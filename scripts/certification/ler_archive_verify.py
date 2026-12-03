"""Read-only LER evidence archive verifier, adapted from STEM sci_evidence.
Validates actual provider ZIP bytes and reconstructs native reports at the
execution checkout. Integrity is not independent oracle review or acceptance.
"""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import urllib.request
import zipfile

MAX_BYTES = 24 * 1024 * 1024
SHA = re.compile(r"[a-f0-9]{40}")
HEX = re.compile(r"[a-f0-9]{64}")
CONFIG = {
    "lite": {
        "workflow": ".github/workflows/certification-ler-v2.yml",
        "job": "observations", "artifact": "ler-lite-observations",
        "members": ("ler.xml", "ler.json", "ler-adjudication-review.json"),
        "steps": ("Run actions/checkout@v4","Validate frozen sources and mapping",
                  "Execute reviewed LER evaluation and equation suites",
                  "Generate observations (not certification)",
                  "Produce contractual gap review from actual JUnit",
                  "Run actions/upload-artifact@v4"),
    },
    "plus": {
        "workflow": ".github/workflows/sci-ler-ec-e-native.yml",
        "job": "observe", "artifact": "ler-plus-ec-le-native",
        "members": ("ler-plus-ec-le.xml","ler-plus-observations.json","ler-plus-adjudication-review.json"),
        "steps": ("Run actions/checkout@v4","Verify source and observation contract",
                  "Execute native tests and generate observations","Run actions/upload-artifact@v4"),
    },
}

def need(ok, message):
    if not ok:
        raise ValueError(message)

def sha(raw):
    return hashlib.sha256(raw).hexdigest()

def get_bytes(repo, path):
    need(repo in ("c2melendez/precision-lab-lite","c2melendez/precision-lab-plus"),"wrong repository")
    req = urllib.request.Request("https://api.github.com/repos/"+repo+"/"+path,
        headers={"Accept":"application/vnd.github+json","User-Agent":"sci-ler-integrity",
                 "X-GitHub-Api-Version":"2022-11-28"})
    # Preserve the coordinator's redirect-safe token handling.
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        req.add_unredirected_header("Authorization","Bearer "+token)
    with urllib.request.urlopen(req,timeout=30) as response:
        raw = response.read(MAX_BYTES+1)
    need(len(raw)<=MAX_BYTES,"provider response too large")
    return raw

def read_json(repo,path,fetch):
    return json.loads(fetch(repo,path))

def archive_members(raw, digest, names):
    need(len(raw)<=MAX_BYTES and digest=="sha256:"+sha(raw),"ZIP digest mismatch")
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        entries = [e for e in archive.infolist() if not e.is_dir()]
        need(len(entries)==len(names) and sum(e.file_size for e in entries)<=MAX_BYTES,
             "wrong ZIP members or size")
        result={}
        for name in names:
            found=[e for e in entries if e.filename.rsplit("/",1)[-1]==name]
            need(len(found)==1,"missing or ambiguous ZIP member "+name)
            # Read, never extract paths to disk.
            result[name]=archive.read(found[0])
    return result

def verify_provider(repo, spec, fetch=get_bytes):
    product = repo.rsplit("-",1)[1]
    cfg = CONFIG[product]
    run, job, aid = spec["run"],spec["job"],spec["artifact"]
    need(all(type(n) is int and n>0 for n in (run,job,aid)),"invalid provider IDs")
    need(SHA.fullmatch(spec["head"]) and SHA.fullmatch(spec["checkout"]),"invalid commit")
    r=read_json(repo,f"actions/runs/{run}",fetch)
    need(r.get("id")==run and r.get("head_sha")==spec["head"] and
         r.get("event")==spec["event"] and r.get("head_branch")==spec["branch"] and
         r.get("path","").split("@",1)[0]==cfg["workflow"] and
         r.get("run_attempt")==1 and r.get("status")=="completed" and
         r.get("conclusion")=="success" and
         (r.get("repository") or {}).get("full_name")==repo,"run identity mismatch")
    page=read_json(repo,f"actions/runs/{run}/attempts/1/jobs?per_page=100",fetch)
    need(page["total_count"]==len(page["jobs"]),"incomplete jobs")
    jobs=[j for j in page["jobs"] if j.get("name")==cfg["job"]]
    need(len(jobs)==1 and jobs[0]["id"]==job and jobs[0]["status"]=="completed"
         and jobs[0]["conclusion"]=="success","native job mismatch")
    steps=jobs[0]["steps"]
    for step in cfg["steps"]:
        found=[s for s in steps if s.get("name")==step]
        need(len(found)==1 and found[0]["status"]=="completed" and
             found[0]["conclusion"]=="success","native step not executed: "+step)
    log=fetch(repo,f"actions/jobs/{job}/logs").decode("utf-8")
    lines=log.splitlines()
    hits=[lines[i+1].split()[-1] for i,line in enumerate(lines[:-1])
          if "git log -1 --format=%H" in line and lines[i+1].split()]
    need(hits==[spec["checkout"]],"execution checkout log mismatch")
    page=read_json(repo,f"actions/runs/{run}/artifacts?per_page=100",fetch)
    need(page["total_count"]==len(page["artifacts"]),"incomplete artifact inventory")
    arts=[a for a in page["artifacts"] if a.get("name")==cfg["artifact"]]
    need(len(arts)==1,"missing or ambiguous LER archive")
    a=arts[0]; digest=a.get("digest",""); origin=a.get("workflow_run") or {}
    need(a.get("id")==aid and a.get("expired") is False and
         origin.get("id")==run and origin.get("head_sha")==spec["head"] and
         origin.get("repository_id")==r["repository"]["id"] and
         digest=="sha256:"+spec["digest"] and HEX.fullmatch(spec["digest"]),
         "artifact origin or digest mismatch")
    need(f"Artifact ID {aid}" in log and
         "SHA256 digest of uploaded artifact zip is "+spec["digest"] in log,
         "upload log mismatch")
    raw=fetch(repo,f"actions/artifacts/{aid}/zip")
    return archive_members(raw,digest,cfg["members"]),digest

def reconstruct(target, spec, product, members, report, adjudicate):
    xml_name,obs_name,review_name=CONFIG[product]["members"]
    obs=json.loads(members[obs_name])
    review=json.loads(members[review_name])
    need(obs.get("schema")=="certification-observation-v2" and
         obs.get("product")==product and obs.get("matrix")=="LER" and
         obs.get("sha")==spec["checkout"] and str(obs.get("run"))==str(spec["run"]) and
         str(obs.get("attempt"))=="1" and obs.get("test_exit_code")==0 and
         obs.get("certification_pass_count")==0,"observation identity mismatch")
    need(obs.get("junit_sha256")==sha(members[xml_name]),"JUnit digest mismatch")
    with tempfile.TemporaryDirectory() as temp:
        xml=Path(temp)/"ler.xml"
        xml.write_bytes(members[xml_name])
        actual=report(target,xml,product,spec["checkout"],str(spec["run"]),"1",0,"LER")
        need(actual==obs,"observation reconstruction mismatch")
        actual_review=adjudicate(target,obs,xml,[],[])
        need(actual_review==review,"adjudication reconstruction mismatch")
    ids=[r["id"] for r in obs["rows"]]
    need(len(ids)==len(set(ids))==540 and all(r["certification"]=="REVIEW" for r in obs["rows"]),
         "wrong LER cohort or authority")
    need(review["certification_pass_count"]==0 and review["counts"]=={"REVIEW":540},
         "unexpected proposal in gap-only review")
    return {"counts":obs["counts"],"junit_sha256":obs["junit_sha256"],
            "mapping_sha256":obs["mapping_sha256"],"review_counts":review["counts"],
            "per_id":[{"id":r["id"],"source_sha256":r["source_sha256"],
                       "fixture_row_sha256":r["fixture_row_sha256"],"observation":r["observation"],"tests":r["tests"]}
                      for r in obs["rows"]]}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--target",type=Path,required=True)
    p.add_argument("--product",choices=CONFIG,required=True)
    for key in ("run","job","artifact"):
        p.add_argument("--"+key,type=int,required=True)
    for key in ("head","checkout","event","branch","digest"):
        p.add_argument("--"+key,required=True)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    target=a.target.resolve()
    actual=subprocess.check_output(["git","-C",str(target),"rev-parse","HEAD"],text=True).strip()
    need(actual==a.checkout,"target checkout mismatch")
    sys.path.insert(0,str(target/"scripts/certification"))
    from batch_v2 import report
    from adjudicate import adjudicate
    spec=vars(a)
    repo="c2melendez/precision-lab-"+a.product
    members,digest=verify_provider(repo,spec)
    reconstructed=reconstruct(target,spec,a.product,members,report,adjudicate)
    result={"schema":"sci-ler-archive-integrity-v1","authority":"INTEGRITY_ONLY_NO_PASS_NO_REUSE",
            "repository":repo,"head":a.head,"checkout":a.checkout,"run":a.run,"job":a.job,
            "artifact":a.artifact,"artifact_sha256":digest.removeprefix("sha256:"),
            "archive_bytes_verified":True,"reconstructed":True,"certification_pass_count":0,
            **reconstructed}
    a.output.write_text(json.dumps(result,indent=2,sort_keys=True)+"\n")
    print(json.dumps({k:v for k,v in result.items() if k!="per_id"},sort_keys=True))

if __name__=="__main__":
    main()
