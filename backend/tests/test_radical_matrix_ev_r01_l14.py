"""Log/Exp/Rad matrix EV-R-01..14: radicals.

Bilateral coverage for the radical rows of matriz_log_exp_radicales. The
matrix mixes integer roots, exact radical forms, two branch-convention rows
and one complex row, so each row is asserted against its documented oracle.

Channel note: Plus certifies this matrix on its ASCII/SymPy channel, except
the odd-index radical rows (EV-R-03/EV-R-05), whose contractual input is the
LaTeX radical notation that distinguishes the real odd root from the
principal complex branch. EV-R-14 keeps the principal branch for fractional
powers, as declared in MANUAL_CAPABILITY_GAPS.
"""
from pathlib import Path
import gzip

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


def test_ev_r_source_rows_present():
    for index in range(1, 15):
        case_id = f"EV-R-{index:02d}"
        assert _row(case_id), f"{case_id} row missing"


EXACT = {
    "EV-R-01": ("sqrt(16)", 4),
    "EV-R-02": ("27^(1/3)", 3),
    "EV-R-03": (r"\sqrt[3]{-8}", -2),
    "EV-R-04": ("81^(1/4)", 3),
    "EV-R-05": (r"\sqrt[5]{-32}", -2),
    "EV-R-06": ("sqrt(12)", 2 * sp.sqrt(3)),
    "EV-R-07": ("sqrt(8)+sqrt(18)", 5 * sp.sqrt(2)),
    "EV-R-08": ("1/(sqrt(2)+1)", sp.sqrt(2)-1),
    "EV-R-09": ("2^(1/3)*4^(1/3)", 2),
    "EV-R-10": ("16^(3/4)", 8),
    "EV-R-11": ("sqrt(3+2*sqrt(2))", 1+sp.sqrt(2)),
    "EV-R-12": ("sqrt(5+2*sqrt(6))", sp.sqrt(2)+sp.sqrt(3)),
    "EV-R-13": ("sqrt(-4)", 2*sp.I),
    "EV-R-14": ("(-8)^(1/3)", 1+sp.sqrt(3)*sp.I),
}
IDS = [f"EV-R-{i:02d}" for i in range(1,15)]

@pytest.mark.parametrize("case_id", IDS, ids=IDS)
def test_ev_case(case_id):
    assert _row(case_id), case_id
    expression, expected = EXACT[case_id]
    with TestClient(app) as client:
        payload = _evaluate(client, expression)
    value = _value(payload)
    if case_id in ("EV-R-03","EV-R-05"):
        # Literal odd-root notation, not principal complex fractional power.
        assert payload["result_text"] == "-2", payload
    if case_id == "EV-R-14":
        value = sp.expand_complex(value)
    assert sp.simplify(value - expected) == 0, (case_id, payload)


def test_ev_r_oracles_anchored_to_frozen_rows():
    frozen = [
        ("EV-R-03", "-2"),
        ("EV-R-05", "-2"),
        ("EV-R-06", "2\\sqrt{3}"),
        ("EV-R-07", "5\\sqrt{2}"),
        ("EV-R-08", "\\sqrt{2}-1"),
        ("EV-R-09", "`2`"),
        ("EV-R-10", "`8`"),
        ("EV-R-11", "1+\\sqrt{2}"),
        ("EV-R-12", "\\sqrt{2}+\\sqrt{3}"),
    ]
    for case_id, reference in frozen:
        assert reference in _row(case_id), case_id


