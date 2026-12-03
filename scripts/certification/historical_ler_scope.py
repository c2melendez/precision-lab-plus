"""Recover historical LER evaluation decisions from native immutable continuity.
No current acceptance, no reuse, no new ledger. Provider metadata is not logs.
"""
import argparse
from collections import Counter
import gzip
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
from ler_archive_verify import get_bytes

COHORT={"L":(229,14),"E":(230,14),"R":(231,14),"M":(234,13),"T":(235,12)}
PINS={"lite":("86826905b17e2170def5f267631f2f4d22da06f7","1d759cd95ecd9b93321fdc0dc9139c53d4e12fb8"),
      "plus":("2d8b1505bb567d8c7c2f3a0b0ad77fc7cc76c7a7","2af4e4effdb837d5f15cc7c7f6eca5782c3c245f")}
SOURCE="qa/certification/legacy_sources/matriz_log_exp_radicales.md.gz"
SOURCE_DIGEST="bb7030e28f11b2bfb61b6c7d64e3d4e1c758702cc15d2d0cffc0304433fd4912"

def require(ok,message):
    if not ok:
        raise ValueError(message)

def sha(data):
    return hashlib.sha256(data).hexdigest()

def project(ledger,product,source_ids,provider):
    repo="c2melendez/precision-lab-"+product
    require(ledger.get("repository")==repo and ledger.get("revision")==235
            and ledger.get("global_certification")=="OPEN","wrong historical authority")
    rows=[]
    groups=[]
    for family,(rev,count) in COHORT.items():
        key=f"ev_{family.lower()}_closure_r{rev}"
        record=ledger[key]
        require(record.get("status")=="PASS_SCOPED_BILATERAL"
                and record.get("global_certification")=="OPEN"
                and record.get("scope","").startswith(f"EV-{family}-01..{count:02d} ")
                and record["scope"].endswith("(matriz_log_exp_radicales)"),"historical scope mismatch")
        expected=record["technical_sha_by_repo"][repo]
        require(re.fullmatch(r"[0-9a-f]{40}",expected),"invalid technical SHA")
        ids=[f"EV-{family}-{n:02d}" for n in range(1,count+1)]
        require(set(ids)<=source_ids,"historical range outside source")
        local=[]
        seen=set()
        for run in record["runs"]:
            prefix="https://github.com/"+repo+"/actions/runs/"
            url=run.get("url","")
            if not url.startswith(prefix):
                continue
            run_id=run["run_id"]
            require(type(run_id) is int and run_id>0 and url==prefix+str(run_id)
                    and run_id not in seen and run.get("head_sha")==expected
                    and run.get("head_sha_matches") is True
                    and run.get("status")=="completed" and run.get("conclusion")=="success",
                    "inconsistent historical run")
            seen.add(run_id)
            current=provider(repo,run_id)
            verified=(current.get("id")==run_id and current.get("head_sha")==expected
                      and current.get("status")=="completed" and current.get("conclusion")=="success"
                      and current.get("run_attempt")==1
                      and (current.get("repository") or {}).get("full_name")==repo)
            local.append({"gate":run["gate"],"run_id":run_id,
                          "provider_metadata_verified":verified,
                          "provider_attempt":current.get("run_attempt"),
                          "logs_reviewed_in_this_run":False})
        require(local and any(r["gate"]=="cumulative" for r in local),"no local cumulative reference")
        group={"record_key":key,"record_sha256":sha(json.dumps(record,sort_keys=True,ensure_ascii=False).encode()),
               "historical_status":record["status"],"historical_technical_sha":expected,
               "scope":record["scope"],"ids":ids,"local_runs":local,
               "historical_notes":{k:record[k] for k in ("scope_notes","declared_conventions","oracles") if k in record},
               "metadata_verified":all(r["provider_metadata_verified"] for r in local)}
        groups.append(group)
        rows.extend({"id":id_,"record_key":key,"record_sha256":group["record_sha256"],
                     "historical_status":record["status"],"historical_technical_sha":expected,
                     "status":"HISTORICAL_SCOPED_REFERENCE_REVIEW_CURRENT"} for id_ in ids)
    require(len(rows)==len({r["id"] for r in rows})==67,"historical cohort overlap")
    return rows,groups

def provider(repo,run_id):
    try:
        return json.loads(get_bytes(repo,f"actions/runs/{run_id}"))
    except (OSError,ValueError):
        return {}

def checkout(path):
    return subprocess.check_output(["git","-C",str(path),"rev-parse","HEAD"],text=True).strip()

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--product",choices=PINS,required=True)
    p.add_argument("--history",type=Path,required=True)
    p.add_argument("--target",type=Path,required=True)
    p.add_argument("--archive",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    history=a.history.resolve()
    target=a.target.resolve()
    commit,blob=PINS[a.product]
    require(checkout(history)==commit,"history checkout mismatch")
    ledger_raw=(history/"qa/certification/continuity.json").read_bytes()
    actual_blob=hashlib.sha1(b"blob "+str(len(ledger_raw)).encode()+b"\x00"+ledger_raw).hexdigest()
    require(actual_blob==blob,"history blob mismatch")
    require(sha(gzip.decompress((history/SOURCE).read_bytes()))==SOURCE_DIGEST
            and sha(gzip.decompress((target/SOURCE).read_bytes()))==SOURCE_DIGEST,"source changed")
    sys.path.insert(0,str(target/"scripts/certification"))
    from batch_v2 import ler_fixture
    fixture,digest=ler_fixture(target)
    expected={r["id"]:sha(json.dumps(r,sort_keys=True,ensure_ascii=False).encode()) for r in fixture}
    archive=json.loads(a.archive.read_text())
    repo="c2melendez/precision-lab-"+a.product
    require(archive.get("repository")==repo and archive.get("checkout")==checkout(target)
            and archive.get("schema")=="sci-ler-archive-integrity-v1"
            and archive.get("archive_bytes_verified") is True and archive.get("reconstructed") is True
            and archive.get("certification_pass_count")==0,"wrong current archive")
    observed=archive["per_id"]
    require(len(observed)==len(expected)==540 and {r["id"] for r in observed}==set(expected)
            and all(r["source_sha256"]==digest and r["fixture_row_sha256"]==expected[r["id"]] for r in observed)
            and dict(Counter(r["observation"] for r in observed))==archive["counts"],"archive scope mismatch")
    rows,groups=project(json.loads(ledger_raw),a.product,set(expected),provider)
    by_id={r["id"]:r for r in observed}
    for row in rows:
        row["current_observation"]=by_id[row["id"]]["observation"]
        row["fixture_row_sha256"]=expected[row["id"]]
        row["certification"]="REVIEW"
    result={"schema":"sci-historical-scope-reconciliation-v1",
            "authority":"HISTORICAL_REFERENCE_ONLY_NO_PASS_NO_REUSE","repository":repo,
            "historical_commit":commit,"historical_blob":blob,"source_sha256":digest,
            "current_checkout":checkout(target),"current_run":archive["run"],
            "current_artifact_sha256":archive["artifact_sha256"],"historical_scoped_ids":len(rows),
            "historical_scoped_positive_now":sum(r["current_observation"]=="REVIEW_TEST_OK" for r in rows),
            "historical_groups_metadata_verified":sum(g["metadata_verified"] for g in groups),
            "historical_runs_metadata_verified":sum(r["provider_metadata_verified"] for g in groups for r in g["local_runs"]),
            "historical_runs_total":sum(len(g["local_runs"]) for g in groups),
            "other_source_ids":540-len(rows),"contractual_denominator":None,"certification_pass_count":0,
            "groups":groups,"rows":rows}
    a.output.write_text(json.dumps(result,sort_keys=True,indent=2)+"\n")
    print(json.dumps({k:v for k,v in result.items() if k not in ("groups","rows")},sort_keys=True))

if __name__=="__main__":
    main()
