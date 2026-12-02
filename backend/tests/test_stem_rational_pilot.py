"""Limited parity observation against frozen, independently verified PHUMA stimuli."""
import json
import math
import re
import os
from fractions import Fraction
from pathlib import Path
import pytest
from fastapi.testclient import TestClient

os.environ.setdefault("CORS_ORIGINS", "http://localhost:5173")
from app.main import app

CASES=json.loads((Path(__file__).resolve().parents[2]/"qa/stem/arithmetic-pilot.json").read_text(encoding="utf-8"))["cases"]
client=TestClient(app)

@pytest.mark.parametrize("case",CASES,ids=[case["id"] for case in CASES])
def test_stem_rational_pilot(case):
    assert reference(case) == Fraction(case["expected"])
    response=client.post("/api/v1/evaluate",json={"expression":case["expression"]})
    body=response.json()
    assert response.status_code == 200
    assert body["success"] is True, body
    assert Fraction(body["result_text"].replace(" ","")) == Fraction(case["expected"])
    assert body["result_approx"] == pytest.approx(float(Fraction(case["expected"])),rel=1e-12,abs=1e-12)

# Independent oracle: intentionally restricted to the frozen pilot grammar.
# No parser, SymPy, API result or expected key is used to calculate the root.
def reference(case):
    match = re.fullmatch(r"Calcula √\(([0-9]{1,6})/([0-9]{1,6})\) \+ ([0-9]{1,6})/([0-9]{1,6}) − ([0-9]{1,6})/([0-9]{1,6})\.", case["stimulus"])
    if match is None:
        raise ValueError("outside frozen pilot scope")
    fields = match.groups()
    a,b,c,d,e,f = map(int, fields)
    if min(b,d,f) == 0:
        raise ValueError("zero denominator")
    if case["expression"] != "sqrt({}/{})+{}/{}-{}/{}".format(*fields):
        raise ValueError("expression differs from stimulus")
    x = Fraction(a,b)
    n,q = math.isqrt(x.numerator),math.isqrt(x.denominator)
    if n*n != x.numerator or q*q != x.denominator:
        raise ValueError("nonrational principal root")
    return Fraction(n,q)+Fraction(c,d)-Fraction(e,f)

@pytest.mark.parametrize("case", CASES, ids=[case["id"] for case in CASES])
def test_rational_pilot_mutated_key_is_detected(case):
    exact = reference(case)
    assert exact == Fraction(case["expected"])
    # Mutate sign and value separately; all three frozen answers are nonzero.
    assert exact != -Fraction(case["expected"])
    assert exact != Fraction(case["expected"]) + 1

@pytest.mark.parametrize("case", CASES, ids=[case["id"] for case in CASES])
def test_rational_pilot_changed_expression_is_rejected(case):
    altered = dict(case, expression=case["expression"].replace("+", "-", 1))
    with pytest.raises(ValueError, match="differs from stimulus"):
        reference(altered)

@pytest.mark.parametrize("stimulus,expression,error", [
    ("Calcula √(1/0) + 1/2 − 1/2.", "sqrt(1/0)+1/2-1/2", "zero denominator"),
    ("Calcula √(2/3) + 1/2 − 1/2.", "sqrt(2/3)+1/2-1/2", "nonrational"),
    ("Calcula √(-1/4) + 1/2 − 1/2.", "sqrt(-1/4)+1/2-1/2", "outside frozen"),
])
def test_rational_pilot_out_of_scope_is_rejected_by_oracle(stimulus, expression, error):
    # This restriction belongs to the reference, not Plus's complex engine.
    with pytest.raises(ValueError, match=error):
        reference(dict(stimulus=stimulus, expression=expression))

def test_rational_pilot_zero_and_reduced_fraction():
    assert reference(dict(stimulus="Calcula √(0/4) + 1/2 − 1/2.",
                          expression="sqrt(0/4)+1/2-1/2")) == 0
    assert reference(dict(stimulus="Calcula √(4/16) + 1/2 − 1/2.",
                          expression="sqrt(4/16)+1/2-1/2")) == Fraction(1,2)
