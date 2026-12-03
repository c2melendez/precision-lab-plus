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


@pytest.mark.parametrize("case_id,literal,expression,point", [
    ("CL-04", r"\lim_{x\to 0}\sin\frac{1}{x}", "sin(1/x)", "0"),
    ("CL-05", r"\lim_{x\to\infty}\sin x", "sin(x)", "oo"),
])
def test_oscillatory_limit_nonexistence(case_id, literal, expression, point):
    anchor(case_id, literal, "no existe")
    body = request("limit", {"expression": expression, "variable": "x", "point": point, "direction": "both"})
    assert body["success"] is True and body["result_text"] == "DNE", body

def test_oscillation_controls():
    import math
    for n in (10, 100, 1000):
        a, b = 2*math.pi*n+math.pi/2, 2*math.pi*n+3*math.pi/2
        assert math.sin(a) == pytest.approx(1, abs=1e-12)
        assert math.sin(b) == pytest.approx(-1, abs=1e-12)
        assert math.sin(1/(1/a)) == pytest.approx(1, abs=1e-12)
        assert math.sin(1/(1/b)) == pytest.approx(-1, abs=1e-12)
    body = request("limit", {"expression": "sin(x)/x", "variable": "x", "point": "0", "direction": "both"})
    assert body["success"] is True and body["result_text"] == "1", body

def test_cl11_open_tangent_intervals():
    import sympy as sp
    from app.services.parsing import parse_inequality_tree
    from app.services.phase2_service import compute_inequality
    anchor("CL-11", r"\tan x>1", "las asíntotas quedan excluidas")
    result = compute_inequality(parse_inequality_tree("tan(x)>1"), "x")
    expected = sp.Union(sp.Interval.open(sp.pi/4,sp.pi/2),sp.Interval.open(5*sp.pi/4,3*sp.pi/2))
    assert result.solution_set.intersect(sp.Interval.Ropen(0,2*sp.pi)) == expected, result.solution_set
    for pole in (sp.pi/2, 3*sp.pi/2):
        assert expected.contains(pole) is sp.S.false

def test_cl12_exact_cotangent_zero():
    import sympy as sp
    anchor("CL-12", r"\cot x=0", r"\frac{3\pi}{2}")
    body = request("solve", {"equation": "cot(x)=0", "variable": "x", "angle_unit": "rad"})
    assert body["success"] is True, body
    roots = [sp.sympify(item["text"]) for item in body["result_data"]]
    assert len(roots) == 2 and set(roots) == {sp.pi/2,3*sp.pi/2}, body
    assert all(sp.sin(root) != 0 and sp.cos(root) == 0 for root in roots)

def test_gr08_degree_equation():
    import sympy as sp
    anchor("GR-08", r"\sin x=\frac{1}{2}", r"150^{\circ}")
    body = request("solve", {"equation": "sin(x)=1/2", "variable": "x", "angle_unit": "deg"})
    assert body["success"] is True, body
    roots = [sp.sympify(item["text"]) for item in body["result_data"]]
    assert len(roots) == 2 and set(roots) == {sp.Integer(30),sp.Integer(150)}, body
    assert all(sp.sin(root*sp.pi/180) == sp.Rational(1,2) for root in roots)


@pytest.mark.parametrize("expression,point,direction", [
    ("sin(1/x)","0","left"), ("sin(1/x)","0","right"), ("cos(x)","-oo","both")
])
def test_oscillation_dne_does_not_claim_different_lateral_limits(expression, point, direction):
    body = request("limit", {"expression": expression, "variable": "x", "point": point, "direction": direction})
    assert body["success"] and body["result_text"] == "DNE", body
    assert "oscilación" in body["result_latex"], body
    assert "neq" not in body["result_latex"], body

def test_oscillation_damped_control():
    body = request("limit", {"expression": "sin(x)/x", "variable": "x", "point": "oo", "direction": "both"})
    assert body["success"] and body["result_text"] == "0", body

def test_cl11_cl12_reversed_relations():
    import sympy as sp
    from app.services.parsing import parse_inequality_tree
    from app.services.phase2_service import compute_inequality
    expected = sp.Union(sp.Interval.open(sp.pi/4,sp.pi/2),sp.Interval.open(5*sp.pi/4,3*sp.pi/2))
    result = compute_inequality(parse_inequality_tree("1<tan(x)"),"x")
    assert result.solution_set == expected, result
    body = request("solve", {"equation":"0=cot(x)", "variable":"x", "angle_unit":"rad"})
    assert body["success"], body
    assert {sp.sympify(item["text"]) for item in body["result_data"]} == {sp.pi/2,3*sp.pi/2}, body


def test_accumulation_overestimate_is_not_a_nonexistence_proof():
    from app.services.phase2_service import compute_limit
    # sin²(x)+cos²(x)=1; some CAS versions return overestimated [0,2].
    # This negative control forbids interpreting arbitrary bounds as DNE.
    result = compute_limit("sin(x)^2+cos(x)^2","x","oo","both")
    assert not result.dne


def test_cl10_evaluated_arcsec_derivative_real_domain():
    anchor("CL-10", r"\frac{d}{dx}\operatorname{arcsec} x", "fuera del dominio")
    import sympy as sp
    payload = {"expression": "asec(x)", "variable": "x", "order": 1}
    regular = request("derivative", {**payload, "real_point": "2"})
    assert regular["success"], regular
    assert sp.simplify(sp.sympify(regular["result_text"]) - 1/(2*sp.sqrt(3))) == 0
    for point in ("1/2", "-1/2", "0", "1", "-1"):
        outside = request("derivative", {**payload, "real_point": point})
        assert outside["success"] is False and outside["error_code"] == "DOMAIN_ERROR", outside
    symbolic = request("derivative", payload)
    assert symbolic["success"], symbolic
    # Existing unrestricted evaluation remains available for complex work.
    complex_value = request("evaluate", {"expression": symbolic["result_text"], "substitutions": {"x": "1/2"}})
    assert complex_value["success"], complex_value
    polynomial = request("derivative", {"expression": "x^2", "variable": "x", "order": 1, "real_point": "3"})
    assert polynomial["success"] and polynomial["result_text"] == "6", polynomial


@pytest.mark.parametrize("equation", ["cos(x)=2", "2=cos(x)", "2*sec(x)=1", "1=2*sec(x)"])
def test_real_range_generalization(equation):
    body=request("solve", {"equation":equation,"variable":"x","angle_unit":"rad"})
    assert body["success"] and body["result_type"]=="contradiction" and not body["result_data"], body

@pytest.mark.parametrize("expression", ["asech(1/2)", "acoth(2)"])
def test_inverse_hyperbolic_valid_domain(expression):
    body=request("evaluate", {"expression":expression,"angle_unit":"rad"})
    assert body["success"],body
