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


# Native HTTP witnesses for the four direct-degree source cases. The
# normalized request and angular-unit flag are not proof of the literal UI.
DIRECT_DEGREES = [
    ("GR-01", r"\sin\left(30^{\circ}\right)", r"\frac{1}{2}", "sin(30)", "sin(pi/6)", 0.5),
    ("GR-02", r"\cos\left(60^{\circ}\right)", r"\frac{1}{2}", "cos(60)", "cos(pi/3)", 0.5),
    ("GR-03", r"\tan\left(45^{\circ}\right)", "1", "tan(45)", "tan(pi/4)", 1),
    ("GR-04", r"\sec\left(60^{\circ}\right)", "2", "sec(60)", "sec(pi/3)", 2),
]


@pytest.mark.parametrize("row", DIRECT_DEGREES, ids=lambda row: row[0])
def test_direct_degree_native_http(row):
    case_id, literal, expected, degree_expr, radian_expr, value = row
    anchor(case_id, literal, expected)
    for expression, unit in ((degree_expr, "deg"), (radian_expr, "rad")):
        body = request("evaluate", {"expression": expression, "angle_unit": unit})
        assert body["success"] is True and body["result_type"] == "scalar", body
        assert body["result_approx"] == pytest.approx(value, abs=1e-10, rel=0), body
        assert body["result_text"], body
        # Rational exact output, independently checked without evaluating
        # arbitrary result expressions. Accept integer or rational notation.
        from fractions import Fraction
        assert Fraction(body["result_text"].strip()) == Fraction(str(value)), body
    # Same literal numeral in radian mode must not be implicitly converted.
    direct = request("evaluate", {"expression": degree_expr, "angle_unit": "rad"})
    function = {"sin": math.sin, "cos": math.cos, "tan": math.tan,
                "sec": lambda x: 1 / math.cos(x)}
    name, arg = degree_expr[:-1].split("(")
    assert direct["success"] is True, direct
    assert direct["result_approx"] == pytest.approx(function[name](float(arg)), abs=1e-10, rel=0), direct


@pytest.mark.parametrize("row", [
    ("CL-04", r"\lim_{x\to 0}\sin\frac{1}{x}", "sin(1/x)", "0"),
    ("CL-05", r"\lim_{x\to\infty}\sin x", "sin(x)", "oo"),
], ids=lambda row: row[0])
def test_oscillatory_limit_native_http(row):
    case_id, literal, expression, point = row
    anchor(case_id, literal, "no existe")
    # Independent exact phase sequences: pi/2 + 2*pi*n and 3*pi/2 + 2*pi*n
    # have sin values +1 and -1; their preimages approach the stated point.
    from app.services.phase2_service import compute_limit
    import sympy as sp
    directions = ("both", "left", "right") if point == "0" else ("both",)
    for direction in directions:
        result = compute_limit(expression, "x", point, direction)
        assert result.dne and result.oscillatory and result.value is sp.nan
        body = request("limit", {"expression": expression, "variable": "x",
                                 "point": point, "direction": direction})
        assert body["success"] is True and body["result_text"] == "DNE", body
        assert "oscilación" in body["result_latex"], body
        assert r"\neq" not in body["result_latex"], body
        assert body.get("result_approx") is None, body


@pytest.mark.parametrize("expression,point,expected", [
    ("sin(x)", "0", "0"),
    ("cos(x)", "0", "1"),
    ("x*sin(1/x)", "0", "0"),
    ("sin(x)/x", "oo", "0"),
    ("tan(x)", "pi/2", "DNE"),
])
def test_oscillatory_limit_preserves_convergence_and_poles(expression, point, expected):
    body = request("limit", {"expression": expression, "variable": "x",
                             "point": point, "direction": "both"})
    assert body["success"] is True and body["result_text"] == expected, body
    assert "oscilación" not in body["result_latex"], body

