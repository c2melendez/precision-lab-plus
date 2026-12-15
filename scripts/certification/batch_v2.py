"""MV153, TR324 and LER frozen-source checks and per-ID observations, never PASS."""
import argparse
import gzip
import hashlib
import json
import re
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
COUNTS = dict(A=25,B=22,C=19,D=17,E=12,F=17,G=22,H=12,J=7)
ID_RE = re.compile(r"(?<![A-Za-z0-9])MV[-_]([A-HJ])[-_](\d{2})(?![A-Za-z0-9])", re.I)

def sha(data):
    return hashlib.sha256(data).hexdigest()

def sources(root):
    base = root / "qa/certification/legacy_sources"
    manifest = json.loads((base/"MANIFEST.json").read_text(encoding="utf-8"))
    expected = {"IN625","IN309","AS114","AS229","TR324","LER","MV153","EDCX","GR519"}
    if len(manifest)!=9 or {r["key"] for r in manifest}!=expected:
        raise ValueError("unexpected source inventory")
    result = {}
    for item in manifest:
        name = item["canonical_gz"]
        if Path(name).name!=name:
            raise ValueError("invalid source path")
        raw = gzip.decompress((base/name).read_bytes())
        if sha(raw)!=item["sha256_raw"] or len(raw)!=item["bytes_raw"]:
            raise ValueError("source mismatch: "+name)
        result[item["key"]] = {"file":name,"sha256":sha(raw),"bytes":len(raw)}
    return result

def fixture(root):
    data = (root/"qa/certification/matrices_ejecutables.jsonl").read_bytes()
    rows = [json.loads(line) for line in data.decode("utf-8-sig").splitlines() if line.strip()]
    expected = {f"MV-{s}-{i:02d}" for s,n in COUNTS.items() for i in range(1,n+1)}
    if len(rows)!=153 or {r["id"] for r in rows}!=expected:
        raise ValueError("missing or duplicate MV153 IDs")
    for r in rows:
        if r["seccion"]!=r["id"].split("-")[1] or not r["entrada"] or not r["esperado"]:
            raise ValueError("invalid row: "+r["id"])
    return rows, sha(data)

TR_ID = re.compile(r"(?<![A-Za-z0-9])(?:TRIG[-_])?((?:EV|EC|IN|LM|DV|IT|ID|CL|GR)[-_](?:(?:HI|D|I|H)[-_]?)?\d{2})(?![A-Za-z0-9])", re.I)
TR_ROW = re.compile(r"^\s*\|\s*`?([A-Z]{2}(?:-[A-Z]{1,3})?-\d{2})`?\s*\|")

def trig_fixture(root):
    path = root / "qa/certification/legacy_sources/ejercicios_trigonometria.md.gz"
    raw = gzip.decompress(path.read_bytes())
    rows = []
    for line in raw.decode("utf-8-sig").splitlines():
        match = TR_ROW.match(line)
        if match:
            case = match.group(1)
            rows.append({"id":case,"operacion":case.rsplit("-",1)[0],
                         "source_row":line})
    if len(rows)!=324 or len({r["id"] for r in rows})!=324:
        raise ValueError(f"TR324 source inventory mismatch: {len(rows)} rows, {len({r['id'] for r in rows})} unique")
    return rows,sha(raw)


# Exact pytest suite/function/ID manifest. Only reviewed native HTTP witnesses.
# Do not infer coverage from a range, source-only test or another matrix's IDs.
LER_MANIFEST = {
    "test_ler_derivatives_mrt": {"test_literal_derivative": ["DV-M-01","DV-M-02","DV-M-03","DV-M-04","DV-M-05","DV-M-06","DV-M-07","DV-M-09","DV-M-10","DV-R-01","DV-R-03","DV-R-04","DV-R-05","DV-R-07","DV-R-08","DV-T-01","DV-T-02","DV-T-03","DV-T-04","DV-T-05","DV-T-06","DV-T-07","DV-T-08","DV-T-09","DV-T-10","DV-T-11","DV-T-12","DV-T-14","DV-T-15"]},
    "test_ler_derivatives_le": {"test_literal_derivative": ["DV-L-01","DV-L-03","DV-L-04","DV-L-05","DV-L-06","DV-L-07","DV-L-08","DV-L-09","DV-L-10","DV-L-11","DV-L-12","DV-L-13","DV-E-01","DV-E-03","DV-E-04","DV-E-05","DV-E-06","DV-E-07","DV-E-08","DV-E-09","DV-E-10"]},
    "test_log_matrix_ev_l01_l14": {"test_ev_case": [f"EV-L-{i:02d}" for i in range(1,15)]},
    "test_log_exp_matrix_ev_e01_l14": {"test_ev_case": [f"EV-E-{i:02d}" for i in range(1,15)]},
    "test_log_exp_matrix_ev_m01_l13": {"test_ev_case": [f"EV-M-{i:02d}" for i in range(1,14)]},
    "test_log_exp_matrix_ev_t01_l12": {"test_ev_case": [f"EV-T-{i:02d}" for i in range(1,13)]},
    "test_radical_matrix_ev_r01_l14": {"test_ev_case": [f"EV-R-{i:02d}" for i in range(1,15)]},
    "test_ler_ec_l_native": {
        "test_exact": [f"EC-L-{i:02d}" for i in range(1,10)],
        "test_transcendental": ["EC-L-11","EC-L-12"],
        "test_ec_l_10_restricted_identity": ["EC-L-10"],
    },
    "test_ler_ec_e_native": {
        "test_native_real_root_contract": [f"EC-E-{i:02d}" for i in range(1,16)],
        "test_mixed_exact_real_roots": [f"EC-M-{i:02d}" for i in range(1,12)],
        "test_ec_m_12_restricted_inverse_identity": ["EC-M-12"],
        "test_ec_m_13_positive_minimum": ["EC-M-13"],
        "test_ec_m_14_unique_negative_root": ["EC-M-14"],
        "test_mixed_system_complete_real_tuples": [f"EC-M-{i:02d}" for i in range(15,19)],
        "test_radical_native_exact_roots": [f"EC-R-{i:02d}" for i in range(1,11)],
        "test_ec_r_11_principal_range": ["EC-R-11"],
        "test_ec_t_scalar_exact": ["EC-T-07","EC-T-08","EC-T-11"],
        "test_ec_t_06_cos_fixed_point": ["EC-T-06"],
        "test_ec_t_09_hyperbolic_identity": ["EC-T-09"],
        "test_ec_t_interval_http": ["EC-T-01","EC-T-02","EC-T-03","EC-T-04","EC-T-05","EC-T-10","EC-T-12"],
        "test_ler_in_le_http": [f"IN-L-{i:02d}" for i in range(1,10)] + [f"IN-E-{i:02d}" for i in range(1,11)],
        "test_ler_in_rmt_http": [f"IN-{family}-{i:02d}" for family,n in (("R",9),("M",9),("T",7)) for i in range(1,n+1)],
        "test_ler_lm_mt2_http": [f"LM-M-{i:02d}" for i in (4,5,14)] + [f"LM-T-{i:02d}" for i in (4,6,8,9,10,11,12,13,14,15,18,19)],
        "test_ler_lm_mt_http": [f"LM-M-{i:02d}" for i in (1,2,6,7,8,9,17,18)] + [f"LM-T-{i:02d}" for i in (1,2,3,5,7,16,17,20)],
        "test_ler_lm_le_r_http": [f"LM-{family}-{i:02d}" for family,n in (("L",15),("E",17),("R",15)) for i in range(1,n+1) if not (family=="E" and i in (2,5))],

    },
}
LER_ROW = re.compile(r"^\s*\|\s*\x60?([A-Z]{2}(?:-[A-Z]{1,3})?-\d{2,3})\x60?\s*\|")
LER_CASE = re.compile(r"^(test_[a-z0-9_]+)(?:\[([A-Z]{2}(?:-[A-Z]{1,3})?-\d{2,3})\])?$")

def ler_fixture(root):
    path = root / "qa/certification/legacy_sources/matriz_log_exp_radicales.md.gz"
    raw = gzip.decompress(path.read_bytes())
    rows = []
    for line in raw.decode("utf-8-sig").splitlines():
        match = LER_ROW.match(line)
        if match:
            case = match.group(1)
            rows.append({"id":case,"operacion":case.rsplit("-",1)[0],"source_row":line})
    if len(rows)!=540 or len({r["id"] for r in rows})!=540:
        raise ValueError("LER source inventory mismatch")
    declared = [i for suite in LER_MANIFEST.values() for ids in suite.values() for i in ids]
    if len(declared)!=len(set(declared)) or not set(declared)<={r["id"] for r in rows}:
        raise ValueError("invalid LER witness manifest: duplicate or unknown ID")
    return rows,sha(raw)

def ler_matches(case, ids):
    classname = case.get("classname","")
    # Native pytest classname is tests.test_... (or bare module); no suffix guessing.
    module = classname.removeprefix("tests.")
    manifest = LER_MANIFEST.get(module,{})
    match = LER_CASE.fullmatch(case.get("name",""))
    if not match:
        return set()
    function, param = match.groups()
    allowed = manifest.get(function,[])
    single = len(allowed)==1 and function.startswith("test_"+allowed[0].lower().replace("-","_")+"_")
    if param:
        return {param} if not single and param in allowed and param in ids else set()
    # Only explicit frozen single-ID names, not an unparameterized batch.
    if single:
        return set(allowed) & set(ids)
    return set()

def trig_matches(name, ids):
    # Normalize only explicit IDs. Never expand ranges or infer from filenames.
    result=set()
    for m in TR_ID.finditer(name):
        token=m.group(1).upper().replace("_","-")
        token=re.sub(r"([A-Z])(\d{2})$",r"\1-\2",token)
        if token in ids:
            result.add(token)
    return result

def trig_context(case, leaf, ids):
    """Candidate attribution only; a single-case suite is not an acceptance oracle."""
    # Batch ranges in Python leaf names are not single-case evidence.
    # Preserve individual pytest parameters with an explicit ID.
    if re.search(r"\d{2}(?:_to_|_through_|\.{2}|–|—)\d{2}", leaf, re.I):
        direct = set()
    else:
        direct = trig_matches(leaf, ids)
    name = case.get("name", "")
    classname = case.get("classname", "")
    # Only exact, single-case suite filenames; never expand a range or batch.
    match = re.fullmatch(r"(?:tests[/.])?(?:test_trigonometry_|trigonometry)(EV|EC|IN|LM|DV|IT|ID|CL|GR)[_-]?(HI|D|I|H)?[_-]?(\d{2})(?:_matrix_latex|\.audit\.test\.ts)?", classname, re.I)
    suite = set()
    if match:
        candidate = "-".join(v.upper() for v in match.groups() if v)
        if candidate in ids:
            suite.add(candidate)
    if " > " in name:
        group = name.rsplit(" > ",1)[0]
        # Range summaries (including abbreviated endpoints) are not unique.
        if not re.search(r"\.\.|through|to\d|–|—|\bto\b",group,re.I):
            suite |= trig_matches(group, ids)
    if direct:
        # A single-case context cannot silently contradict the explicit ID.
        if len(suite)==1 and direct!=suite:
            return set(), "conflicting_case_identity"
        return direct, "explicit_leaf"
    return suite, "single_case_context"

def product_is_vitest(case):
    return case.get("classname", "").endswith(".audit.test.ts")

# Exact, reviewed native groups. A group result is an observation, never PASS.
MV_NATIVE_GROUPS = {
    ("tests.test_matrices_mv_d01_l17", "test_mv_d_rref_rows_are_exact"): {"MV-D-14", "MV-D-15"},
    ("tests.test_matrices_mv_d01_l17", "test_mv_d_lu_is_verified_without_pivoting"): {"MV-D-16"},
    ("tests.test_matrices_mv_d01_l17", "test_mv_d_gram_schmidt_is_orthogonal_without_normalizing"): {"MV-D-17"},
    ("tests.test_matrices_mv_g01_l22", "test_mv_g_03_04_cross[MV-G-03-expected_cells0]"): {"MV-G-03"},
    ("tests.test_matrices_mv_g01_l22", "test_mv_g_03_04_cross[MV-G-04-expected_cells1]"): {"MV-G-04"},
}
MV_NATIVE_FUNCTIONS = {name.split("[", 1)[0] for _, name in MV_NATIVE_GROUPS}


def mv_matches(case, leaf, ids):
    key = (case.get("classname", ""), leaf)
    if leaf.split("[", 1)[0] in MV_NATIVE_FUNCTIONS:
        # Never fall back to the first number of an ambiguous function name.
        declared = MV_NATIVE_GROUPS.get(key, set())
        return (set(declared), "reviewed_native_group") if declared and declared <= set(ids) else (set(), "unverified_native_group")
    return {f"MV-{m[0].upper()}-{m[1]}" for m in ID_RE.findall(leaf)}, "explicit_leaf"


def observations(xml, ids, matrix='MV153'):
    mapped = {i:[] for i in ids}
    unmapped = []
    for case in ET.parse(xml).iter("testcase"):
        name = case.get("name","")
        leaf = name.rsplit(" > ",1)[-1] if product_is_vitest(case) else name
        basis = "explicit_leaf"
        if matrix == "TR324":
            matches,basis = trig_context(case,leaf,mapped)
        elif matrix == "LER":
            matches = ler_matches(case,mapped)
            basis = "reviewed_native_manifest"
        else:
            matches,basis = mv_matches(case,leaf,mapped)
        # Presence-only checks are not execution of the mathematical case.
        if matrix in ("TR324", "LER") and re.search(r"matrix contains|source[_ ]row|source integrity|source.*present|anchors? .*?(?:row|matrix|oracle|equation)|^test_source(?:$|_row$)|^test_original_row$|source[_ ]anchor|official row documents|official .*? row exists", leaf, re.I):
            matches = set()
        status = ("FAIL_OBSERVED" if case.find("failure") is not None or case.find("error") is not None
                  else "SKIPPED_OBSERVED" if case.find("skipped") is not None
                  else "TEST_OK_OBSERVED")
        # Only explicit capability-negative naming is classified as such.
        # Required domain rejection is a different, valid contract witness.
        role = ("capability_negative" if re.search(r"\[capability-negative\]|capability_unsupported", leaf, re.I)
                else "contract_negative" if re.search(r"domain[_ ]error|out[_ -]of[_ -]domain|outside the real domain", leaf, re.I)
                else "unclassified")
        if matrix in ("TR324", "LER") and role == "capability_negative" and status == "TEST_OK_OBSERVED":
            status = "CAPABILITY_NEGATIVE_OBSERVED"
        item = {"name":name,"classname":case.get("classname",""),"status":status,"seconds":case.get("time",""),"mapping_basis":basis}
        if matrix in ("TR324", "LER"):
            item["evidence_role"] = role
        if matrix == "LER" and matches:
            if next(iter(matches)) in {"EV-L-12","EV-L-14","EV-T-11","LM-E-15","LM-R-15","LM-M-17","LM-T-20"}:
                item["evidence_role"] = "contract_negative"
            item["channel"] = "HTTP"
            item["layer"] = "native_backend"
            item["oracle_scope"] = "reviewed_test_assertions_not_adjudicated"
        if basis == "reviewed_native_group" and matches and matches <= set(mapped):
            for case_id in sorted(matches):
                mapped[case_id].append(dict(item))
        elif len(matches)==1 and next(iter(matches)) in mapped:
            mapped[next(iter(matches))].append(item)
        else:
            unmapped.append(item)
    for items in mapped.values():
        keys = [(i["classname"],i["name"]) for i in items]
        if len(keys)!=len(set(keys)):
            for i in items:
                if i["status"] != "FAIL_OBSERVED":
                    i["status"]="AMBIGUOUS_DUPLICATE_OBSERVED"
    return mapped, unmapped

def row_state(items):
    states = {i["status"] for i in items}
    if "FAIL_OBSERVED" in states:
        return "FAIL_OBSERVED"
    if "AMBIGUOUS_DUPLICATE_OBSERVED" in states:
        return "REVIEW_DUPLICATE"
    if "SKIPPED_OBSERVED" in states:
        return "REVIEW_SKIPPED"
    if "CAPABILITY_NEGATIVE_OBSERVED" in states:
        return "REVIEW_CAPABILITY_NEGATIVE"
    if states=={"TEST_OK_OBSERVED"}:
        return "REVIEW_CONTEXT_ONLY" if all(i.get("mapping_basis")=="single_case_context" for i in items) else "REVIEW_TEST_OK"
    return "REVIEW_NO_MAPPED_TEST"

def report(root, xml, product, commit, run, attempt, exit_code, matrix='MV153'):
    verified = sources(root)
    rows,digest = {"TR324":trig_fixture,"LER":ler_fixture,"MV153":fixture}[matrix](root)
    mapped,unmapped = observations(xml,[r["id"] for r in rows],matrix)
    records = []
    for r in rows:
        items = mapped[r["id"]]
        records.append({"matrix":matrix,"id":r["id"],"family":r["operacion"],
                        "source_sha256":verified[matrix]["sha256"],
                        "fixture_row_sha256":sha(json.dumps(r,sort_keys=True,ensure_ascii=False).encode()),
                        "observation":row_state(items),"certification":"REVIEW","tests":items})
    return {"schema":"certification-observation-v2","product":product,"matrix":matrix,"sha":commit,
            "run":run,"attempt":attempt,"test_exit_code":exit_code,"fixture_sha256":digest,
            "junit_sha256":sha(Path(xml).read_bytes()),"sources":verified,
            **({"mapping_sha256":sha(json.dumps(LER_MANIFEST,sort_keys=True).encode())} if matrix=="LER" else {}),
            "counts":dict(Counter(r["observation"] for r in records)),
            "certification_pass_count":0,"rows":records,"unmapped_tests":unmapped,
            "limitations":["JUnit observations only; independent acceptance and channels not established",
                           "Missing ID mapping or skipped tests remain REVIEW"]}

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--matrix",choices=["MV153","TR324","LER"],default="MV153")
    p.add_argument("--product",choices=["lite","plus"],required=True)
    p.add_argument("--xml",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--sha",required=True)
    p.add_argument("--run",required=True)
    p.add_argument("--attempt",required=True)
    p.add_argument("--exit-code",type=int,required=True)
    a=p.parse_args()
    result=report(ROOT,a.xml,a.product,a.sha,a.run,a.attempt,a.exit_code,a.matrix)
    a.output.write_text(json.dumps(result,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
    print(json.dumps(result["counts"],sort_keys=True))
    return int(bool(a.exit_code or result["counts"].get("FAIL_OBSERVED") or result["counts"].get("REVIEW_DUPLICATE")))

if __name__=="__main__":
    raise SystemExit(main())
