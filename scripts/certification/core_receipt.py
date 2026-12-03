"""SCI-DEP-03: exact checkout frontend core receipts, not certification.

The CI producer must run the same frontend-runner phases on the same
checkout. A consumer can omit ONLY those phases after checking the
provider's successful job steps and downloaded artifact bytes. Missing,
ambiguous, stale, failed, or skipped evidence forces fresh execution.
"""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import time
import urllib.parse
import zipfile
from ci_guard import GitHub

NAME = "sci-frontend-core-receipt"
PHASES = ("Install dependencies","Typecheck","Unit and parity tests","Production build")
ROOT = Path(__file__).resolve().parents[2]
RECEIPT_STEP = "Publish exact frontend core receipt"
UPLOAD_STEP = "Upload exact frontend core receipt"


def file_hash(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def checkout():
    sha=subprocess.check_output(["git","-C",str(ROOT),"rev-parse","HEAD"],text=True).strip()
    if not re.fullmatch(r"[0-9a-f]{40}",sha):
        raise ValueError("Invalid actual checkout")
    return sha


def identity():
    front = ROOT/"frontend" if (ROOT/"frontend/package-lock.json").is_file() else ROOT
    return {"checkout_sha":checkout(),
            "product":"plus" if front!=ROOT else "lite",
            "runner_sha256":file_hash(ROOT/"scripts/certification/frontend-runner.sh"),
            "package_sha256":file_hash(front/"package.json"),
            "lock_sha256":file_hash(front/"package-lock.json"),
            "phases":["install","typecheck","test","build"],
            "runtime":{"node":subprocess.check_output(["node","--version"],text=True).strip(),
                       "npm":subprocess.check_output(["npm","--version"],text=True).strip(),
                       "os":os.environ.get("RUNNER_OS",""),
                       "arch":os.environ.get("RUNNER_ARCH",""),
                       "image_os":os.environ.get("ImageOS",""),
                       "image_version":os.environ.get("ImageVersion","")}}


def produce():
    # Called after every mandatory phase, with no continue-on-error.
    result={"schema":"sci-frontend-core-v1","identity":identity(),
            "repo":os.environ["GITHUB_REPOSITORY"],"run_id":int(os.environ["GITHUB_RUN_ID"]),
            "attempt":int(os.environ["GITHUB_RUN_ATTEMPT"]),
            "event":os.environ["GITHUB_EVENT_NAME"]}
    Path("sci-frontend-core-receipt.json").write_text(json.dumps(result,sort_keys=True)+"\n")
    print(json.dumps(result,sort_keys=True))


def valid_steps(jobs):
    matching=[j for j in jobs if j.get("name")=="frontend"]
    if len(matching)!=1:
        return False
    job=matching[0]
    if job.get("status")!="completed" or job.get("conclusion")!="success":
        return False
    for name in (*PHASES,RECEIPT_STEP,UPLOAD_STEP):
        steps=[s for s in job.get("steps",[]) if s.get("name")==name]
        if len(steps)!=1 or steps[0].get("status")!="completed" or steps[0].get("conclusion")!="success":
            return False
    return True


def verify_zip(data, artifact, run, expected, repo, event):
    if artifact.get("expired") is not False or artifact.get("name")!=NAME:
        return False
    if len(data)>65536 or artifact.get("digest")!="sha256:"+hashlib.sha256(data).hexdigest():
        return False
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        items=z.infolist()
        if len(items)!=1 or items[0].filename!="sci-frontend-core-receipt.json" or items[0].file_size>16384:
            return False
        receipt=json.loads(z.read(items[0]))
    return receipt=={"schema":"sci-frontend-core-v1","identity":expected,"repo":repo,
                     "run_id":run["id"],"attempt":1,"event":event}


def event_head(event, expected, event_path):
    if event in ("push","workflow_dispatch"):
        return expected["checkout_sha"]
    if event=="pull_request":
        data=json.loads(Path(event_path).read_text())
        pr=data["pull_request"]
        if pr["head"]["repo"]["full_name"]!=os.environ["GITHUB_REPOSITORY"]:
            raise ValueError("Fork PR is not eligible for cross-workflow reuse")
        head=pr["head"]["sha"]
        if not re.fullmatch(r"[0-9a-f]{40}",head):
            raise ValueError("Invalid source SHA")
        return head
    raise ValueError("Unsupported event")


def query(api, head, event):
    q=urllib.parse.urlencode({"head_sha":head,"event":event,"per_page":100})
    data=api.get("/actions/workflows/ci.yml/runs?"+q)
    runs=data["workflow_runs"]
    # Bounded retrieval; ambiguous histories cause a fresh run.
    if data.get("total_count",len(runs))>len(runs):
        raise ValueError("Incomplete CI history")
    return sorted((r for r in runs if r.get("head_sha")==head and r.get("event")==event),
                  key=lambda r:(r["created_at"],r["id"]),reverse=True)


def retrieve(api, run, expected, repo, event, downloader):
    if run.get("run_attempt")!=1 or run.get("status")!="completed" or run.get("conclusion")!="success":
        return False
    if not valid_steps(api.jobs(run["id"],1)):
        return False
    payload=api.get(f"/actions/runs/{run['id']}/artifacts?per_page=100")
    if payload.get("total_count",len(payload["artifacts"]))>len(payload["artifacts"]):
        return False
    artifacts=[a for a in payload["artifacts"] if a.get("name")==NAME]
    if len(artifacts)!=1 or artifacts[0].get("size_in_bytes",0)>65536:
        return False
    a=artifacts[0]
    return verify_zip(downloader(a["id"]),a,run,expected,repo,event)


def consume():
    reason="No verified CI core receipt; run native phases."
    origin=""
    try:
        expected=identity()
        if not all(expected["runtime"].values()):
            raise ValueError("Runner runtime or image identity incomplete")
        event=os.environ["GITHUB_EVENT_NAME"]
        repo=os.environ["GITHUB_REPOSITORY"]
        # Manual certification must revalidate, not reuse a different workflow.
        if event=="workflow_dispatch":
            raise ValueError("Explicit revalidation requires execution")
        head=event_head(event,expected,os.environ.get("GITHUB_EVENT_PATH",""))
        token=os.environ["GITHUB_TOKEN"]
        api=GitHub(repo,token)
        def download(artifact):
            env=dict(os.environ,GH_TOKEN=token)
            return subprocess.check_output(["gh","api",f"repos/{repo}/actions/artifacts/{artifact}/zip"],
                                           env=env,timeout=20)
        # Bound waiting and never use an older green across a newer failure.
        # For PRs, head_sha locates the run only; receipt proves actual merge SHA.
        deadline=time.monotonic()+90
        while True:
            runs=query(api,head,event)
            if runs and runs[0].get("status")=="completed":
                if retrieve(api,runs[0],expected,repo,event,download):
                    origin=str(runs[0]["id"])
                    reason="Verified exact CI checkout, phases, provider steps and ZIP digest."
                break
            if time.monotonic()>=deadline:
                break
            time.sleep(10)
    except Exception as e:
        print("Core receipt unavailable:",type(e).__name__)
    data={"reuse":str(bool(origin)).lower(),"origin_run_id":origin}
    with open(os.environ["GITHUB_OUTPUT"],"a") as f:
        for k,v in data.items():
            f.write(f"{k}={v}\n")
    print(json.dumps(dict(data,reason=reason),sort_keys=True))
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"],"a") as f:
            f.write(f"\n### Frontend core receipt\nDecision: **{'REUSE_CORE' if origin else 'RUN_CORE'}**. Origin: {origin or 'none'}. {reason} Not a certification decision.\n")


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("action",choices=["produce","consume"])
    a=p.parse_args()
    produce() if a.action=="produce" else consume()
