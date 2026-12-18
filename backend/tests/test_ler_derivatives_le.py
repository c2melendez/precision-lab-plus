"""Exact frozen source and independently specified analytic derivative formulas."""
import gzip
import hashlib
from pathlib import Path
import pytest
import sympy as sp
from fastapi.testclient import TestClient
from app.main import app
raw=gzip.decompress((Path(__file__).resolve().parents[2]/"qa/certification/legacy_sources/matriz_log_exp_radicales.md.gz").read_bytes())
assert hashlib.sha256(raw).hexdigest()=="bb7030e28f11b2bfb61b6c7d64e3d4e1c758702cc15d2d0cffc0304433fd4912"
rows=[
    ("DV-L-01","\\frac{d}{dx}\\ln x","ln(x)","1/x",1,[0.5,2,4]),
    ("DV-L-03","\\frac{d}{dx}\\ln\\left(x^{2}+1\\right)","ln(x^2+1)","2*x/(x^2+1)",1,[-2,0,3]),
    ("DV-L-04","\\frac{d}{dx}\\ln\\lvert x\\rvert","ln(abs(x))","1/x",1,[-3,-0.5,2]),
    ("DV-L-05","\\frac{d}{dx}\\ln(\\ln x)","ln(ln(x))","1/(x*ln(x))",1,[1.5,2,4]),
    ("DV-L-06","\\frac{d}{dx}\\left(x\\ln x-x\\right)","x*ln(x)-x","ln(x)",1,[0.5,2,4]),
    ("DV-L-07","\\frac{d}{dx}\\ln\\left(\\frac{1+x}{1-x}\\right)","ln((1+x)/(1-x))","2/(1-x^2)",1,[-0.5,0,0.7]),
    ("DV-L-08","\\frac{d}{dx}\\log_{2}(3x+1)","ln(3*x+1)/ln(2)","3/((3*x+1)*ln(2))",1,[0,0.5,2]),
    ("DV-L-09","\\frac{d}{dx}\\frac{\\ln x}{x}","ln(x)/x","(1-ln(x))/x^2",1,[0.5,2,4]),
    ("DV-L-10","\\frac{d}{dx}\\ln\\left(x+\\sqrt{x^{2}+1}\\right)","ln(x+sqrt(x^2+1))","1/sqrt(x^2+1)",1,[-2,0,3]),
    ("DV-L-11","\\frac{d}{dx}\\ln\\left(x+\\sqrt{x^{2}-1}\\right)","ln(x+sqrt(x^2-1))","1/sqrt(x^2-1)",1,[1.5,2,4]),
    ("DV-L-12","\\frac{d^{2}}{dx^{2}}\\ln x","ln(x)","-1/x^2",2,[0.5,2,4]),
    ("DV-L-13","\\frac{d^{2}}{dx^{2}}\\left(x\\ln x\\right)","x*ln(x)","1/x",2,[0.5,2,4]),
    ("DV-E-01","\\frac{d}{dx}e^{x}","exp(x)","exp(x)",1,[-1,0,2]),
    ("DV-E-03","\\frac{d}{dx}e^{x^{2}}","exp(x^2)","2*x*exp(x^2)",1,[-1,0,1.5]),
    ("DV-E-04","\\frac{d}{dx}\\left(xe^{-x}\\right)","x*exp(-x)","(1-x)*exp(-x)",1,[-1,0,2]),
    ("DV-E-05","\\frac{d}{dx}2^{x^{2}}","2^(x^2)","2*x*2^(x^2)*ln(2)",1,[-1,0,1.5]),
    ("DV-E-06","\\frac{d}{dx}e^{e^{x}}","exp(exp(x))","exp(x)*exp(exp(x))",1,[-1,0,1]),
    ("DV-E-07","\\frac{d}{dx}\\frac{e^{x}}{1+e^{x}}","exp(x)/(1+exp(x))","exp(x)/(1+exp(x))^2",1,[-2,0,2]),
    ("DV-E-08","\\frac{d}{dx}e^{-x^{2}/2}","exp(-x^2/2)","-x*exp(-x^2/2)",1,[-2,0,2]),
    ("DV-E-09","\\frac{d}{dx}\\ln\\left(e^{x}+e^{-x}\\right)","ln(exp(x)+exp(-x))","tanh(x)",1,[-2,0,2]),
    ("DV-E-10","\\frac{d^{3}}{dx^{3}}\\left(x^{2}e^{x}\\right)","x^2*exp(x)","exp(x)*(x^2+6*x+6)",3,[-1,0,2]),
]
@pytest.mark.parametrize("case,literal,expression,oracle,order,points",rows,ids=[r[0] for r in rows])
def test_literal_derivative(case,literal,expression,oracle,order,points):
    row=next(r for r in raw.decode("utf-8-sig").splitlines() if f"| {case} |" in r)
    assert row.split("\x60")[1]==literal
    with TestClient(app) as client:
        response=client.post("/api/v1/derivative",json={"expression":expression,"variable":"x","order":order})
    assert response.status_code==200,response.text
    body=response.json()
    assert body["success"] is True,body
    x=sp.Symbol("x",real=True)
    locals_={"x":x,"abs":sp.Abs,"ln":sp.log}
    actual=sp.sympify(body["result_text"],locals=locals_)
    expected=sp.sympify(oracle,locals=locals_)
    # Exact analytic identity; exponential normal form also proves tanh
    # identities without weakening equality to sampled numerical agreement.
    assert not actual.has(sp.Derivative),body
    assert sp.simplify((actual-expected).rewrite(sp.exp))==0,body
    for point in points:
        v=float(expected.subs(x,point))
        assert float(actual.subs(x,point))==pytest.approx(v,rel=1e-8,abs=1e-8)
    assert body["result_latex"]


@pytest.mark.parametrize("expression,variable,formula,points,singularity",[
    ("ln(abs(x))","x","1/x",[-3,2],0),
    ("ln(abs(3*t-6))","t","1/(t-2)",[-1,4],2),
    ("ln(abs(-2*y+1))","y","-2/(-2*y+1)",[-1,2],0.5),
    ("ln(abs(t/3+1/2))","t","1/(t+3/2)",[-3,0],-1.5),
    ("ln(abs(2*(t-1)))","t","1/(t-1)",[-1,3],1),
])
def test_real_log_absolute_affine_domain(expression,variable,formula,points,singularity):
    v=sp.Symbol(variable,real=True)
    expected=sp.sympify(formula,locals={variable:v})
    with TestClient(app) as client:
        payload={"expression":expression,"variable":variable,"order":1}
        body=client.post("/api/v1/derivative",json=payload).json()
        assert body["success"] is True,body
        actual=sp.sympify(body["result_text"],locals={variable:v})
        assert not actual.has(sp.Derivative),body
        assert sp.simplify(actual-expected)==0,body
        assert any("dominio real" in warning for warning in body["warnings"]),body
        for point in points:
            value=client.post("/api/v1/derivative",json=dict(payload,real_point=str(point))).json()
            assert value["success"] is True,value
            assert float(sp.sympify(value["result_text"]))==pytest.approx(float(expected.subs(v,point)),rel=1e-8,abs=1e-8)
        undefined=client.post("/api/v1/derivative",json=dict(payload,real_point=str(singularity))).json()
        assert undefined["success"] is False,undefined


@pytest.mark.parametrize("expression",["t/t","0*(1/t)","t*t-t*t+t","t+1/0","t+q","t*t"])
def test_affine_recognizer_preserves_unresolved_domains(expression):
    from app.services.derivative_service import _rational_affine_coefficients
    # Use unevaluated ASTs so algebraic cancellation cannot erase a hole
    # before we decide whether the special real derivative rule applies.
    v=sp.Symbol("t")
    tree=sp.sympify(expression,locals={"t":v},evaluate=False)
    assert _rational_affine_coefficients(tree,v) is None
