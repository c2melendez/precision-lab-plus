"""Independent boundary oracles for the general real affine radical family."""
import pytest
import sympy as sp
from fastapi.testclient import TestClient
from app.main import app

I=sp.Interval
R=sp.Rational
CASES=[
 ("sqrt(x-2)<3","x",I.Ropen(2,11)),
 ("sqrt(x-5)<4","x",I.Ropen(5,21)),
 ("sqrt(2*x+3)<=5","x",I(R(-3,2),11)),
 ("sqrt(-2*x+3)>3","x",I.open(-sp.oo,-3)),
 ("sqrt(-2*x+3)<=3","x",I(-3,R(3,2))),
 ("sqrt(3*t-1)<=0","t",sp.FiniteSet(R(1,3))),
 ("sqrt(3*t-1)<0","t",sp.S.EmptySet),
 ("sqrt(x+4)>-1","x",I(-4,sp.oo)),
 ("sqrt(x+4)<=-1","x",sp.S.EmptySet),
 ("4>sqrt(x-5)","x",I.Ropen(5,21)),
 ("sqrt(-x+1)>=0","x",I(-sp.oo,1)),
 ("sqrt(x)>0","x",I.open(0,sp.oo)),
]
@pytest.mark.parametrize("source,var,expected",CASES,ids=[row[0] for row in CASES])
def test_affine_radical_native(source,var,expected):
    with TestClient(app) as client:
        response=client.post("/api/v1/inequality",json={"inequality":source,"variable":var})
    assert response.status_code==200,response.text
    result=response.json()
    assert result["success"] is True,result
    actual=sp.sympify(result["result_text"],locals={"Reals":sp.S.Reals,"EmptySet":sp.S.EmptySet})
    assert actual==expected,result


@pytest.mark.parametrize("relation,expected",[
    (sp.S.true,sp.S.Reals),(sp.S.false,sp.S.EmptySet),
    (sp.Lt(1,2),sp.S.Reals),(sp.Gt(1,2),sp.S.EmptySet),
])
def test_constant_comparison_dispatch(relation,expected):
    from app.services.phase2_service import compute_inequality, _affine_radical_inequality
    assert _affine_radical_inequality(relation,sp.Symbol("x")) is None
    result=compute_inequality(relation,"x")
    assert result.solution_set==expected
    assert result.warnings==[]

@pytest.mark.parametrize("source,expected",[
    ("1<2",sp.S.Reals),("2<1",sp.S.EmptySet),
    ("2<=2",sp.S.Reals),("2>2",sp.S.EmptySet),
])
def test_constant_comparison_http(source,expected):
    with TestClient(app) as client:
        response=client.post("/api/v1/inequality",json={"inequality":source,"variable":"x"})
    assert response.status_code==200,response.text
    result=response.json()
    assert result["success"] is True,result
    assert sp.sympify(result["result_text"],locals={"Reals":sp.S.Reals,"EmptySet":sp.S.EmptySet})==expected
