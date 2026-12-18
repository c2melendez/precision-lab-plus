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


# EC-M frozen-source scalar and system witnesses. Real-root cardinality and
# residuals are separate from symbolic exactness and from integration status.
MIXED_SCALAR = [
    ("EC-M-01",r"\left(x^{2}-4\right)\ln x=0","(x^2-4)*ln(x)=0",[1,2],lambda x:(x*x-4)*math.log(x),lambda x:x>0),
    ("EC-M-02",r"x\sqrt{x-1}=0","x*sqrt(x-1)=0",[1],lambda x:x*math.sqrt(x-1),lambda x:x>=1),
    ("EC-M-03",r"e^{x}\left(x^{2}-3x+2\right)=0","exp(x)*(x^2-3*x+2)=0",[1,2],lambda x:math.exp(x)*(x*x-3*x+2),lambda x:True),
    ("EC-M-04",r"\left(x^{2}-1\right)\ln x=0","(x^2-1)*ln(x)=0",[1],lambda x:(x*x-1)*math.log(x),lambda x:x>0),
    ("EC-M-05",r"\sqrt{x}\,(x-4)\ln x=0","sqrt(x)*(x-4)*ln(x)=0",[1,4],lambda x:math.sqrt(x)*(x-4)*math.log(x),lambda x:x>0),
    ("EC-M-06",r"\ln\left(x^{4}-5x^{2}+5\right)=0","ln(x^4-5*x^2+5)=0",[-2,-1,1,2],lambda x:math.log(x**4-5*x*x+5),lambda x:x**4-5*x*x+5>0),
    ("EC-M-07",r"\ln\left(x^{2}-1\right)=\ln 3","ln(x^2-1)=ln(3)",[-2,2],lambda x:math.log(x*x-1)-math.log(3),lambda x:x*x-1>0),
    ("EC-M-08",r"\ln\lvert x\rvert=1","ln(abs(x))=1",[-sp.E,sp.E],lambda x:math.log(abs(x))-1,lambda x:x!=0),
    ("EC-M-09",r"e^{2x}-e^{x}-2=0","exp(2*x)-exp(x)-2=0",[sp.log(2)],lambda x:math.exp(2*x)-math.exp(x)-2,lambda x:True),
    ("EC-M-10",r"2^{\sqrt{x}}=16","2^sqrt(x)=16",[16],lambda x:2**math.sqrt(x)-16,lambda x:x>=0),
    ("EC-M-11",r"\sqrt{e^{x}-1}=1","sqrt(exp(x)-1)=1",[sp.log(2)],lambda x:math.sqrt(math.exp(x)-1)-1,lambda x:x>=0),
]
def mixed_request(case, latex, expression):
    assert latex in next(row for row in rows if f"| {case} |" in row)
    with TestClient(app) as client:
        response = client.post("/api/v1/solve",json={"equation":expression,"variable":"x","angle_unit":"rad"})
    assert response.status_code==200,response.text
    body=response.json()
    assert body["success"] is True,body
    return body

def mixed_roots(body):
    assert body["result_type"]=="equation_solutions",body
    actual=[]
    for item in body["result_data"]:
        assert item["is_complex"] is False,body
        root=sp.sympify(item["text"].replace("^","**"))
        assert root.is_real is True and math.isfinite(float(root)),body
        actual.append(root)
    return sorted(actual,key=float)

@pytest.mark.parametrize("case,latex,expression,expected,residual,domain",MIXED_SCALAR,ids=[c[0] for c in MIXED_SCALAR])
def test_mixed_exact_real_roots(case,latex,expression,expected,residual,domain):
    body=mixed_request(case,latex,expression)
    actual=mixed_roots(body)
    assert len(actual)==len(expected),body
    for a,b in zip(actual,expected):
        assert sp.simplify(a-b)==0,body
        assert domain(float(a)),body
        assert abs(residual(float(a)))<1e-9,body

def test_ec_m_12_restricted_inverse_identity():
    body=mixed_request("EC-M-12",r"e^{\ln x}=x","exp(ln(x))=x")
    assert body["result_type"]=="identity" and body["result_data"] is None,body
    assert any(d["text"].replace(" ","")=="x>0" for d in body["domain_conditions"]),body

def test_ec_m_13_positive_minimum():
    assert 2-math.log(4)>0
    body=mixed_request("EC-M-13",r"\sqrt{x}=\ln x","sqrt(x)=ln(x)")
    assert body["result_type"]=="contradiction" and not body["result_data"],body

def test_ec_m_14_unique_negative_root():
    body=mixed_request("EC-M-14",r"x^{2}=e^{x}","x^2=exp(x)")
    actual=mixed_roots(body)
    assert len(actual)==1,body
    x=float(actual[0])
    assert -1<x<0 and abs(x+0.703467422)<1e-8,body
    assert abs(x*x-math.exp(x))<1e-9,body

MIXED_SYSTEMS=[
    ("EC-M-15",(r"\ln x+\ln y=\ln 6","x+y=5"),["ln(x)+ln(y)=ln(6)","x+y=5"],[(2,3),(3,2)],lambda x,y:(math.log(x)+math.log(y)-math.log(6),x+y-5),lambda x,y:x>0 and y>0),
    ("EC-M-16",(r"e^{x}e^{y}=e^{5}","x-y=1"),["exp(x)*exp(y)=exp(5)","x-y=1"],[(3,2)],lambda x,y:(x+y-5,x-y-1),lambda x,y:True),
    ("EC-M-17",(r"\sqrt{x}+\sqrt{y}=5","x-y=5"),["sqrt(x)+sqrt(y)=5","x-y=5"],[(9,4)],lambda x,y:(math.sqrt(x)+math.sqrt(y)-5,x-y-5),lambda x,y:x>=0 and y>=0),
    ("EC-M-18",(r"y=e^{x}","y=x+2"),["y=exp(x)","y=x+2"],[(-1.84140566043696,0.15859433956304),(1.14619322062058,3.14619322062058)],lambda x,y:(y-math.exp(x),y-x-2),lambda x,y:y>0),
]
@pytest.mark.parametrize("case,fragments,equations,expected,residual,domain",MIXED_SYSTEMS,ids=[c[0] for c in MIXED_SYSTEMS])
def test_mixed_system_complete_real_tuples(case,fragments,equations,expected,residual,domain):
    row=next(row for row in rows if f"| {case} |" in row)
    assert all(fragment in row for fragment in fragments),row
    with TestClient(app) as client:
        response=client.post("/api/v1/solve/system",json={"equations":equations,"variables":["x","y"]})
    assert response.status_code==200,response.text
    body=response.json()
    assert body["success"] is True and body["result_type"]=="equation_solutions",body
    actual=[]
    for item in body["result_data"]:
        assert item["is_complex"] is False,body
        # Each native response is an assignment tuple, not a flat root list.
        assignments=dict(part.strip().split("=",1) for part in item["text"].split(", "))
        assert set(assignments)=={"x","y"},body
        pair=tuple(sp.sympify(assignments[v].replace("^","**")) for v in ("x","y"))
        assert all(z.is_real is True and math.isfinite(float(z)) for z in pair),body
        actual.append(pair)
    actual.sort(key=lambda pair:float(pair[0]))
    assert len(actual)==len(expected),body
    for pair,reference in zip(actual,expected):
        x,y=map(float,pair)
        assert domain(x,y),body
        assert max(map(abs,residual(x,y)))<1e-9,body
        if case!="EC-M-18":
            assert all(sp.simplify(a-b)==0 for a,b in zip(pair,reference)),body
        else:
            assert max(abs(a-b) for a,b in zip((x,y),reference))<1e-8,body


def test_mixed_generalization_and_noninterference():
    from app.services.solve_service import _real_mixed_result
    x=sp.Symbol("x")
    e=lambda lhs,rhs:sp.Eq(lhs,rhs,evaluate=False)
    assert [v.text for v in _real_mixed_result(e(0,(x*x-9)*sp.log(x)),x,[]).solutions]==["1","3"]
    assert [sp.sympify(v.text) for v in _real_mixed_result(e(sp.log(sp.Abs(x)),2),x,[]).solutions]==[-sp.exp(2),sp.exp(2)]
    assert [sp.sympify(v.text) for v in _real_mixed_result(e(sp.exp(2*x)-3*sp.exp(x)+2,0),x,[]).solutions]==[0,sp.log(2)]
    assert _real_mixed_result(e(x*x,-1),x,[]) is None
    assert _real_mixed_result(e(sp.log(x)+x,0),x,[]) is None

def test_mixed_system_tangency_and_impossible_offset():
    from app.services.phase2_service import compute_solve_system
    assert len(compute_solve_system(["y=exp(x)","y=x+1"],["x","y"]).solutions)==1
    assert not compute_solve_system(["y=exp(x)","y=x"],["x","y"]).solutions
    assert len(compute_solve_system(["y=x+3","y=exp(x)"],["y","x"]).solutions)==2


# EC-R: same frozen witnesses as Lite; use Plus HTTP grammar and real
# rational-power convention, not a transfer of Lite's observations.
RADICAL_EQUATIONS=[
 ("EC-R-01",r"\sqrt{x}=3","sqrt(x)=3",[9],lambda x:math.sqrt(x)-3,lambda x:x>=0),
 ("EC-R-02",r"\sqrt[3]{x+1}=2","cbrt(x+1)=2",[7],lambda x:math.copysign(abs(x+1)**(1/3),x+1)-2,lambda x:True),
 ("EC-R-03",r"\sqrt{x+1}=x-1","sqrt(x+1)=x-1",[3],lambda x:math.sqrt(x+1)-x+1,lambda x:x>=1),
 ("EC-R-04",r"\sqrt{x^{2}-4}=\sqrt{3x}","sqrt(x^2-4)=sqrt(3*x)",[4],lambda x:math.sqrt(x*x-4)-math.sqrt(3*x),lambda x:x>=2),
 ("EC-R-05",r"\sqrt{x+5}-\sqrt{x}=1","sqrt(x+5)-sqrt(x)=1",[4],lambda x:math.sqrt(x+5)-math.sqrt(x)-1,lambda x:x>=0),
 ("EC-R-06",r"\sqrt{2x+3}+\sqrt{x-2}=4","sqrt(2*x+3)+sqrt(x-2)=4",[3],lambda x:math.sqrt(2*x+3)+math.sqrt(x-2)-4,lambda x:x>=2),
 ("EC-R-07",r"\sqrt[3]{x}=x","cbrt(x)=x",[-1,0,1],lambda x:math.copysign(abs(x)**(1/3),x)-x,lambda x:True),
 ("EC-R-08",r"\sqrt{x}+\sqrt[3]{x}=2","sqrt(x)+cbrt(x)=2",[1],lambda x:math.sqrt(x)+x**(1/3)-2,lambda x:x>=0),
 ("EC-R-09",r"x^{2/3}=4","x^(2/3)=4",[-8,8],lambda x:abs(x)**(2/3)-4,lambda x:True),
 ("EC-R-10",r"\left\lvert\sqrt{x}-2\right\rvert=1","abs(sqrt(x)-2)=1",[1,9],lambda x:abs(math.sqrt(x)-2)-1,lambda x:x>=0),
]
@pytest.mark.parametrize("case,latex,expression,expected,residual,domain",RADICAL_EQUATIONS,ids=[c[0] for c in RADICAL_EQUATIONS])
def test_radical_native_exact_roots(case,latex,expression,expected,residual,domain):
    body=mixed_request(case,latex,expression)
    actual=mixed_roots(body)
    assert len(actual)==len(expected),body
    for a,b in zip(actual,expected):
        assert sp.simplify(a-b)==0,body
        assert domain(float(a)),body
        assert abs(residual(float(a)))<1e-9,body

def test_ec_r_11_principal_range():
    body=mixed_request("EC-R-11",r"\sqrt{x}=-2","sqrt(x)=-2")
    # Same equation as AS-RAD-01 / AS-PAR-06: the established HTTP
    # representation is an empty equation_solutions list, not contradiction.
    assert body["result_type"]=="equation_solutions" and body["result_data"]==[],body
    assert any("se descarta" in step["description"] for step in body["steps"]),body


def test_radical_native_neighbor_and_security():
    from app.services.solve_service import solve_equation, _bounded_cbrt_solve_source
    assert _bounded_cbrt_solve_source("cbrt(x.__class__)=2") is None
    assert _bounded_cbrt_solve_source("cbrt(x)+evil(x)=2") is None
    assert _bounded_cbrt_solve_source("cbrt(x)=y") is not None
    assert [r.text for r in solve_equation("cbrt(x+2)=3","x").solutions]==["25"]
    assert [r.text for r in solve_equation("x^(2/3)=9","x").solutions]==["-27","27"]
    assert [r.text for r in solve_equation("abs(sqrt(x)-3)=2","x").solutions]==["1","25"]


# EC-T scalar portion; explicit interval cases remain separate, with their
# original interval contract, not unbounded root counts.
@pytest.mark.parametrize("case,latex,expression,expected,residual",[
 ("EC-T-07",r"e^{x}-e^{-x}=2","exp(x)-exp(-x)=2",[sp.log(1+sp.sqrt(2))],lambda x:math.exp(x)-math.exp(-x)-2),
 ("EC-T-08",r"\ln(\cosh x)=\ln 2","ln(cosh(x))=ln(2)",[-sp.log(2+sp.sqrt(3)),sp.log(2+sp.sqrt(3))],lambda x:math.log(math.cosh(x))-math.log(2)),
 ("EC-T-11",r"\arctan\left(e^{x}\right)=\frac{\pi}{4}","atan(exp(x))=pi/4",[0],lambda x:math.atan(math.exp(x))-math.pi/4),
],ids=["EC-T-07","EC-T-08","EC-T-11"])
def test_ec_t_scalar_exact(case,latex,expression,expected,residual):
    body=mixed_request(case,latex,expression)
    roots=mixed_roots(body)
    assert len(roots)==len(expected),body
    for a,b in zip(roots,expected):
        assert sp.simplify(a-b)==0,body
        assert abs(residual(float(a)))<1e-10,body

def test_ec_t_06_cos_fixed_point():
    body=mixed_request("EC-T-06",r"x=\cos x","x=cos(x)")
    roots=mixed_roots(body)
    assert len(roots)==1,body
    x=float(roots[0])
    assert abs(x-0.739085133)<1e-8 and abs(x-math.cos(x))<1e-10 and -1<=x<=1,body
    assert r"\approx" in (body["result_latex"] or ""),body

def test_ec_t_09_hyperbolic_identity():
    body=mixed_request("EC-T-09",r"e^{x}=\cosh x+\sinh x","exp(x)=cosh(x)+sinh(x)")
    assert body["result_type"]=="identity" and not body["result_data"],body
    assert not body["domain_conditions"],body


# Exact HTTP witnesses preserve the full frozen literal including its interval.
@pytest.mark.parametrize("case,latex,expression,expected,residual",[
 ("EC-T-01",r"\ln(\sin x)=0,\quad x\in(0,\pi)","ln(sin(x))=0, x in (0,pi)",[sp.pi/2],lambda x:math.log(math.sin(x))),
 ("EC-T-02",r"e^{\sin x}=1,\quad x\in[0,2\pi]","exp(sin(x))=1, x in [0,2*pi]",[0,sp.pi,2*sp.pi],lambda x:math.exp(math.sin(x))-1),
 ("EC-T-03",r"\sqrt{\sin x}=\frac{1}{2},\quad x\in[0,\pi]","sqrt(sin(x))=1/2, x in [0,pi]",[sp.asin(sp.Rational(1,4)),sp.pi-sp.asin(sp.Rational(1,4))],lambda x:math.sqrt(math.sin(x))-0.5),
 ("EC-T-04",r"\ln(\tan x)=0,\quad x\in\left(0,\frac{\pi}{2}\right)","ln(tan(x))=0, x in (0,pi/2)",[sp.pi/4],lambda x:math.log(math.tan(x))),
 ("EC-T-05",r"4^{\sin^{2}x}+4^{\cos^{2}x}=5,\quad x\in[0,2\pi)","4^(sin(x)^2)+4^(cos(x)^2)=5, x in [0,2*pi)",[0,sp.pi/2,sp.pi,3*sp.pi/2],lambda x:4**(math.sin(x)**2)+4**(math.cos(x)**2)-5),
 ("EC-T-10",r"\sin\left(\ln x\right)=0,\quad x\in\left[1,e^{2\pi}\right]","sin(ln(x))=0, x in [1,exp(2*pi)]",[1,sp.exp(sp.pi),sp.exp(2*sp.pi)],lambda x:math.sin(math.log(x))),
 ("EC-T-12",r"\sqrt{\cos x}=\cos x,\quad x\in[0,2\pi)","sqrt(cos(x))=cos(x), x in [0,2*pi)",[0,sp.pi/2,3*sp.pi/2],lambda x:math.cos(x)*(math.cos(x)-1)),
],ids=["EC-T-01","EC-T-02","EC-T-03","EC-T-04","EC-T-05","EC-T-10","EC-T-12"])
def test_ec_t_interval_http(case,latex,expression,expected,residual):
    body=mixed_request(case,latex,expression)
    actual=mixed_roots(body)
    assert len(actual)==len(expected),body
    assert body["domain_conditions"],body
    for a,b in zip(actual,expected):
        assert sp.simplify(a-b)==0,body
        # At exact cosine zeros use the symbolic domain, not rounded sign.
        assert abs(residual(float(a)))<1e-9,body

def test_ec_t_interval_boundaries_and_fail_closed():
    with TestClient(app) as client:
        def call(expression,variable="x",angle="rad"):
            return client.post("/api/v1/solve",json={"equation":expression,"variable":variable,"angle_unit":angle}).json()
        assert mixed_roots(call("exp(sin(x))=1, x in (0,2*pi)"))==[sp.pi]
        assert mixed_roots(call("exp(sin(x))=1, x in [-pi,0]"))==[-sp.pi,0]
        for expr,var,angle in [
            ("exp(sin(x))=1, x in [foo,2*pi]","x","rad"),
            ("exp(sin(x))=1, x in [0,2*pi]","y","rad"),
            ("exp(sin(x))=1, x in [0,2*pi]","x","deg"),
            ("x^2=4, x in [0,2*pi]","x","rad"),
            ("sin(ln(x))=0, x in [0,1]","x","rad"),
            ("exp(sin(x))=1, x in [0,99*pi]","x","rad"),
        ]:
            assert call(expr,var,angle)["success"] is False


# IN-L/E: exact sets are derived independently from monotonicity,
# positive log arguments and algebraic substitutions, not from the
# production inequality solver. Approximate source boundaries have a
# separate numerical endpoint check; they must not replace exact sets.
_I = sp.Interval
_O = sp.Interval.open
_INF = sp.oo
_LER_IN_LE = [
 ("IN-L-01",r"\ln x>1","ln(x)>1",_O(sp.E,_INF)),
 ("IN-L-02",r"\log_{1/2}x>2","log(x,1/2)>2",_O(0,sp.Rational(1,4))),
 ("IN-L-03",r"\ln(x-1)\le 0","ln(x-1)<=0",_I.Lopen(1,2)),
 ("IN-L-04",r"\log_{2}x+\log_{2}(x-1)<1","log(x,2)+log(x-1,2)<1",_O(1,2)),
 ("IN-L-05",r"(\ln x)^{2}-\ln x-2<0","ln(x)^2-ln(x)-2<0",_O(sp.exp(-1),sp.exp(2))),
 ("IN-L-06",r"\ln\left(x^{2}-4\right)\ge 0","ln(x^2-4)>=0",sp.Union(_I(-_INF,-sp.sqrt(5)),_I(sp.sqrt(5),_INF))),
 ("IN-L-07",r"\lvert\ln x\rvert<1","abs(ln(x))<1",_O(sp.exp(-1),sp.E)),
 ("IN-L-08",r"x\ln x<0","x*ln(x)<0",_O(0,1)),
 ("IN-L-09",r"\frac{\ln x}{x}>0","ln(x)/x>0",_O(1,_INF)),
 ("IN-E-01",r"e^{x}>2","exp(x)>2",_O(sp.log(2),_INF)),
 ("IN-E-02",r"2^{x}\le 8","2^x<=8",_I(-_INF,3)),
 ("IN-E-03",r"\left(\frac{1}{2}\right)^{x}<\frac{1}{4}","(1/2)^x<1/4",_O(2,_INF)),
 ("IN-E-04",r"e^{2x}-3e^{x}+2<0","exp(2*x)-3*exp(x)+2<0",_O(0,sp.log(2))),
 ("IN-E-05",r"4^{x}-2^{x+1}-8>0","4^x-2^(x+1)-8>0",_O(2,_INF)),
 ("IN-E-06",r"e^{-x^{2}}>\frac{1}{e}","exp(-x^2)>1/e",_O(-1,1)),
 ("IN-E-07",r"xe^{x}<0","x*exp(x)<0",_O(-_INF,0)),
 ("IN-E-08",r"e^{x}\ge x+1","exp(x)>=x+1",sp.S.Reals),
 ("IN-E-09",r"e^{x}>x^{2}","exp(x)>x^2",_O(-2*sp.LambertW(sp.Rational(1,2)),_INF)),
 ("IN-E-10",r"2^{x}>x^{2}","2^x>x^2",sp.Union(_O(-2*sp.LambertW(sp.log(2)/2)/sp.log(2),2),_O(4,_INF))),
]

def _ler_interval_components(value):
    if value == sp.S.Reals:
        return [_I(-_INF,_INF)]
    if isinstance(value, sp.Interval):
        return [value]
    if isinstance(value, sp.Union) and all(isinstance(v,sp.Interval) for v in value.args):
        return sorted(value.args,key=lambda v:float(v.start))
    raise AssertionError(f"Expected an explicit complete interval set, got {value}")

@pytest.mark.parametrize("case,latex,expression,expected",_LER_IN_LE,ids=[v[0] for v in _LER_IN_LE])
def test_ler_in_le_http(case,latex,expression,expected):
    assert latex in next(row for row in rows if f"| {case} |" in row)
    with TestClient(app) as client:
        response=client.post("/api/v1/inequality",json={"inequality":expression,"variable":"x"})
    assert response.status_code==200,response.text
    body=response.json()
    assert body["success"] is True,body
    actual_text=body["result_text"]
    assert actual_text and len(actual_text)<2000,body
    # Only evaluate an internal test response; never use this in production.
    actual=sp.sympify(actual_text,locals={"Reals":sp.S.Reals,"EmptySet":sp.S.EmptySet})
    if case not in ("IN-E-09","IN-E-10"):
        assert actual==expected or actual.symmetric_difference(expected)==sp.S.EmptySet,body
    else:
        a,b=_ler_interval_components(actual),_ler_interval_components(expected)
        assert len(a)==len(b),body
        for found,wanted in zip(a,b):
            assert found.left_open==wanted.left_open and found.right_open==wanted.right_open,body
            for v,w in zip((found.start,found.end),(wanted.start,wanted.end)):
                if w in (-_INF,_INF):
                    assert v==w,body
                else:
                    assert abs(float(v)-float(w))<1e-8,body
    assert body["result_latex"],body


# R/M/T: 25 source rows; explicit interval suffixes are part of the HTTP
# input contract, not post-filtered by the oracle. Isolated points matter.
_a = sp.asin(sp.Rational(1,4))
_h = sp.log(2+sp.sqrt(3))
_LER_IN_RMT = [
 ("IN-R-01",r"\sqrt{x-2}<3","sqrt(x-2)<3",_I.Ropen(2,11)),
 ("IN-R-02",r"\sqrt[3]{x}<2","cbrt(x)<2",_O(-_INF,8)),
 ("IN-R-03",r"\frac{1}{\sqrt{x}}<\frac{1}{2}","1/sqrt(x)<1/2",_O(4,_INF)),
 ("IN-R-04",r"\sqrt{x^{2}-1}\ge 2","sqrt(x^2-1)>=2",sp.Union(_I(-_INF,-sp.sqrt(5)),_I(sp.sqrt(5),_INF))),
 ("IN-R-05",r"\sqrt{x+1}>x-1","sqrt(x+1)>x-1",_I.Ropen(-1,3)),
 ("IN-R-06",r"\sqrt{4-x^{2}}>x","sqrt(4-x^2)>x",_I.Ropen(-2,sp.sqrt(2))),
 ("IN-R-07",r"\sqrt{x^{2}+1}<x+1","sqrt(x^2+1)<x+1",_O(0,_INF)),
 ("IN-R-08",r"\sqrt{x}+\sqrt{x+3}<3","sqrt(x)+sqrt(x+3)<3",_I.Ropen(0,1)),
 ("IN-R-09",r"x^{2/3}>1","x^(2/3)>1",sp.Union(_O(-_INF,-1),_O(1,_INF))),
 ("IN-M-01",r"\left(x^{2}-4\right)\ln x>0","(x^2-4)*ln(x)>0",sp.Union(_O(0,1),_O(2,_INF))),
 ("IN-M-02",r"\frac{\ln x}{x^{2}-1}>0","ln(x)/(x^2-1)>0",sp.Union(_O(0,1),_O(1,_INF))),
 ("IN-M-03",r"\frac{e^{x}-1}{x^{2}-1}\ge 0","(exp(x)-1)/(x^2-1)>=0",sp.Union(_I.Lopen(-1,0),_O(1,_INF))),
 ("IN-M-04",r"\sqrt{x}\,(x-1)(x-3)\le 0","sqrt(x)*(x-1)*(x-3)<=0",sp.Union(sp.FiniteSet(0),_I(1,3))),
 ("IN-M-05",r"\left(x^{2}-1\right)e^{x}<0","(x^2-1)*exp(x)<0",_O(-1,1)),
 ("IN-M-06",r"\frac{e^{x}-1}{x}>0","(exp(x)-1)/x>0",sp.Union(_O(-_INF,0),_O(0,_INF))),
 ("IN-M-07",r"x\ln x-x+1\ge 0","x*ln(x)-x+1>=0",_O(0,_INF)),
 ("IN-M-08",r"\ln x<\sqrt{x}","ln(x)<sqrt(x)",_O(0,_INF)),
 ("IN-M-09",r"\sqrt{x}\,\ln x<0","sqrt(x)*ln(x)<0",_O(0,1)),
 ("IN-T-01",r"\ln(\sin x)<0,\quad x\in(0,\pi)","ln(sin(x))<0, x in (0,pi)",sp.Union(_O(0,sp.pi/2),_O(sp.pi/2,sp.pi))),
 ("IN-T-02",r"e^{\cos x}>1,\quad x\in[0,2\pi]","exp(cos(x))>1, x in [0,2*pi]",sp.Union(_I.Ropen(0,sp.pi/2),_I.Lopen(3*sp.pi/2,2*sp.pi))),
 ("IN-T-03",r"\sqrt{\cos x}\ge\frac{\sqrt{2}}{2},\quad x\in[-\pi,\pi]","sqrt(cos(x))>=sqrt(2)/2, x in [-pi,pi]",_I(-sp.pi/3,sp.pi/3)),
 ("IN-T-04",r"e^{x}\sin x>0,\quad x\in(0,2\pi)","exp(x)*sin(x)>0, x in (0,2*pi)",_O(0,sp.pi)),
 ("IN-T-05",r"\sqrt{\lvert\sin x\rvert}<\frac{1}{2},\quad x\in[0,2\pi)","sqrt(abs(sin(x)))<1/2, x in [0,2*pi)",sp.Union(_I.Ropen(0,_a),_O(sp.pi-_a,sp.pi+_a),_O(2*sp.pi-_a,2*sp.pi))),
 ("IN-T-06",r"\ln(\cosh x)<\ln 2","ln(cosh(x))<ln(2)",_O(-_h,_h)),
 ("IN-T-07",r"\arctan\left(e^{x}\right)>\frac{\pi}{4}","atan(exp(x))>pi/4",_O(0,_INF)),
]

@pytest.mark.parametrize("case,latex,expression,expected",_LER_IN_RMT,ids=[v[0] for v in _LER_IN_RMT])
def test_ler_in_rmt_http(case,latex,expression,expected):
    assert latex in next(row for row in rows if f"| {case} |" in row)
    with TestClient(app) as client:
        response=client.post("/api/v1/inequality",json={"inequality":expression,"variable":"x"})
    assert response.status_code==200,response.text
    body=response.json()
    assert body["success"] is True,body
    actual_text=body["result_text"]
    assert actual_text and len(actual_text)<2000,body
    actual=sp.sympify(actual_text,locals={"Reals":sp.S.Reals,"EmptySet":sp.S.EmptySet})
    assert isinstance(actual,sp.Set),body
    assert actual==expected or actual.symmetric_difference(expected)==sp.S.EmptySet,body
    assert body["result_latex"],body


def test_ler_bounded_inequality_rejects_invalid_literal():
    with TestClient(app) as client:
        for source in ("ln(sin(x))<0, x in (foo,pi)",
                       "ln(sin(x))<0, y in (0,pi)",
                       "ln(sin(x))<0, x in (pi,0)"):
            result=client.post("/api/v1/inequality",json={"inequality":source,"variable":"x"})
            assert result.status_code==200,result.text
            assert result.json()["success"] is False,result.text

def test_ler_bounded_periodic_shift_and_closed_endpoint():
    with TestClient(app) as client:
        result=client.post("/api/v1/inequality",json={"inequality":"exp(cos(x))>1, x in [-2*pi,0]","variable":"x"})
        body=result.json()
        assert body["success"] is True,body
        actual=sp.sympify(body["result_text"])
        assert actual==sp.Union(_I.Ropen(-2*sp.pi,-3*sp.pi/2),_I.Lopen(-sp.pi/2,0))


# LER LM-L/E/R: source-derived exact results from Taylor coefficients,
# growth comparison, rationalization, and independent one-sided limits.
# Two parameter-dependent E rows are intentionally deferred, not xfailed.
_LM_LE_R = [
 ("LM-L-01","ln(1+x)/x","0","both",1),
 ("LM-L-02","ln(1+3*x)/x","0","both",3),
 ("LM-L-03","ln(x)/(x-1)","1","both",1),
 ("LM-L-04","(x-ln(1+x))/x^2","0","both",sp.Rational(1,2)),
 ("LM-L-05","ln(x)","0","right",-sp.oo),
 ("LM-L-06","ln(abs(x))","0","both",-sp.oo),
 ("LM-L-07","ln(x)/x","oo","both",0),
 ("LM-L-08","ln(x)/sqrt(x)","oo","both",0),
 ("LM-L-09","ln(x^2+1)/ln(x)","oo","both",2),
 ("LM-L-10","x*ln(x)","0","right",0),
 ("LM-L-11","ln(x+1)-ln(x)","oo","both",0),
 ("LM-L-12","1/ln(x)-1/(x-1)","1","both",sp.Rational(1,2)),
 ("LM-L-13","1/x-1/ln(1+x)","0","right",-sp.Rational(1,2)),
 ("LM-L-14","ln(1+exp(x))/x","oo","both",1),
 ("LM-L-15","ln(1+exp(x))/exp(x)","-oo","both",1),
 ("LM-E-01","(exp(x)-1)/x","0","both",1),
 ("LM-E-03","(exp(2*x)-1)/ln(1+3*x)","0","both",sp.Rational(2,3)),
 ("LM-E-04","(exp(x)-1-x)/x^2","0","both",sp.Rational(1,2)),
 ("LM-E-06","exp(x)","-oo","both",0),
 ("LM-E-07","x^100/exp(x)","oo","both",0),
 ("LM-E-08","exp(x)/x^100","oo","both",sp.oo),
 ("LM-E-09","(2^x+3^x)/(3^x+4^x)","oo","both",0),
 ("LM-E-10","x-ln(exp(x)+1)","oo","both",0),
 ("LM-E-11","x*(exp(1/x)-1)","oo","both",1),
 ("LM-E-12","x^2*(exp(1/x)-1-1/x)","oo","both",sp.Rational(1,2)),
 ("LM-E-13","exp(-1/x)","0","right",0),
 ("LM-E-14","exp(-1/x)","0","left",sp.oo),
 ("LM-E-15","exp(-1/x)","0","both","DNE"),
 ("LM-E-16","exp(-1/x^2)","0","both",0),
 ("LM-E-17","exp(-1/x^2)/x^10","0","both",0),
 ("LM-R-01","(sqrt(1+x)-1)/x","0","both",sp.Rational(1,2)),
 ("LM-R-02","(cbrt(1+x)-1)/x","0","both",sp.Rational(1,3)),
 ("LM-R-03","(sqrt(x)-2)/(x-4)","4","both",sp.Rational(1,4)),
 ("LM-R-04","(cbrt(x)-2)/(x-8)","8","both",sp.Rational(1,12)),
 ("LM-R-05","(sqrt(1+x)-sqrt(1-x))/x","0","both",1),
 ("LM-R-06","(sqrt(1+x)-1-x/2)/x^2","0","both",-sp.Rational(1,8)),
 ("LM-R-07","sqrt(x^2+x)-x","oo","both",sp.Rational(1,2)),
 ("LM-R-08","sqrt(x^2+1)-sqrt(x^2-1)","oo","both",0),
 ("LM-R-09","sqrt(x+sqrt(x))-sqrt(x)","oo","both",sp.Rational(1,2)),
 ("LM-R-10","cbrt(x^3+x^2)-x","oo","both",sp.Rational(1,3)),
 ("LM-R-11","sqrt(x^2+1)/x","oo","both",1),
 ("LM-R-12","sqrt(x^2+1)/x","-oo","both",-1),
 ("LM-R-13","sqrt(4*x^2+x)/(x+1)","-oo","both",-2),
 ("LM-R-14","sqrt(x)*ln(x)","0","right",0),
 ("LM-R-15","abs(x)/x","0","both","DNE"),
]

@pytest.mark.parametrize("case,expr,point,direction,expected",_LM_LE_R,ids=[v[0] for v in _LM_LE_R])
def test_ler_lm_le_r_http(case,expr,point,direction,expected):
    row=next(row for row in rows if f"| {case} |" in row)
    assert r"\lim_" in row
    with TestClient(app) as client:
        response=client.post("/api/v1/limit",json={"expression":expr,"variable":"x","point":point,"direction":direction})
    assert response.status_code==200,response.text
    body=response.json()
    assert body["success"] is True,body
    if expected=="DNE":
        assert body["result_text"]=="DNE",body
    else:
        actual=sp.sympify(body["result_text"])
        assert actual==expected or (actual.is_finite is True and sp.simplify(actual-expected)==0),body
    assert body["result_latex"],body

@pytest.mark.parametrize("expr,side,expected",[("exp(-1/x)","left",sp.oo),("exp(-1/x)","right",0),("abs(x)/x","left",-1),("abs(x)/x","right",1)])
def test_ler_lm_direction_controls(expr,side,expected):
    with TestClient(app) as client:
        response=client.post("/api/v1/limit",json={"expression":expr,"variable":"x","point":"0","direction":side})
    body=response.json()
    assert response.status_code==200 and body["success"] is True,body
    assert sp.sympify(body["result_text"])==expected,body


def test_real_cbrt_limit_neighbor_sign_and_fail_closed():
    from app.services.phase2_service import compute_limit, _bounded_real_cbrt_limit_source
    x=sp.Symbol("x")
    with TestClient(app) as client:
        for expression,point,expected in (
            ("(cbrt(x)-3)/(x-27)","27",sp.Rational(1,27)),
            ("(cbrt(x)+2)/(x+8)","-8",sp.Rational(1,12)),
            ("cbrt(-x^3)/x","oo",-1),
            ("cbrt(x^3)/x","-oo",1),
        ):
            response=client.post("/api/v1/limit",json={"expression":expression,"variable":"x","point":point,"direction":"both"})
            assert response.status_code==200,response.text
            body=response.json()
            assert body["success"] is True,body
            assert sp.simplify(sp.sympify(body["result_text"])-expected)==0,body
    assert _bounded_real_cbrt_limit_source("cbrt(x)/x",x,sp.S.Zero,"both") is None
    assert _bounded_real_cbrt_limit_source("cbrt(x+y)",x,sp.oo,"both") is None
    assert _bounded_real_cbrt_limit_source("cbrt(sin(x))",x,sp.oo,"both") is None
    assert _bounded_real_cbrt_limit_source("(-8)^(1/3)",x,sp.oo,"both") is None
    actual=compute_limit("(-8)^(1/3)","x","0","both").value
    assert sp.simplify(sp.expand_complex(actual)-(1+sp.sqrt(3)*sp.I))==0


# Frozen LM-M/T nonparametric batch; expected constants follow elementary
# log transformations, Taylor series, squeeze and distinct subsequences.
_LM_MT = [
 ("LM-M-01",r"\left(1+\frac{1}{x}\right)^{x}","(1+1/x)^x","oo","both",sp.E),
 ("LM-M-02",r"(1+x)^{1/x}","(1+x)^(1/x)","0","both",sp.E),
 ("LM-M-06",r"\left(1+\frac{1}{x^{2}}\right)^{x}","(1+1/x^2)^x","oo","both",1),
 ("LM-M-07",r"x^{x}","x^x","0","right",1),
 ("LM-M-08",r"x^{\sin x}","x^sin(x)","0","right",1),
 ("LM-M-09",r"x^{1/x}","x^(1/x)","oo","both",1),
 ("LM-M-17",r"\frac{1}{x}","1/x","0","both","DNE"),
 ("LM-M-18",r"\frac{1}{x^{2}}","1/x^2","0","both",sp.oo),
 ("LM-T-01",r"\frac{e^{\sin x}-1}{x}","(exp(sin(x))-1)/x","0","both",1),
 ("LM-T-02",r"\frac{\ln(\cos x)}{x^{2}}","ln(cos(x))/x^2","0","both",-sp.Rational(1,2)),
 ("LM-T-03",r"\frac{e^{x^{2}}-\cos x}{x^{2}}","(exp(x^2)-cos(x))/x^2","0","both",sp.Rational(3,2)),
 ("LM-T-05",r"\frac{\sqrt{1+\sin x}-\sqrt{1-\sin x}}{x}","(sqrt(1+sin(x))-sqrt(1-sin(x)))/x","0","both",1),
 ("LM-T-07",r"\frac{\sqrt{1+x^{2}}-\cos x}{x^{2}}","(sqrt(1+x^2)-cos(x))/x^2","0","both",1),
 ("LM-T-16",r"e^{-x}\sin x","exp(-x)*sin(x)","oo","both",0),
 ("LM-T-17",r"\frac{\sin x}{\ln x}","sin(x)/ln(x)","oo","both",0),
 ("LM-T-20",r"\sin\frac{1}{x}","sin(1/x)","0","both","DNE"),
]

@pytest.mark.parametrize("case,fragment,expr,point,direction,expected",_LM_MT,ids=[v[0] for v in _LM_MT])
def test_ler_lm_mt_http(case,fragment,expr,point,direction,expected):
    row=next(row for row in rows if f"| {case} |" in row)
    assert fragment in row, (case,row)
    with TestClient(app) as client:
        response=client.post("/api/v1/limit",json={"expression":expr,"variable":"x","point":point,"direction":direction})
    assert response.status_code==200,response.text
    body=response.json()
    assert body["success"] is True,body
    if expected=="DNE":
        assert body["result_text"]=="DNE",body
        assert body["result_latex"],body
    else:
        actual=sp.sympify(body["result_text"])
        assert actual==expected or (actual.is_finite is True and sp.simplify(actual-expected)==0),body

def test_ler_lm_mt_neighbor_controls():
    with TestClient(app) as client:
        for expression,point,expected in (
            ("(1+3/t)^t","oo",sp.exp(3)),
            ("(1+5*t)^(1/t)","0",sp.exp(5)),
            ("(1+7/t^3)^t","oo",1),
            ("ln(cos(3*t))/t^2","0",-sp.Rational(9,2)),
            ("exp(-4*t)*cos(t)","oo",0),
        ):
            response=client.post("/api/v1/limit",json={"expression":expression,"variable":"t","point":point,"direction":"both"})
            assert response.status_code==200,response.text
            body=response.json()
            assert body["success"] is True,body
            assert sp.simplify(sp.sympify(body["result_text"])-expected)==0,body


# Native HTTP witnesses for the next nonparametric limits. The fragments
# identify the expression in the immutable source; the expected values
# follow log transforms, Taylor expansions, MVT and dominant exponential.
_LM_MT2=[
 ("LM-M-04",r"\lim_{x\to\infty}\left(\frac{x+1}{x-1}\right)^{x}","((x+1)/(x-1))^x","oo","both",sp.exp(2)),
 ("LM-M-05",r"\lim_{x\to\infty}\left(\frac{x^{2}+1}{x^{2}-1}\right)^{x^{2}}","((x^2+1)/(x^2-1))^(x^2)","oo","both",sp.exp(2)),
 ("LM-M-14",r"\lim_{x\to\infty}\frac{3^{x}+2^{x}}{3^{x}-2^{x}}","(3^x+2^x)/(3^x-2^x)","oo","both",1),
 ("LM-T-04",r"\lim_{x\to 0}\frac{\ln(1+\tan x)}{\sin 2x}","ln(1+tan(x))/sin(2*x)","0","both",sp.Rational(1,2)),
 ("LM-T-06",r"\lim_{x\to 0}\frac{e^{x}-e^{\sin x}}{x-\sin x}","(exp(x)-exp(sin(x)))/(x-sin(x))","0","both",1),
 ("LM-T-08",r"\lim_{x\to 0}(\cos x)^{1/x^{2}}","cos(x)^(1/x^2)","0","both",sp.exp(-sp.Rational(1,2))),
 ("LM-T-09",r"\lim_{x\to 0}\left(\frac{\sin x}{x}\right)^{1/x^{2}}","(sin(x)/x)^(1/x^2)","0","both",sp.exp(-sp.Rational(1,6))),
 ("LM-T-10",r"\lim_{x\to\infty}\left(\cos\frac{1}{x}\right)^{x^{2}}","cos(1/x)^(x^2)","oo","both",sp.exp(-sp.Rational(1,2))),
 ("LM-T-11",r"\lim_{x\to\frac{\pi}{4}}(\tan x)^{\tan 2x}","tan(x)^tan(2*x)","pi/4","both",sp.exp(-1)),
 ("LM-T-12",r"\lim_{x\to\frac{\pi}{2}}(\sin x)^{\tan x}","sin(x)^tan(x)","pi/2","both",1),
 ("LM-T-13",r"\lim_{x\to 0^{+}}(\sin x)^{\tan x}","sin(x)^tan(x)","0","right",1),
 ("LM-T-14",r"\lim_{x\to 0}\left(\frac{1}{x}-\frac{1}{e^{x}-1}\right)","1/x-1/(exp(x)-1)","0","both",sp.Rational(1,2)),
 ("LM-T-15",r"\lim_{x\to\frac{\pi}{2}^{-}}(\sec x-\tan x)","sec(x)-tan(x)","pi/2","left",0),
 ("LM-T-18",r"\lim_{x\to\infty}\arctan(\ln x)","atan(ln(x))","oo","both",sp.pi/2),
 ("LM-T-19",r"\lim_{x\to\infty}\left(\operatorname{arsinh}x-\ln x\right)","asinh(x)-ln(x)","oo","both",sp.log(2)),
]
@pytest.mark.parametrize("case,source_literal,expr,point,direction,expected",_LM_MT2,ids=[v[0] for v in _LM_MT2])
def test_ler_lm_mt2_http(case,source_literal,expr,point,direction,expected):
    row=next(row for row in rows if f"| {case} |" in row)
    assert r"\lim_" in row
    literal=row.split("\x60")[1]
    assert literal==source_literal,(case,literal,source_literal)
    with TestClient(app) as client:
        response=client.post("/api/v1/limit",json={"expression":expr,"variable":"x","point":point,"direction":direction})
    assert response.status_code==200,response.text
    body=response.json()
    assert body["success"] is True,body
    actual=sp.sympify(body["result_text"])
    assert actual==expected or (actual.is_finite is True and sp.simplify(actual-expected)==0),body
    assert body["result_latex"],body

def test_ler_lm_mt2_neighbor_controls():
    with TestClient(app) as client:
        for expr,point,want in (
            ("((t+2)/(t-3))^t","oo",sp.exp(5)),
            ("((t^3+4)/(t^3-2))^(t^3)","oo",sp.exp(6)),
            ("(2^t+7^t)/(2^t-7^t)","oo",-1),
            ("(exp(3*t)-exp(3*sin(t)))/(t-sin(t))","0",3),
        ):
            result=client.post("/api/v1/limit",json={"expression":expr,"variable":"t","point":point,"direction":"both"})
            assert result.status_code==200,result.text
            body=result.json()
            assert body["success"] is True,body
            assert sp.simplify(sp.sympify(body["result_text"])-want)==0,body
