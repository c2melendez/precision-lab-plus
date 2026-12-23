"""TR324 CL/GR native HTTP diagnostics; no full-channel acceptance."""
import gzip
import math
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from app.main import app

SOURCE = gzip.decompress((Path(__file__).resolve().parents[2] / "qa/certification/legacy_sources/ejercicios_trigonometria.md.gz").read_bytes()).decode("utf-8")
POLES = [["CL-01","\\int_{0}^{\\pi}\\sec^{2}x\\,dx","diverge","sec(x)^2","0","pi"],["CL-02","\\int_{0}^{\\pi/2}\\tan x\\,dx","diverge","tan(x)","0","pi/2"],["CL-03","\\int_{-\\pi/2}^{\\pi/2}\\tan x\\,dx","diverge","tan(x)","-pi/2","pi/2"]]
EQUATIONS = [["CL-06","\\cos x=\\frac{3}{2}","sin solución real","cos(x)=3/2"],["CL-07","\\sec x=\\frac{1}{2}","sin solución real","sec(x)=1/2"]]
DOMAINS = [["CL-08","\\operatorname{arsech}(2)","fuera del dominio real","asech(2)"],["CL-09","\\operatorname{arcoth}\\left(\\frac{1}{2}\\right)","fuera del dominio real","acoth(1/2)"]]
DEGREES = [["GR-05","\\arcsin\\left(\\frac{1}{2}\\right)","30^{\\circ}","asin(1/2)",30],["GR-06","\\arctan(1)","45^{\\circ}","atan(1)",45],["GR-07","\\operatorname{arccot}(-1)","135^{\\circ}","acot(-1)",135],["GR-09","\\sinh(1)","1.175201194","sinh(1)",1.1752011936438014]]
def anchor(case_id, literal, expected):
    line = next(s for s in SOURCE.splitlines() if s.startswith("| " + case_id + " |"))
    assert literal in line
    assert expected in line

def request(endpoint, payload):
    with TestClient(app) as client:
        response = client.post("/api/v1/" + endpoint, json=payload)
    assert response.status_code == 200, response.text
    return response.json()

@pytest.mark.parametrize("row", POLES, ids=lambda r: r[0])
def test_divergent_integral_domain_error(row):
    case_id, literal, expected, expression, lower, upper = row
    anchor(case_id, literal, expected)
    body = request("integral", {"expression": expression, "variable": "x", "lower_bound": lower, "upper_bound": upper})
    assert body["success"] is False and body["error_code"] == "DOMAIN_ERROR", body
    assert not body.get("result_text"), body

@pytest.mark.parametrize("row", EQUATIONS, ids=lambda r: r[0])
def test_no_real_solutions(row):
    case_id, literal, expected, equation = row
    anchor(case_id, literal, expected)
    body = request("solve", {"equation": equation, "variable": "x", "angle_unit": "rad"})
    assert body["success"] is True and body["result_type"] == "contradiction", body
    assert not body["result_data"], body

@pytest.mark.parametrize("row", DOMAINS, ids=lambda r: r[0])
def test_real_domain_error(row):
    case_id, literal, expected, expression = row
    anchor(case_id, literal, expected)
    body = request("evaluate", {"expression": expression, "angle_unit": "rad"})
    assert body["success"] is False and body["error_code"] == "DOMAIN_ERROR", body
    assert not body.get("result_text"), body

@pytest.mark.parametrize("row", DEGREES, ids=lambda r: r[0])
def test_degree_numeric_channel(row):
    case_id, literal, expected, expression, value = row
    anchor(case_id, literal, expected)
    body = request("evaluate", {"expression": expression, "angle_unit": "deg"})
    assert body["success"] is True, body
    # La fuente usa grados para expresar el ángulo principal, pero el canal
    # numérico público conserva las inversas en radianes (sección 3). La
    # presentación puede convertir esa forma exacta sin alterar el contrato.
    expected_numeric = value if case_id == "GR-09" else math.radians(value)
    assert body["result_approx"] == pytest.approx(expected_numeric, abs=1e-9, rel=0), body
    if case_id != "GR-09":
        assert math.degrees(body["result_approx"]) == pytest.approx(value, abs=1e-8, rel=0), body
    if case_id != "GR-09":
        rad = request("evaluate", {"expression": expression, "angle_unit": "rad"})
        assert rad["success"] is True and rad["result_approx"] == pytest.approx(expected_numeric, abs=1e-9, rel=0), rad
    if case_id == "GR-09":
        rad = request("evaluate", {"expression": expression, "angle_unit": "rad"})
        assert rad["success"] is True
        assert rad["result_approx"] == pytest.approx(value, abs=1e-9, rel=0)

@pytest.mark.parametrize("lower,upper", [("pi/2","0"),("pi/3","2*pi/3"),("0","pi/2")])
def test_tangent_pole_controls(lower, upper):
    body = request("integral", {"expression":"tan(x)", "variable":"x", "lower_bound":lower, "upper_bound":upper})
    assert body["success"] is False and body["error_code"] == "DOMAIN_ERROR", body

def test_tangent_regular_interval_control():
    import math
    import sympy as sp
    body = request("integral", {"expression":"tan(x)", "variable":"x", "lower_bound":"0", "upper_bound":"pi/4"})
    assert body["success"] is True, body
    assert float(sp.N(sp.sympify(body["result_text"], locals={"ln":sp.log}))) == pytest.approx(math.log(2)/2, abs=1e-10)


@pytest.mark.parametrize("equation", ["cos(x)=2", "2=cos(x)", "2*sec(x)=1", "1=2*sec(x)"])
def test_real_range_generalization(equation):
    body=request("solve", {"equation":equation,"variable":"x","angle_unit":"rad"})
    assert body["success"] and body["result_type"]=="contradiction" and not body["result_data"], body

@pytest.mark.parametrize("expression", ["asech(1/2)", "acoth(2)"])
def test_inverse_hyperbolic_valid_domain(expression):
    body=request("evaluate", {"expression":expression,"angle_unit":"rad"})
    assert body["success"],body


# Frozen source rows CL-04/05: distinguish nonexistence from scalar or
# accumulation-interval output, including the direction actually requested.
@pytest.mark.parametrize("row", [
    ("CL-04", r"\lim_{x\to 0}\sin\frac{1}{x}", "sin(1/x)", "0"),
    ("CL-05", r"\lim_{x\to\infty}\sin x", "sin(x)", "oo"),
], ids=lambda row: row[0])
def test_oscillatory_limit_dne(row):
    case_id, literal, expression, point = row
    anchor(case_id, literal, "no existe")
    for direction in (("both", "left", "right") if point == "0" else ("both",)):
        body = request("limit", {"expression": expression, "variable": "x",
                                "point": point, "direction": direction})
        assert body["success"] is True and body["result_text"] == "DNE", body
        assert body["error_code"] is None and body["result_approx"] is None, body
        assert "oscilación" in body["result_latex"] and r"\neq" not in body["result_latex"], body
    # Independent analytic witness: phases pi/2+2pi*n and 3pi/2+2pi*n
    # tend to infinity and their reciprocals tend to zero.
    for n in (10, 100, 1000):
        a, b = math.pi / 2 + 2 * math.pi * n, 3 * math.pi / 2 + 2 * math.pi * n
        if point == "0":
            assert math.sin(1 / (1 / a)) == pytest.approx(1, abs=1e-10)
            assert math.sin(1 / (1 / b)) == pytest.approx(-1, abs=1e-10)
        else:
            assert math.sin(a) == pytest.approx(1, abs=1e-10)
            assert math.sin(b) == pytest.approx(-1, abs=1e-10)


@pytest.mark.parametrize("expression,point,expected", [
    ("sin(x)/x", "0", "1"),
    ("cos(x)", "0", "1"),
    ("x*sin(1/x)", "0", "0"),
    ("1/x", "oo", "0"),
])
def test_nonoscillatory_limit_control(expression, point, expected):
    body = request("limit", {"expression": expression, "variable": "x",
                            "point": point, "direction": "both"})
    assert body["success"] and body["result_text"] == expected, body


def test_oscillation_generalization_and_distinct_lateral_contract():
    body = request("limit", {"expression": "cos(2*x+1)", "variable": "x",
                            "point": "-oo", "direction": "both"})
    assert body["success"] and body["result_text"] == "DNE", body
    assert "oscilación" in body["result_latex"], body
    body = request("limit", {"expression": "abs(x)/x", "variable": "x",
                            "point": "0", "direction": "both"})
    assert body["success"] and body["result_text"] == "DNE", body
    assert "izquierdo" in body["result_latex"] and "derecho" in body["result_latex"], body


@pytest.mark.parametrize("row", [
    ("GR-01", r"\sin\left(30^{\circ}\right)", r"\frac{1}{2}", "sin(30)", "1/2"),
    ("GR-02", r"\cos\left(60^{\circ}\right)", r"\frac{1}{2}", "cos(60)", "1/2"),
    ("GR-03", r"\tan\left(45^{\circ}\right)", "1", "tan(45)", "1"),
    ("GR-04", r"\sec\left(60^{\circ}\right)", "2", "sec(60)", "2"),
], ids=lambda row: row[0])
def test_direct_degree_exact(row):
    import sympy as sp
    case_id, literal, source_expected, expression, exact = row
    anchor(case_id, literal, source_expected)
    body = request("evaluate", {"expression": expression, "angle_unit": "deg"})
    assert body["success"] and body["result_text"] is not None, body
    expected = sp.Rational(exact)
    assert sp.simplify(sp.sympify(body["result_text"]) - expected) == 0, body
    assert body["result_approx"] == pytest.approx(float(expected), abs=1e-12, rel=0), body
    rad = request("evaluate", {"expression": expression, "angle_unit": "rad"})
    assert rad["success"] and rad["result_approx"] != pytest.approx(float(expected), abs=1e-6, rel=0), rad


# Remaining frozen source witnesses. No claim of literal-LaTeX or UI coverage.
def test_CL_10_capability_unsupported_real_derivative_at_point():
    import sympy as sp
    anchor("CL-10", r"\frac{d}{dx}\operatorname{arcsec} x", "fuera del dominio")
    # The source requires an evaluated real derivative, whereas /derivative
    # has no point parameter and /evaluate supports complex values. This
    # capability-negative witness must not be mapped as a positive result.
    from app.schemas.requests import DerivativeRequest
    assert "point" not in DerivativeRequest.model_fields
    body = request("derivative", {"expression": "asec(x)", "variable": "x", "order": 1})
    assert body["success"] and body["result_text"], body
    x = sp.Symbol("x")
    derivative = sp.sympify(body["result_text"].replace("^", "**"))
    for value in (-2, 2, 3):
        actual = float(derivative.subs(x, value).evalf())
        assert actual == pytest.approx(1 / (abs(value)*math.sqrt(value*value-1)), abs=1e-10)
    # Independent real-domain oracle: arcsec requires |x|>=1 and its
    # derivative |x|>1. A complex continuation is not the requested result.
    assert derivative.subs(x, sp.Rational(1, 2)).is_real is False
    # Existing generic evaluation is intentionally complex-capable. Do not
    # change it to enforce a real-only evaluated derivative contract.
    bad = request("evaluate", {"expression": "asec(x)", "substitutions": {"x": "1/2"}})
    assert bad["success"] and bad["result_text"], bad
    assert sp.sympify(bad["result_text"].replace("^", "**")).is_real is False, bad
    # Record the gap explicitly: no native real evaluated-derivative endpoint.
    print("CL-10 capability unsupported: symbolic derivative only; complex evaluation is not real-domain rejection")


@pytest.mark.parametrize("inequality", ["tan(x)>1", "1<tan(x)"])
def test_CL_11_strict_period_and_poles(inequality):
    import sympy as sp
    anchor("CL-11", r"\tan x>1", r"\frac{5\pi}{4}")
    body = request("inequality", {"inequality": inequality, "variable": "x"})
    assert body["success"] and body["result_text"], body
    result = sp.sympify(body["result_text"])
    expected = sp.Union(sp.Interval.open(sp.pi/4, sp.pi/2),
                        sp.Interval.open(5*sp.pi/4, 3*sp.pi/2))
    assert result == expected, body
    for value in (sp.pi/4, sp.pi/2, 5*sp.pi/4, 3*sp.pi/2, 0, 2*sp.pi):
        assert result.contains(value) is sp.S.false
    for value in (sp.pi/3, 4*sp.pi/3):
        assert result.contains(value) is sp.S.true
        assert math.tan(float(value)) > 1


@pytest.mark.parametrize("row", [
    ("CL-12", r"\cot x=0", r"\frac{3\pi}{2}", "cot(x)=0", "rad"),
    ("GR-08", r"\sin x=\frac{1}{2}", r"150^{\circ}", "sin(x)=1/2", "deg"),
], ids=lambda row: row[0])
def test_remaining_exact_roots(row):
    import sympy as sp
    case_id, literal, expected_source, equation, mode = row
    anchor(case_id, literal, expected_source)
    for form in (equation, "=".join(reversed(equation.split("=")))):
        body = request("solve", {"equation": form, "variable": "x", "angle_unit": mode})
        assert body["success"] and body["result_type"] == "equation_solutions", body
        values = [sp.sympify(v["text"]) for v in body["result_data"]]
        expected = {sp.pi/2, 3*sp.pi/2} if mode == "rad" else {sp.Integer(30), sp.Integer(150)}
        assert len(values) == 2 and set(values) == expected, body
        assert all(not v["is_complex"] for v in body["result_data"])
        for value in values:
            if mode == "rad":
                assert 0 <= value <= 2*sp.pi
                assert abs(math.sin(float(value))) > 0.99
                assert math.cos(float(value)) == pytest.approx(0, abs=1e-12)
            else:
                assert 0 <= value < 360
                assert math.sin(math.radians(float(value))) == pytest.approx(0.5, abs=1e-12)


def test_literal_http_diagnostic_not_acceptance():
    # Preserve the existing strict xfail. Record what the literal channel
    # actually does, and verify the supported ASCII control independently.
    import sympy as sp
    literal = r"\sin\left(\frac{\pi}{6}\right)"
    anchor("EV-D-01", literal, r"\frac{1}{2}")
    body = request("evaluate", {"expression": literal, "angle_unit": "rad"})
    print("EV-D-01 literal diagnostic:", {k: body.get(k) for k in
          ("success", "error_code", "error_message", "result_text")})
    if body["success"]:
        assert sp.simplify(sp.sympify(body["result_text"]) - sp.Rational(1,2)) == 0
    else:
        assert body["error_code"] in ("PARSE_ERROR", "UNSUPPORTED_OPERATION"), body
        assert not body.get("result_text"), body
    ascii_body = request("evaluate", {"expression": "sin(pi/6)", "angle_unit": "rad"})
    assert ascii_body["success"] and sp.sympify(ascii_body["result_text"]) == sp.Rational(1,2)


def test_period_scope_controls_do_not_change_previous_contracts():
    import sympy as sp
    body = request("inequality", {"inequality": "tan(x)<1", "variable": "x"})
    assert body["success"] and sp.sympify(body["result_text"]) == sp.Interval.open(-sp.pi/2, sp.pi/4), body
    body = request("solve", {"equation": "cot(x)=1", "variable": "x", "angle_unit": "rad"})
    assert body["success"] and {sp.sympify(v["text"]) for v in body["result_data"]} == {sp.pi/4, 5*sp.pi/4}, body
