"""Trigonometry-adjacent matrix EV-L-01..14: logarithms over HTTP evaluate.

Plus accepts `log(x, b)` for base-b logarithms and simplifies ratios exactly
(log(8,4) = 3/2). EV-L-09 is covered by test_ev_case through
both ASCII and literal LaTeX inputs; retain the exact symbolic result and
numerical parity assertions in that test.
"""
from pathlib import Path
import gzip
import math

import pytest
import sympy as sp
from fastapi.testclient import TestClient

from app.main import app

SOURCE_GZ = (
    Path(__file__).resolve().parents[2]
    / "qa/certification/legacy_sources/matriz_log_exp_radicales.md.gz"
)


def _row(case_id: str) -> str:
    text = gzip.decompress(SOURCE_GZ.read_bytes()).decode("utf-8")
    return next((line for line in text.splitlines() if f"| {case_id} |" in line), "")


def _evaluate(client: TestClient, expression: str) -> dict:
    response = client.post("/api/v1/evaluate", json={"expression": expression})
    assert response.status_code == 200, response.text
    return response.json()


def _value(payload: dict):
    assert payload["success"] is True, payload
    return sp.sympify(payload["result_text"].replace("^", "**"))


def test_ev_l_source_rows_present():
    for i in range(1, 15):
        assert _row(f"EV-L-{i:02d}"), f"EV-L-{i:02d} row missing"


EXACT = {
    "EV-L-01": ("ln(E**3)", 3),
    "EV-L-02": ("log(8,2)", 3),
    "EV-L-03": ("log(0.001,10)", -3),
    "EV-L-04": ("log(1/27,3)", -3),
    "EV-L-06": ("log(8,4)", sp.Rational(3, 2)),
    "EV-L-07": ("log(2,8)", sp.Rational(1, 3)),
    "EV-L-10": ("ln(sqrt(E))", sp.Rational(1, 2)),
}
IDS = [f"EV-L-{i:02d}" for i in range(1,15)]

@pytest.mark.parametrize("case_id", IDS, ids=IDS)
def test_ev_case(case_id):
    assert _row(case_id), case_id
    with TestClient(app) as client:
        if case_id in EXACT:
            expression, expected = EXACT[case_id]
            payload = _evaluate(client, expression)
            assert sp.simplify(_value(payload) - expected) == 0, payload
        elif case_id == "EV-L-05":
            assert "0.693147181" in _row(case_id)
            assert abs(math.log(2)-0.693147181) <= 5e-10
            payload = _evaluate(client, "ln(2)")
            assert _value(payload) == sp.log(2), payload
            assert payload["success"] is True, payload
            assert abs(payload["result_approx"] - 0.693147181) <= 5e-10, payload
        elif case_id == "EV-L-08":
            assert "1.584962501" in _row(case_id)
            assert abs(math.log2(3)-1.584962501) <= 5e-10
            payload = _evaluate(client, "log(3,2)")
            assert payload["success"] is True, payload
            assert abs(payload["result_approx"] - 1.584962501) <= 5e-10, payload
            assert sp.simplify(_value(payload) - sp.log(3)/sp.log(2)) == 0, payload
        elif case_id == "EV-L-09":
            ascii_payload = _evaluate(client, "log(3,2)*log(4,3)")
            latex_payload = _evaluate(client, r"\log_{2}(3)\cdot\log_{3}(4)")
            assert sp.simplify(_value(ascii_payload) - 2) == 0, ascii_payload
            assert sp.simplify(_value(latex_payload) - 2) == 0, latex_payload
        elif case_id == "EV-L-11":
            assert "115.12925465" in _row(case_id)
            assert abs(50*math.log(10)-115.12925465) <= 5e-9
            payload = _evaluate(client, "ln(10^50)")
            assert abs(payload["result_approx"] - 115.12925465) <= 5e-8, payload
            assert sp.simplify(_value(payload) - 50 * sp.log(10)) == 0, payload
        elif case_id == "EV-L-12":
            payload = _evaluate(client, "ln(0)")
            assert payload["success"] is False and payload["error_code"] == "DOMAIN_ERROR", payload
        elif case_id == "EV-L-13":
            payload = _evaluate(client, "ln(-1)")
            assert sp.simplify(_value(payload) - sp.I * sp.pi) == 0, payload
        elif case_id == "EV-L-14":
            for expression in ("log(5,1)", "log(5,0)", "log(5,-2)"):
                payload = _evaluate(client, expression)
                assert payload["success"] is False, payload
                assert payload["error_code"] == "DOMAIN_ERROR", payload
                diagnostic = str(payload).lower()
                assert "base" in diagnostic or "logaritmo" in diagnostic, payload
        else:
            pytest.fail(f"Unimplemented frozen witness {case_id}")


