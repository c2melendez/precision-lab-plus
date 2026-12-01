"""LER EC-E independent HTTP witnesses: real-domain cardinality, exactness and residuals."""
import gzip
import hashlib
import math
from pathlib import Path

import pytest
import sympy as sp
from fastapi.testclient import TestClient
from app.main import app

raw=gzip.decompress((Path(__file__).resolve().parents[2]/"qa/certification/legacy_sources/matriz_log_exp_radicales.md.gz").read_bytes())
assert hashlib.sha256(raw).hexdigest()=="bb7030e28f11b2bfb61b6c7d64e3d4e1c758702cc15d2d0cffc0304433fd4912"
rows=raw.decode("utf-8-sig").splitlines()
cases=[
 ("EC-E-01",r"e^{x}=5","exp(x)=5",[sp.log(5)],[math.log(5)],lambda x:math.exp(x)-5),
 ("EC-E-02",r"2^{x}=32","2^x=32",[sp.Integer(5)],[5],lambda x:2**x-32),
 ("EC-E-03",r"3^{2x-1}=27","3^(2*x-1)=27",[sp.Integer(2)],[2],lambda x:3**(2*x-1)-27),
 ("EC-E-04",r"e^{2x}-5e^{x}+6=0","exp(2*x)-5*exp(x)+6=0",[sp.log(2),sp.log(3)],[math.log(2),math.log(3)],lambda x:math.exp(2*x)-5*math.exp(x)+6),
 ("EC-E-05",r"4^{x}-3\cdot 2^{x}+2=0","4^x-3*2^x+2=0",[sp.Integer(0),sp.Integer(1)],[0,1],lambda x:4**x-3*2**x+2),
 ("EC-E-06",r"e^{x}+e^{-x}=4","exp(x)+exp(-x)=4",[-sp.log(2+sp.sqrt(3)),sp.log(2+sp.sqrt(3))],[-math.log(2+math.sqrt(3)),math.log(2+math.sqrt(3))],lambda x:math.exp(x)+math.exp(-x)-4),
 ("EC-E-07",r"2^{x}=3^{x-1}","2^x=3^(x-1)",[sp.log(3)/(sp.log(3)-sp.log(2))],[math.log(3)/(math.log(3)-math.log(2))],lambda x:2**x-3**(x-1)),
 ("EC-E-08",r"e^{x}=-1","exp(x)=-1",[],[],lambda x:math.exp(x)+1),
 ("EC-E-09",r"xe^{x}=1","x*exp(x)=1",[sp.LambertW(1)],[0.567143290],lambda x:x*math.exp(x)-1),
 ("EC-E-10",r"xe^{x}=2","x*exp(x)=2",[sp.LambertW(2)],[0.852605502],lambda x:x*math.exp(x)-2),
 ("EC-E-11",r"xe^{x}=-\frac{1}{e}","x*exp(x)=-1/E",[sp.Integer(-1)],[-1],lambda x:x*math.exp(x)+1/math.e),
 ("EC-E-12",r"e^{x}=x+1","exp(x)=x+1",[sp.Integer(0)],[0],lambda x:math.exp(x)-x-1),
 ("EC-E-13",r"e^{x}=2x","exp(x)=2*x",[],[],lambda x:math.exp(x)-2*x),
 ("EC-E-14",r"2^{x}=x^{2}","2^x=x^2",None,[-0.766664696,2,4],lambda x:2**x-x*x),
 ("EC-E-15",r"x^{x}=27","x^x=27",[sp.Integer(3)],[3],lambda x:x**x-27),
]
@pytest.mark.parametrize("case,latex,expression,exact,refs,residual",cases,ids=[c[0] for c in cases])
def test_native_real_root_contract(case,latex,expression,exact,refs,residual):
    assert latex in next(row for row in rows if f"| {case} |" in row)
    with TestClient(app) as client:
        response=client.post("/api/v1/solve",json={"equation":expression,"variable":"x","angle_unit":"rad"})
    assert response.status_code==200,response.text
    body=response.json()
    assert body["success"] is True,body
    if not refs:
        assert body["result_type"]=="contradiction",body
        assert not body["result_data"],body
        return
    assert body["result_type"]=="equation_solutions" and body["result_data"],body
    actual=[]
    for item in body["result_data"]:
        assert not item["is_complex"],body
        expr=sp.sympify(item["text"].replace("^","**"))
        assert expr.is_real is True and math.isfinite(float(expr)),body
        actual.append(expr)
    actual.sort(key=float)
    assert len(actual)==len(refs),body
    for a,b in zip(actual,refs):
        assert abs(float(a)-b)<1e-8,body
        assert abs(residual(float(a)))<1e-9,body
    if exact is not None:
        for a,b in zip(actual,sorted(exact,key=float)):
            assert sp.simplify(a-b)==0,body
    if case=="EC-E-14":
        assert actual[1:]==[sp.Integer(2),sp.Integer(4)],body


def test_real_exponential_structural_guard_preserves_complex_polynomial_and_reversed_equation():
    from app.services.solve_service import _real_exponential_affine_result
    x=sp.Symbol("x")
    result=_real_exponential_affine_result(sp.Eq(27,3**(2*x-1),evaluate=False),x,[])
    assert result is not None and [s.text for s in result.solutions]==["2"]
    assert _real_exponential_affine_result(sp.Eq(x**2,-1,evaluate=False),x,[]) is None
    assert _real_exponential_affine_result(sp.Eq(sp.exp(x**2),1,evaluate=False),x,[]) is None
    assert _real_exponential_affine_result(sp.Eq(sp.exp(x),3*x,evaluate=False),x,[]) is None
