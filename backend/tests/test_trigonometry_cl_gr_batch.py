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


# These witnesses intentionally use the native normalized channel. The
# existing public requests do not express an arbitrary domain interval
# or a derivative evaluation point; no literal-channel acceptance follows.
def test_cl_11_bounded_tangent_inequality():
    import sympy as sp
    from app.services import parsing, phase2_service
    anchor("CL-11", r"\tan x>1", r"\frac{5\pi}{4}")
    expected = sp.Union(sp.Interval.open(sp.pi/4, sp.pi/2),
                        sp.Interval.open(5*sp.pi/4, 3*sp.pi/2))
    for expression in ("tan(x)>1", "1<tan(x)"):
        result = phase2_service.compute_inequality(parsing.parse_inequality_tree(expression), "x")
        assert result.solution_set == expected
        for point in (sp.pi/4, sp.pi/2, 5*sp.pi/4, 3*sp.pi/2, 0, 2*sp.pi):
            assert result.solution_set.contains(point) == sp.false
        for point in (sp.pi/3, 4*sp.pi/3):
            assert result.solution_set.contains(point) == sp.true
        body = request("inequality", {"inequality": expression, "variable": "x"})
        assert body["success"] and body["result_text"] == str(expected), body
        assert any("período" in warning and "2*pi" in warning for warning in body["warnings"]), body


@pytest.mark.parametrize("row", [
    ("CL-12", r"\cot x=0", r"\frac{3\pi}{2}", "cot(x)=0", "rad", {"pi/2", "3*pi/2"}),
    ("GR-08", r"\sin x=\frac{1}{2}", r"150^{\circ}", "sin(x)=1/2", "deg", {"30", "150"}),
], ids=lambda row: row[0])
def test_cl_gr_normalized_equation_period_diagnostic(row):
    case_id, literal, expected, equation, unit, roots = row
    anchor(case_id, literal, expected)
    body = request("solve", {"equation": equation, "variable": "x", "angle_unit": unit})
    assert body["success"] and body["result_type"] == "equation_solutions", body
    assert all(not root["is_complex"] for root in body["result_data"]), body
    actual = [root["text"] for root in body["result_data"]]
    assert len(actual) == len(roots) and set(actual) == roots, body


def test_cl_10_real_domain_derivative_composition_diagnostic():
    anchor("CL-10", r"\frac{d}{dx}\operatorname{arcsec} x", "fuera del dominio")
    derivative = request("derivative", {"expression": "asec(x)", "variable": "x", "order": 1})
    assert derivative["success"] and derivative["result_text"], derivative
    body = request("evaluate", {"expression": derivative["result_text"],
                               "substitutions": {"x": "1/2"}, "angle_unit": "rad"})
    # The frozen exercise requires a real-domain error. A complex result,
    # parse error, or successful nonnumeric response cannot satisfy it.
    assert body["success"] is False and body["error_code"] == "DOMAIN_ERROR", body


def test_cotangent_zero_reversed_and_period_scope():
    body = request("solve", {"equation": "0=cot(x)", "variable": "x", "angle_unit": "rad"})
    assert body["success"] and body["result_type"] == "equation_solutions", body
    assert {r["text"] for r in body["result_data"]} == {"pi/2", "3*pi/2"}
    assert len(body["result_data"]) == 2
    assert any("[0, 2*pi]" in warning for warning in body["warnings"]), body


def test_real_derivative_internal_arcsec_domain_controls():
    # Internal capability only, not a CL-10 HTTP witness.
    import sympy as sp
    from app.services.derivative_service import compute_real_derivative_at, RealDerivativeDomainError
    for point in ("1/2", "-1/2", "0", "1", "-1", "oo", "x"):
        with pytest.raises(RealDerivativeDomainError):
            compute_real_derivative_at("asec(x)", "x", 1, point)
    for point in ("2", "-2"):
        actual = compute_real_derivative_at("asec(x)", "x", 1, point)
        assert sp.simplify(actual - 1/(2*sp.sqrt(3))) == 0
    assert compute_real_derivative_at("x^2", "x", 1, "3") == 6

