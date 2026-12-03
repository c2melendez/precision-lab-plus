"""Log/Exp matrix EV-E-01..14: exponentials.

Bilateral coverage for the exponential rows of matriz_log_exp_radicales.
The frozen matrix mixes exact values, nine-decimal references and one
complex result, so each row is asserted against its documented oracle:
exact rows by symbolic equality, approximation rows by result_approx.
"""
from pathlib import Path
import gzip
import re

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


def test_ev_e_source_rows_present():
    for index in range(1, 15):
        case_id = f"EV-E-{index:02d}"
        assert _row(case_id), f"{case_id} row missing"


EXACT = {
    "EV-E-01": ("e^0", 1),
    "EV-E-03": ("2^10", 1024),
    "EV-E-04": ("2^(-3)", sp.Rational(1, 8)),
    "EV-E-05": ("8^(2/3)", 4),
    "EV-E-06": ("27^(-1/3)", sp.Rational(1, 3)),
    "EV-E-10": ("e^(ln(2)+ln(3))", 6),
    "EV-E-13": ("e^(I*pi)", -1),
}
APPROX = {
    "EV-E-02": ("e^(-1)", "0.367879441", 0.367879441),
    "EV-E-07": ("2^(sqrt(2))", "2.665144143", 2.665144143),
    "EV-E-08": ("pi^E", "22.459157718", 22.459157718),
    "EV-E-09": ("e^pi-pi", "19.999099979", 19.999099979),
    "EV-E-12": ("(1+1/1000)^1000", "2.716923932", 2.716923932),
}
IDS = [f"EV-E-{i:02d}" for i in range(1,15)]

@pytest.mark.parametrize("case_id", IDS, ids=IDS)
def test_ev_case(case_id):
    assert _row(case_id), case_id
    with TestClient(app) as client:
        if case_id in EXACT:
            expression, expected = EXACT[case_id]
            payload = _evaluate(client, expression)
            assert sp.simplify(_value(payload) - expected) == 0, payload
            if case_id == "EV-E-10":
                assert chr(96) + "6" + chr(96) in _row(case_id)
                assert payload["result_text"] == "6", payload
                assert payload["result_approx"] == 6.0, payload
        elif case_id in APPROX:
            expression, frozen, reference = APPROX[case_id]
            assert frozen in _row(case_id), case_id
            payload = _evaluate(client, expression)
            assert payload["success"] is True, payload
            assert not re.fullmatch(r"-?\d+(\.\d+)?([eE][+-]?\d+)?", payload["result_text"].strip()), payload
            assert abs(payload["result_approx"] - reference) <= 5e-10, payload
        elif case_id == "EV-E-11":
            assert "2.688117142" in _row(case_id)
            payload = _evaluate(client, "e^100")
            assert payload["success"] is True, payload
            assert "exp(" in payload["result_text"], payload
            assert abs(payload["result_approx"] / 1e43 - 2.688117142) <= 5e-10, payload
        elif case_id == "EV-E-14":
            # Declared convention; this is not proof of UI disclosure.
            payload = _evaluate(client, "0^0")
            assert sp.simplify(_value(payload) - 1) == 0, payload
        else:
            pytest.fail(f"Unimplemented frozen witness {case_id}")


