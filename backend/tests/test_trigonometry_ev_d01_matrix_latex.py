"""Exact original TR324 EV-D-01 literal and bounded sibling/security controls.

The historical strict xfail documented the unsupported literal HTTP channel.
The test-first failure is retained in Git history. This candidate makes that
same assertion mandatory rather than treating an XPASS as a certification.
"""
from pathlib import Path
import gzip
import hashlib
import pytest
import sympy as sp
from fastapi.testclient import TestClient
from app.main import app

LATEX_LITERAL = r"\sin\left(\frac{\pi}{6}\right)"
SOURCE = Path(__file__).resolve().parents[2] / "qa/certification/legacy_sources/ejercicios_trigonometria.md.gz"


def call(client, literal):
    response = client.post("/api/v1/evaluate", json={"expression": literal, "angle_unit": "rad"})
    assert response.status_code == 200, response.text
    return response.json()


def exact(payload, expected):
    assert payload["success"] is True, payload
    assert payload["result_text"], payload
    got = sp.sympify(payload["result_text"].replace("^", "**"))
    assert sp.simplify(got - expected) == 0, payload


def test_ev_d01_matrix_latex_literal_http():
    source = gzip.decompress(SOURCE.read_bytes())
    assert hashlib.sha256(source).hexdigest() == "8d3904fd1c53f8af694caf66171b99caf821ca5d94dfbef8677d73b7a76054f7"
    rows = [line for line in source.decode().splitlines() if line.startswith("| EV-D-01 |")]
    assert len(rows) == 1
    assert LATEX_LITERAL in rows[0] and r"\frac{1}{2}" in rows[0]
    with TestClient(app) as client:
        exact(call(client, LATEX_LITERAL), sp.Rational(1, 2))
        exact(call(client, "sin(pi/6)"), sp.Rational(1, 2))


@pytest.mark.parametrize("literal,expected", [
    (r"\cos\left(\frac{\pi}{3}\right)", sp.Rational(1, 2)),
    (r"\tan(\frac{\pi}{4})", sp.Integer(1)),
    (r"\sec\left(\frac{\pi}{3}\right)", sp.Integer(2)),
    (r"\csc(\frac{\pi}{6})", sp.Integer(2)),
    (r"\cot(\frac{\pi}{4})", sp.Integer(1)),
    (r"\sin(\frac{-\pi}{6})", -sp.Rational(1, 2)),
    (r"\sin(\frac{5\pi}{6})", sp.Rational(1, 2)),
    (r"\cos(\frac{2\pi}{3})", -sp.Rational(1, 2)),
    (r"\sin\left( \frac{ +\pi }{ 6 } \right)", sp.Rational(1, 2)),
])
def test_bounded_rational_pi_literals(literal, expected):
    with TestClient(app) as client:
        exact(call(client, literal), expected)


@pytest.mark.parametrize("literal", [
    r"\sin\left(\frac{\pi}{6})",
    r"\sin(\frac{\pi}{6}\right)",
    r"\sin\left(\frac{\pi}{6}\right]",
    r"\sin\left(\frac{\pi}{0}\right)",
    r"\sin\left(\frac{\pi}{}\right)",
    r"\sin\left(\frac{\pi}{6+1}\right)",
    r"\sin\left(\frac{\pi}{x}\right)",
    r"\sin\left(\frac{\pi}{6}\right).__class__",
    r"\sin\left(\frac{\pi}{6}\right)\input{secret}",
    r"\unknown\left(\frac{\pi}{6}\right)",
    r"\sin\left(\frac{\pi}{6}\right)+__import__('os')",
    r"\sin\left(\frac{\pi}{6}\right)\left(1\right)",
    r"\sin\left(\frac{\pi}{6}\right)+\placeholder{}",
    r"\sin\left(\frac{\pi}{6}\right)\text{hello}",
])
def test_bounded_literal_rejects_malformed_or_outside_grammar(literal):
    with TestClient(app) as client:
        result = call(client, literal)
        assert result["success"] is False, result
        assert result.get("error_code") in ("PARSE_ERROR", "UNSUPPORTED_OPERATION", "DOMAIN_ERROR"), result
        assert not result.get("result_text"), result
        exact(call(client, "2+3"), sp.Integer(5))


@pytest.mark.parametrize("literal", [
    r"\tan\left(\frac{\pi}{2}\right)",
    r"\sec\left(\frac{\pi}{2}\right)",
    r"\csc\left(\frac{0\pi}{1}\right)",
    r"\cot\left(\frac{0\pi}{1}\right)",
])
def test_bounded_literal_trig_poles(literal):
    with TestClient(app) as client:
        result = call(client, literal)
        assert not result["success"], result
        assert result["error_code"] == "DOMAIN_ERROR", result
        assert not result.get("result_text"), result
        exact(call(client, "2+3"), sp.Integer(5))
