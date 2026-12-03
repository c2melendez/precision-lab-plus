"""Reconstruct the source census from the nine immutable matrices.

Diagnostic inventory only. Historical PASS_SCOPED labels, JUnit counts,
and this census cannot authorize a contractual denominator or PASS.
No new state ledger is written.
"""
import argparse
from collections import Counter
import gzip
import hashlib
import json
from pathlib import Path
import re
from batch_v2 import ROOT, sources, LER_MANIFEST
from adjudicate import validate_contract

EXPECTED={"IN625":625,"IN309":309,"AS114":114,"AS229":229,"TR324":324,
          "LER":540,"MV153":153,"EDCX":638,"GR519":519}
# Exact first-cell case identifiers; do not expand range text or prose mentions.
ROW=re.compile(r"^\s*\|\s*(?:\x60|\*\*)?([A-Z][A-Z0-9]*(?:-[A-Z0-9]+)*-\d{2,3})(?:\x60|\*\*)?\s*\|")
HEADING=re.compile(r"^\s*#{1,6}\s+(.+?)\s*$")
EXAMPLE_HEADING="Plantilla de registro de resultados (copiar y completar)"
EXAMPLE_IDS={"IN625":{"EN-EX-01","EN-TC-01","EN-RE-01"},
             "GR519":{"GA-01","GP-01","SR-01"}}

def sha(data):
    return hashlib.sha256(data).hexdigest()

def scan_text(text):
    rows=[]
    heading=""
    for lineno,line in enumerate(text.splitlines(),1):
        if (m:=HEADING.match(line)):
            heading=m.group(1)
        if (m:=ROW.match(line)):
            rows.append({"id":m.group(1),"line":lineno,"heading":heading,
                         "row_sha256":sha(line.encode("utf-8")),
                         "recording_example":heading==EXAMPLE_HEADING})
    return rows


def family(id_):
    return id_.rsplit("-",1)[0]

def mapped_ler_ids(manifest):
    """Both native manifest shapes; no claim of executed or accepted IDs."""
    ids=[]
    for suite in manifest.values():
        if isinstance(suite,dict):
            for native in suite.values():
                if not isinstance(native,list):
                    raise ValueError("Invalid native manifest entries")
                ids.extend(native)
        elif isinstance(suite,list):
            ids.extend(suite)
        else:
            raise ValueError("Invalid native manifest shape")
    if len(ids)!=len(set(ids)):
        raise ValueError("Duplicate native witness ID")
    return set(ids)

def authority_census(root,product,verified,source_ids):
    """Inspect existing local specifications, never infer authority from filenames.

    Historical prose decisions are counted as documents to reconcile, not PASS.
    Structured specs are syntax/scope checked only; approval and evidence
    authenticity remain separate. Global contractual scope stays unknown.
    """
    base=root/"qa/certification"
    specs=[]
    unreadable=[]
    for path in sorted(base.rglob("*.json")):
        rel=path.relative_to(root).as_posix()
        try:
            if path.stat().st_size>2_000_000:
                unreadable.append({"path":rel,"reason":"size_bound"})
                continue
            data=json.loads(path.read_text(encoding="utf-8"))
        except (OSError,UnicodeError,json.JSONDecodeError):
            unreadable.append({"path":rel,"reason":"unreadable_json"})
            continue
        if not isinstance(data,dict) or data.get("schema")!="scientific-acceptance-spec-v1":
            continue
        row={"path":rel,"sha256":sha(path.read_bytes()),"matrix":data.get("matrix"),
             "product":data.get("product"),"acceptance_revision":data.get("acceptance_revision")}
        try:
            key=data["matrix"]
            if key not in verified or data.get("product")!=product:
                raise ValueError("Foreign product or unknown matrix")
            layers,gates=validate_contract(root,dict(data,path=rel,sha256=row["sha256"]),
                                           key,product,verified[key]["sha256"])
            ids=set(data["ids"])
            if not ids<=source_ids[key]:
                raise ValueError("IDs outside frozen source")
            row.update(status="STRUCTURED_SCOPE_VALID_NOT_ACCEPTED",ids=sorted(ids),
                       required_layers=sorted(layers),required_gates=sorted(gates))
        except (ValueError,KeyError,TypeError) as exc:
            row.update(status="REVIEW_REQUIRED",reason=str(exc))
        specs.append(row)
    membership={}
    for spec in specs:
        if spec["status"]=="STRUCTURED_SCOPE_VALID_NOT_ACCEPTED":
            for id_ in spec["ids"]:
                membership.setdefault((spec["matrix"],id_),[]).append(spec["path"])
    overlap=[{"matrix":key[0],"id":key[1],"specifications":paths}
             for key,paths in sorted(membership.items()) if len(paths)>1]
    return {"authority":"SCOPE_INVENTORY_ONLY_NO_PASS",
            "structured_specifications":specs,"structured_scoped_source_ids":len(membership),
            "overlapping_structured_ids":overlap,
            "historical_acceptance_named_documents":len(list(base.rglob("*ACCEPTANCE*.md"))),
            "unreadable_json":unreadable,"contractual_scope_complete":None}

def census(root):
    verified=sources(root)
    base=root/"qa/certification/legacy_sources"
    groups={}
    all_cases=[]
    source_ids={}
    spellings={}
    mapped=mapped_ler_ids(LER_MANIFEST)
    for key,meta in sorted(verified.items()):
        raw=gzip.decompress((base/meta["file"]).read_bytes())
        rows=scan_text(raw.decode("utf-8-sig"))
        cases=[row for row in rows if not row["recording_example"]]
        duplicates=sorted(k for k,n in Counter(r["id"] for r in cases).items() if n>1)
        example_ids=[r["id"] for r in rows if r["recording_example"]]
        expected_examples=EXAMPLE_IDS.get(key,set())
        example_scope_ok=(len(example_ids)==len(expected_examples) and set(example_ids)==expected_examples and expected_examples<={r["id"] for r in cases})
        groups[key]={"source_sha256":meta["sha256"],"raw_id_rows":len(rows),
                     "candidate_case_rows":len(cases),"unique_candidate_ids":len({r["id"] for r in cases}),
                     "expected_source_rows":EXPECTED[key],"duplicates":duplicates,
                     "example_scope_ok":example_scope_ok,
                     "examples":[r for r in rows if r["recording_example"]],
                     "first_rows":rows[:2],"last_rows":rows[-2:]}
        source_ids[key]={r["id"] for r in cases}
        families=Counter(family(r["id"]) for r in cases)
        groups[key]["source_families"]={name:{"source_cases":n,"declared_native_witnesses":None,
                                                "contractual_accepted":None}
                                        for name,n in sorted(families.items())}
        if key=="LER":
            if not mapped<=source_ids[key]:
                raise ValueError("LER manifest outside frozen source")
            for name,record in groups[key]["source_families"].items():
                record["declared_native_witnesses"]=sum(family(id_)==name for id_ in mapped)
                record["without_declared_witness"]=record["source_cases"]-record["declared_native_witnesses"]
            groups[key]["declared_native_witnesses"]=len(mapped)
            groups[key]["without_declared_witness"]=len(source_ids[key]-mapped)
        for row in cases:
            spellings.setdefault(row["id"],set()).add(key)
            all_cases.append([key,row["id"],meta["sha256"],row["row_sha256"]])
    raw_count=sum(g["raw_id_rows"] for g in groups.values())
    candidate_count=sum(g["candidate_case_rows"] for g in groups.values())
    valid=(raw_count==3457 and candidate_count==3451 and
           all(g["candidate_case_rows"]==g["expected_source_rows"] and not g["duplicates"] and g["example_scope_ok"] for g in groups.values()))
    product="plus" if (root/"backend/app").is_dir() else "lite"
    collisions=[{"id":id_,"matrices":sorted(keys)} for id_,keys in sorted(spellings.items()) if len(keys)>1]
    return {"schema":"sci-source-census-v1","authority":"DIAGNOSTIC_ONLY_NO_PASS",
            "status":"SOURCE_CENSUS_RECONSTRUCTED" if valid else "SOURCE_CENSUS_REVIEW_REQUIRED",
            "raw_id_table_rows":raw_count,"candidate_case_rows":candidate_count,
            "candidate_cohort_sha256":sha(json.dumps(sorted(all_cases),separators=(",",":")).encode()),
            "product":product,"matrices":groups,
            "namespaced_unique_source_ids":len({(x[0],x[1]) for x in all_cases}),
            "cross_matrix_id_collisions":collisions,
            "local_authority_inventory":authority_census(root,product,verified,source_ids),
            "contractual_denominator":None,"contractual_pass_count":None,
            "global_percentage":None,"net_accepted_delta":None}

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    result=census(ROOT)
    a.output.write_text(json.dumps(result,indent=2,sort_keys=True)+"\n")
    print(json.dumps(result,sort_keys=True))
    if result["status"]!="SOURCE_CENSUS_RECONSTRUCTED":
        raise SystemExit(1)

if __name__=="__main__":
    main()
