"""DEP04: triage verified LER archive against local authority, without granting PASS."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

def sha(data):
    return hashlib.sha256(data).hexdigest()

def triage(rows, specifications, references):
    ids=[r["id"] for r in rows]
    if len(ids)!=len(set(ids)):
        raise ValueError("duplicate evidence ID")
    by={}
    for spec in specifications:
        if spec["matrix"]!="LER" or spec["status"]!="STRUCTURED_SCOPE_VALID_NOT_ACCEPTED":
            continue
        for id_ in spec["ids"]:
            by.setdefault(id_,[]).append(spec)
    result=[]
    for row in rows:
        id_=row["id"]
        contracts=by.get(id_,[])
        if row["observation"]=="FAIL_OBSERVED":
            status="DIAGNOSE_PRODUCT"
        elif row["observation"]!="REVIEW_TEST_OK":
            status="NATIVE_WITNESS_REQUIRED"
        elif len(contracts)>1:
            status="RECONCILE_OVERLAPPING_AUTHORITY"
        elif not contracts:
            status="STRUCTURED_AUTHORITY_REQUIRED"
        else:
            status="REVIEW_CONTRACT_AND_LAYER_RECEIPTS"
        result.append({**row,"status":status,"contract_candidates":contracts,
                       "historical_reference_candidates":references.get(id_,[]),
                       "certification":"REVIEW"})
    return result

def historical_refs(root, ids):
    """Exact mention only; prose is never an approved contract or receipt."""
    found={}
    skipped=[]
    token=re.compile(r"(?<![A-Za-z0-9_-])[A-Z]{2}(?:-[A-Z]{1,3})?-\d{2,3}(?![A-Za-z0-9_-])")
    base=root/"qa/certification"
    for path in sorted(base.rglob("*ACCEPTANCE*.md")):
        rel=path.relative_to(root).as_posix()
        if not path.resolve().is_relative_to(base.resolve()) or path.stat().st_size>2_000_000:
            skipped.append(rel)
            continue
        raw=path.read_bytes()
        try:
            body=raw.decode("utf-8-sig")
        except UnicodeError:
            skipped.append(rel)
            continue
        matches={}
        for n,line in enumerate(body.splitlines(),1):
            for id_ in set(token.findall(line))&ids:
                matches.setdefault(id_,[]).append(n)
        for id_,lines in matches.items():
            found.setdefault(id_,[]).append({"path":rel,"sha256":sha(raw),"lines":lines,
                                             "authority":"REFERENCE_ONLY_NOT_ACCEPTANCE"})
    return found,skipped

def intake(target, archive):
    checkout=subprocess.check_output(["git","-C",str(target),"rev-parse","HEAD"],text=True).strip()
    sys.path.insert(0,str(target/"scripts/certification"))
    from batch_v2 import ler_fixture
    from source_census import census
    source=census(target)
    product=source["product"]
    if not (archive.get("schema")=="sci-ler-archive-integrity-v1"
            and archive.get("authority")=="INTEGRITY_ONLY_NO_PASS_NO_REUSE"
            and archive.get("repository")=="c2melendez/precision-lab-"+product
            and archive.get("checkout")==checkout
            and archive.get("archive_bytes_verified") is True
            and archive.get("reconstructed") is True
            and archive.get("certification_pass_count")==0):
        raise ValueError("archive or checkout identity mismatch")
    fixture,digest=ler_fixture(target)
    expected={r["id"]:sha(json.dumps(r,sort_keys=True,ensure_ascii=False).encode()) for r in fixture}
    rows=archive["per_id"]
    if (len(rows)!=len(expected) or {r["id"] for r in rows}!=set(expected)
        or any(r["source_sha256"]!=digest or r["fixture_row_sha256"]!=expected[r["id"]] for r in rows)
        or dict(Counter(r["observation"] for r in rows))!=archive["counts"]):
        raise ValueError("archive source identity or counts mismatch")
    refs,skipped=historical_refs(target,set(expected))
    authority=source["local_authority_inventory"]
    result=triage(rows,authority["structured_specifications"],refs)
    return {"schema":"sci-adjudication-intake-v1","authority":"TRIAGE_ONLY_NO_PASS_NO_REUSE",
            "repository":archive["repository"],"checkout":checkout,"run":archive["run"],
            "artifact_sha256":archive["artifact_sha256"],"counts":dict(Counter(r["status"] for r in result)),
            "historical_documents_with_exact_mentions":len({d["path"] for docs in refs.values() for d in docs}),
            "positive_ids_with_reference_candidates":sum(r["observation"]=="REVIEW_TEST_OK" and bool(r["historical_reference_candidates"]) for r in result),
            "skipped_historical_documents":skipped,"rows":result,
            "contractual_denominator":None,"certification_pass_count":0}

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--target",type=Path,required=True)
    p.add_argument("--archive",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    result=intake(a.target.resolve(),json.loads(a.archive.read_text()))
    a.output.write_text(json.dumps(result,sort_keys=True,indent=2)+"\n")
    print(json.dumps({k:v for k,v in result.items() if k!="rows"},sort_keys=True))
