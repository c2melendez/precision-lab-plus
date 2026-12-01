"""Independent LER EC-L real-domain HTTP witnesses; no certification authority."""
import gzip
import hashlib
import math
from pathlib import Path

import pytest
import sympy as sp
from fastapi.testclient import TestClient
from app.main import app

SOURCE = Path(__file__).resolve().parents[2] / "qa/certification/legacy_sources/matriz_log_exp_radicales.md.gz"
RAW = gzip.decompress(SOURCE.read_bytes())
assert hashlib.sha256(RAW).hexdigest() == "bb7030e28f11b2bfb61b6c7d64e3d4e1c758702cc15d2d0cffc0304433fd4912"
ROWS = RAW.decode("utf-8-sig").splitlines()

def solve(case, latex, expression):
    row = next(x for x in ROWS if f"| {case} |" in x)
    assert latex in row
    with TestClient(app) as client:
        response = client.post("/api/v1/solve", json={"equation": expression, "variable": "x", "angle_unit": "rad"})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["success"] is True, body
    return body

CASES = [
    ("EC-L-01", r"\ln x=2", "ln(x)=2", [sp.E**2], lambda x: math.log(x)-2),
    ("EC-L-02", r"\log_{2}x=5", "log(x,2)=5", [sp.Integer(32)], lambda x: math.log2(x)-5),
    ("EC-L-03", r"\log_{3}(x-1)=2", "log(x-1,3)=2", [sp.Integer(10)], lambda x: math.log(x-1)/math.log(3)-2),
    ("EC-L-04", r"\ln x+\ln(x-2)=\ln 3", "ln(x)+ln(x-2)=ln(3)", [sp.Integer(3)], lambda x: math.log(x)+math.log(x-2)-math.log(3)),
    ("EC-L-05", r"\log_{2}x+\log_{2}(x-3)=2", "log(x,2)+log(x-3,2)=2", [sp.Integer(4)], lambda x: math.log2(x)+math.log2(x-3)-2),
    ("EC-L-06", r"(\ln x)^{2}-3\ln x+2=0", "ln(x)^2-3*ln(x)+2=0", [sp.E,sp.E**2], lambda x: math.log(x)**2-3*math.log(x)+2),
    ("EC-L-07", r"\log_{x}8=3", "log(8,x)=3", [sp.Integer(2)], lambda x: math.log(8)/math.log(x)-3),
    ("EC-L-08", r"\ln(x+1)-\ln x=1", "ln(x+1)-ln(x)=1", [1/(sp.E-1)], lambda x: math.log(x+1)-math.log(x)-1),
    ("EC-L-09", r"\log_{2}\left(\log_{3}x\right)=1", "log(log(x,3),2)=1", [sp.Integer(9)], lambda x: math.log2(math.log(x)/math.log(3))-1),
]

def roots(body):
    assert body["result_data"], body
    assert all(not item["is_complex"] for item in body["result_data"]), body
    result = [sp.sympify(item["text"].replace("^", "**")) for item in body["result_data"]]
    assert all(x.is_real is True and float(x) > 0 for x in result), body
    return sorted(result, key=float)

@pytest.mark.parametrize("case,latex,expression,expected,residual", CASES, ids=[c[0] for c in CASES])
def test_exact(case,latex,expression,expected,residual):
    actual = roots(solve(case,latex,expression))
    assert len(actual) == len(expected)
    for a,b in zip(actual, sorted(expected,key=float)):
        assert sp.simplify(a-b) == 0
        assert abs(residual(float(a))) < 1e-10

def test_ec_l_10_restricted_identity():
    body = solve("EC-L-10",r"\ln\left(x^{2}\right)=2\ln x","ln(x^2)=2*ln(x)")
    assert body["result_type"] == "identity", body
    domain = " ".join(str(c.get("text",""))+" "+str(c.get("latex","")) for c in body["domain_conditions"])
    domain += " "+str(body.get("result_latex",""))+" "+str(body.get("result_text",""))
    assert any(marker in domain.replace(" ","") for marker in ("x>0",r"x\in(0,\infty)","x∈(0,∞)")), body
    assert body["result_data"] is None
    assert body["domain_conditions"] == [{"text":"x>0","latex":"x>0","variable":"x","kind":"domain"}]
    with TestClient(app) as client:
        reverse=client.post("/api/v1/solve",json={"equation":"2*ln(y)=ln(y^2)","variable":"y"}).json()
        nearby=client.post("/api/v1/solve",json={"equation":"ln(x^2)=3*ln(x)","variable":"x"}).json()
    assert reverse["result_type"]=="identity" and reverse["domain_conditions"][0]["text"]=="y>0", reverse
    assert nearby["result_type"]!="identity", nearby

@pytest.mark.parametrize("case,latex,expr,expected,residual", [
    ("EC-L-11",r"\ln x=-x","ln(x)=-x",[0.567143290],lambda x: math.log(x)+x),
    ("EC-L-12",r"\ln x=x-2","ln(x)=x-2",[0.158594340,3.146193221],lambda x: math.log(x)-x+2),
], ids=["EC-L-11","EC-L-12"])
def test_transcendental(case,latex,expr,expected,residual):
    actual=roots(solve(case,latex,expr))
    assert len(actual)==len(expected)
    for a,b in zip(actual,expected):
        x=float(a)
        assert abs(x-b)<1e-9
        assert abs(residual(x))<1e-10
