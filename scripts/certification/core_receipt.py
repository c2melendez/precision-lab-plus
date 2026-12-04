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
PROBE_NAME = "sci-frontend-runtime-probe"
PROBE_SCHEMA = "sci-frontend-runtime-probe-v1"
PROBE_STEP = "Publish frontend runtime probe"
PROBE_UPLOAD = "Upload frontend runtime probe"
DEFAULT_WAIT_SECONDS = 90
LITE_MATCHED_WAIT_SECONDS = 210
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


def produce_probe():
    # Early environment hint only. Never a core completion receipt.
    result={"schema":PROBE_SCHEMA,"identity":identity(),
            "repo":os.environ["GITHUB_REPOSITORY"],"run_id":int(os.environ["GITHUB_RUN_ID"]),
            "attempt":int(os.environ["GITHUB_RUN_ATTEMPT"]),"event":os.environ["GITHUB_EVENT_NAME"]}
    Path(PROBE_NAME+".json").write_text(json.dumps(result,sort_keys=True)+"\n")
    print(json.dumps(result,sort_keys=True))


def probe_decision(api,run,expected,repo,event,downloader):
    """Return a scheduling hint, never authority to skip any phase."""
    if run.get("run_attempt")!=1:
        return "UNKNOWN"
    jobs=[j for j in api.jobs(run["id"],1) if j.get("name")=="frontend"]
    if len(jobs)!=1:
        return "UNKNOWN"
    for name in (PROBE_STEP,PROBE_UPLOAD):
        steps=[s for s in jobs[0].get("steps",[]) if s.get("name")==name]
        if len(steps)!=1 or steps[0].get("status")!="completed" or steps[0].get("conclusion")!="success":
            return "UNKNOWN"
    payload=api.get(f"/actions/runs/{run['id']}/artifacts?per_page=100")
    if payload.get("total_count",len(payload["artifacts"]))>len(payload["artifacts"]):
        return "UNKNOWN"
    candidates=[a for a in payload["artifacts"] if a.get("name")==PROBE_NAME]
    if len(candidates)!=1:
        return "UNKNOWN"
    a=candidates[0]
    if a.get("expired") is not False or not 0<a.get("size_in_bytes",0)<=65536:
        return "UNKNOWN"
    data=downloader(a["id"])
    if len(data)>65536 or a.get("digest")!="sha256:"+hashlib.sha256(data).hexdigest():
        return "UNKNOWN"
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        items=z.infolist()
        if len(items)!=1 or items[0].filename!=PROBE_NAME+".json" or items[0].file_size>16384:
            return "UNKNOWN"
        p=json.loads(z.read(items[0]))
    if not isinstance(p,dict) or set(p)!={"schema","identity","repo","run_id","attempt","event"}:
        return "UNKNOWN"
    if any(p.get(k)!=v for k,v in {"schema":PROBE_SCHEMA,"repo":repo,"run_id":run["id"],"attempt":1,"event":event}.items()):
        return "UNKNOWN"
    observed=p["identity"]
    if not isinstance(observed,dict) or set(observed)!=set(expected) or not isinstance(observed.get("runtime"),dict) or set(observed["runtime"])!=set(expected["runtime"]) or not all(observed["runtime"].values()):
        return "UNKNOWN"
    return "MATCH" if observed==expected else "MISMATCH"


def wait_budget(product,hint):
    # Plus CI has an independent long backend job. Do not extend its
    # frontend consumer wait on the basis of Lite timings.
    return LITE_MATCHED_WAIT_SECONDS if product=="lite" and hint=="MATCH" else DEFAULT_WAIT_SECONDS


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
        started=time.monotonic()
        observed_run=None
        hint="UNKNOWN"
        while True:
            runs=query(api,head,event)
            if runs:
                run=runs[0]
                if run["id"]!=observed_run:
                    observed_run=run["id"]
                    hint="UNKNOWN"
                if run.get("run_attempt")!=1:
                    reason="Newest producer is not attempt 1; run native phases."
                    break
                if run.get("status")=="completed":
                    if retrieve(api,run,expected,repo,event,download):
                        origin=str(run["id"])
                        reason="Verified exact CI checkout, phases, provider steps and ZIP digest."
                    else:
                        reason="Completed producer not eligible for exact core reuse; run native phases."
                    break
                if hint=="UNKNOWN":
                    try:
                        hint=probe_decision(api,run,expected,repo,event,download)
                    except Exception as probe_error:
                        print("Runtime probe unavailable:",type(probe_error).__name__)
                if hint=="MISMATCH":
                    reason="Verified early runtime probe differs; execute native phases without further wait."
                    break
            budget=wait_budget(expected["product"],hint)
            if time.monotonic()-started>=budget:
                reason="Producer wait budget exhausted; run native phases."
                break
            time.sleep(min(10,max(0,budget-(time.monotonic()-started))))
        print(json.dumps({"runtime_probe_hint":hint,"producer_run_id":observed_run,
                          "wait_elapsed_seconds":round(time.monotonic()-started,3),
                          "wait_budget_seconds":wait_budget(expected["product"],hint)},sort_keys=True))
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


def shadow_observation(api, expected, repo, event, head, downloader):
    """Plus pilot: one observation, no polling, no skipping native phases.

    A completed frontend job while CI backend is still active is only a
    timing signal. The existing final-receipt contract remains authoritative.
    """
    result={"authority":"SHADOW_ONLY_NO_REUSE_NO_PASS","decision":"RUN_CORE",
            "producer_run_id":None,"receipt_match":False,"frontend_complete":None,
            "producer_complete":None,"reason":"NO_EXACT_PRODUCER"}
    if event not in ("push","pull_request"):
        return dict(result,reason="EXPLICIT_REVALIDATION")
    if expected.get("product")!="plus" or not expected.get("runtime") or not all(expected["runtime"].values()):
        return dict(result,reason="RUNTIME_OR_PRODUCT_UNVERIFIED")
    try:
        runs=query(api,head,event)
        if not runs:return result
        run=runs[0]
        result.update(producer_run_id=run["id"],producer_complete=run["status"]=="completed")
        if run.get("run_attempt")!=1:return dict(result,reason="PRODUCER_NOT_FIRST_ATTEMPT")
        if run.get("status")=="completed" and run.get("conclusion")!="success":
            return dict(result,reason="PRODUCER_NOT_SUCCESS")
        jobs=api.jobs(run["id"],1)
        result["frontend_complete"]=valid_steps(jobs)
        if run.get("status")!="completed":
            return dict(result,reason="PRODUCER_PENDING_FRONTEND_COMPLETE" if result["frontend_complete"] else "PRODUCER_PENDING")
        match=retrieve(api,run,expected,repo,event,downloader)
        return dict(result,receipt_match=match,reason="EXACT_RECEIPT_SHADOW_MATCH" if match else "RECEIPT_UNVERIFIED")
    except Exception as exc:
        return dict(result,reason="OBSERVATION_UNAVAILABLE",error=type(exc).__name__)


def observe():
    # No GITHUB_OUTPUT reuse flag and no new authority. Observe only after
    # the consumer's four original phases have executed.
    result={"authority":"SHADOW_ONLY_NO_REUSE_NO_PASS","decision":"RUN_CORE",
            "receipt_match":False,"reason":"OBSERVATION_UNAVAILABLE"}
    try:
        expected=identity()
        event=os.environ["GITHUB_EVENT_NAME"];repo=os.environ["GITHUB_REPOSITORY"]
        head=event_head(event,expected,os.environ.get("GITHUB_EVENT_PATH",""))
        token=os.environ["GITHUB_TOKEN"]
        def download(artifact):
            return subprocess.check_output(["gh","api",f"repos/{repo}/actions/artifacts/{artifact}/zip"],
                                           env=dict(os.environ,GH_TOKEN=token),timeout=20)
        result=shadow_observation(GitHub(repo,token),expected,repo,event,head,download)
        result["checkout"]=expected["checkout_sha"]
    except Exception as exc:
        result["error"]=type(exc).__name__
    print("SCI_CORE_SHADOW "+json.dumps(result,sort_keys=True),flush=True)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("action",choices=["produce","consume","probe","observe"])
    a=p.parse_args()
    if a.action=="observe":
        observe()
    elif a.action=="probe":
        produce_probe()
    elif a.action=="produce":
        produce()
    else:
        raise SystemExit("Plus core reuse is not activated; use observe")
