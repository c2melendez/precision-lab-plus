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
from batch_v2 import ROOT, sources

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

def census(root):
    verified=sources(root)
    base=root/"qa/certification/legacy_sources"
    groups={}
    all_cases=[]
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
        for row in cases:
            all_cases.append([key,row["id"],meta["sha256"],row["row_sha256"]])
    raw_count=sum(g["raw_id_rows"] for g in groups.values())
    candidate_count=sum(g["candidate_case_rows"] for g in groups.values())
    valid=(raw_count==3457 and candidate_count==3451 and
           all(g["candidate_case_rows"]==g["expected_source_rows"] and not g["duplicates"] and g["example_scope_ok"] for g in groups.values()))
    return {"schema":"sci-source-census-v1","authority":"DIAGNOSTIC_ONLY_NO_PASS",
            "status":"SOURCE_CENSUS_RECONSTRUCTED" if valid else "SOURCE_CENSUS_REVIEW_REQUIRED",
            "raw_id_table_rows":raw_count,"candidate_case_rows":candidate_count,
            "candidate_cohort_sha256":sha(json.dumps(sorted(all_cases),separators=(",",":")).encode()),
            "matrices":groups,"contractual_denominator":None,"contractual_pass_count":None,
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
