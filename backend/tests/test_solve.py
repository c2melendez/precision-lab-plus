"""
Tests reales del Módulo 6 para `POST /api/v1/solve` (spec, secciones 8.5 y
15): variable ambigua, inferida, identity/contradiction, solución compleja,
angle_unit con/sin trig directa, y confirmación de que el servicio usa
`verify_equation_step_equivalence` (no la escalar) para los pasos.
"""

import os

os.environ.setdefault("CORS_ORIGINS", "http://localhost:5173")

import pytest
import sympy
from fastapi.testclient import TestClient

from app.main import app
from app.services import solve_service

client = TestClient(app)


def _solve(equation, variable=None, angle_unit="rad"):
    payload = {"equation": equation, "angle_unit": angle_unit}
    if variable is not None:
        payload["variable"] = variable
    return client.post("/api/v1/solve", json=payload)


def test_ambiguous_variable_without_hint():
    response = _solve("x+y=0")
    body = response.json()
    assert body["success"] is False
    assert body["error_code"] == "AMBIGUOUS_VARIABLE"


def test_variable_inferred_with_warning():
    response = _solve("2*x+4=0")
    body = response.json()
    assert body["success"] is True
    assert body["has_detailed_steps"] is True
    assert any("inferida" in w for w in body["warnings"])
    assert body["result_data"][0]["text"] == "-2"


def test_identity_2_equals_2():
    response = _solve("2=2")
    body = response.json()
    assert body["success"] is True
    assert body["result_type"] == "identity"
    assert body["has_detailed_steps"] is False


def test_contradiction_2_equals_3():
    response = _solve("2=3")
    body = response.json()
    assert body["success"] is True
    assert body["result_type"] == "contradiction"
    assert body["has_detailed_steps"] is False


def test_complex_solution():
    # x**2 + 1 = 0 -> x = i, -i (discriminante negativo)
    response = _solve("x**2+1=0", variable="x")
    body = response.json()
    assert body["success"] is True
    assert body["has_detailed_steps"] is True
    assert len(body["result_data"]) == 2
    assert all(sol["is_complex"] for sol in body["result_data"])


def test_angle_unit_with_direct_trig():
    # sin(x) = 1/2, angle_unit=deg -> se espera una solución de 30 grados
    response = _solve("sin(x)-1/2=0", variable="x", angle_unit="deg")
    body = response.json()
    assert body["success"] is True
    solutions_text = [sol["text"] for sol in body["result_data"]]
    assert any("30" in text for text in solutions_text)


def test_angle_unit_without_direct_trig_not_converted():
    # 2*x-6=0, angle_unit=deg no debería afectar (no hay trig directa de x)
    response_rad = _solve("2*x-6=0", variable="x", angle_unit="rad")
    response_deg = _solve("2*x-6=0", variable="x", angle_unit="deg")
    assert response_rad.json()["result_data"] == response_deg.json()["result_data"]


def test_solve_uses_equation_verification_not_scalar(monkeypatch):
    calls = []

    original = solve_service.verify_equation_step_equivalence

    def _spy(*args, **kwargs):
        calls.append(args)
        return original(*args, **kwargs)

    monkeypatch.setattr(solve_service, "verify_equation_step_equivalence", _spy)

    result = solve_service.solve_equation("2*x+4=0", "x")

    assert result.has_detailed_steps is True
    assert len(calls) >= 1
    # Cada llamada capturada debe ser con objetos sympy.Eq (ecuaciones), no
    # con la diferencia escalar de dos expresiones.
    for call_args in calls:
        eq_before, eq_after = call_args[0], call_args[1]
        assert isinstance(eq_before, sympy.Eq)
        assert isinstance(eq_after, sympy.Eq)


def test_solve_parse_error_propagates():
    response = _solve("eval(1)=0")
    body = response.json()
    assert body["success"] is False
    assert body["error_code"] == "PARSE_ERROR"
    assert body["operation"] == "solve"

# S19 targeted coverage r292
def test_absolute_value_steps_returns_both_real_branches():
    x = sympy.Symbol("x")
    equation = sympy.Eq(sympy.Abs(x - 1), sympy.Integer(2), evaluate=False)
    result = solve_service._absolute_value_steps(equation, x)
    assert result is not None
    steps, solutions = result
    assert set(solutions) == {sympy.Integer(-1), sympy.Integer(3)}
    assert steps[0].rule == "AbsoluteValueDomain"


def test_absolute_value_equidistance_returns_midpoint_for_distinct_centers():
    x = sympy.Symbol("x")
    equation = sympy.Eq(sympy.Abs(x - 1), sympy.Abs(x - 5), evaluate=False)
    result = solve_service._absolute_value_equidistance_steps(equation, x)
    assert result is not None
    steps, solutions = result
    assert solutions == [sympy.Integer(3)]
    assert steps[0].rule == "AbsoluteValueEquidistance"


def test_absolute_value_case_solver_keeps_only_roots_in_their_regions():
    x = sympy.Symbol("x")
    equation = sympy.Eq(
        sympy.Abs(x) + sympy.Abs(x - 2), sympy.Integer(5), evaluate=False
    )
    result = solve_service._absolute_value_cases_result(equation, x, [])
    assert result is not None
    assert result.result_type == solve_service.ResultType.EQUATION_SOLUTIONS
    assert {sympy.sympify(solution.text) for solution in result.solutions} == {
        sympy.Rational(-3, 2), sympy.Rational(7, 2)
    }
    assert "pertenece al tramo" in result.steps[0].description


def test_absolute_value_case_solver_reports_empty_real_solution_set():
    x = sympy.Symbol("x")
    equation = sympy.Eq(
        sympy.Abs(x) + sympy.Abs(x - 2), sympy.Integer(1), evaluate=False
    )
    result = solve_service._absolute_value_cases_result(equation, x, [])
    assert result is not None
    assert result.result_type == solve_service.ResultType.CONTRADICTION
    assert result.solutions == []


def test_real_radical_value_preserves_odd_real_roots_and_rejects_even_negative():
    assert solve_service._real_radical_value(sympy.Integer(-8), 3) == sympy.Integer(-2)
    assert solve_service._real_radical_value(sympy.Integer(-4), 2) is None


def test_radical_case_solver_rejects_candidate_that_fails_original_equation():
    x = sympy.Symbol("x")
    equation = solve_service.parsing.parse_expression_tree(
        "sqrt(x)=x-2", allow_equation=True
    )
    result = solve_service._radical_cases_result(equation, x, [])
    assert result is not None
    assert {sympy.sympify(solution.text) for solution in result.solutions} == {
        sympy.Integer(4)
    }
    assert any("se descarta" in step.description for step in result.steps)


def test_rational_domain_identity_preserves_original_denominator_exclusion():
    x = sympy.Symbol("x")
    equation = solve_service.parsing.parse_expression_tree("x/x=1", allow_equation=True)
    result = solve_service._rational_domain_result(equation, x, [sympy.Integer(0)], [])
    assert result is not None
    assert result.result_type == solve_service.ResultType.IDENTITY
    assert result.steps[0].rule == "DomainRestriction"
    assert "x≠0" in result.steps[0].description


def test_rational_domain_solver_discards_root_excluded_by_original_denominator():
    x = sympy.Symbol("x")
    equation = solve_service.parsing.parse_expression_tree(
        "((x-1)**2)/(x-1)=0", allow_equation=True
    )
    result = solve_service._rational_domain_result(equation, x, [sympy.Integer(1)], [])
    assert result is not None
    assert result.result_type == solve_service.ResultType.CONTRADICTION
    assert result.solutions == []
    assert "no pertenece al dominio" in result.steps[0].description


# S19 targeted coverage r298 - scaled breakpoints, region text and step contracts
def test_absolute_value_case_solver_handles_non_unit_slope_breakpoint():
    x = sympy.Symbol("x")
    equation = solve_service.parsing.parse_expression_tree(
        "abs(2*x-4)=2", allow_equation=True
    )
    result = solve_service._absolute_value_cases_result(equation, x, [])
    assert result is not None
    assert result.result_type == solve_service.ResultType.EQUATION_SOLUTIONS
    assert {sympy.sympify(solution.text) for solution in result.solutions} == {
        sympy.Integer(1),
        sympy.Integer(3),
    }


def test_absolute_value_case_solver_names_each_region_in_steps():
    x = sympy.Symbol("x")
    equation = sympy.Eq(sympy.Abs(x - 1), sympy.Integer(2), evaluate=False)
    result = solve_service._absolute_value_cases_result(equation, x, [])
    assert result is not None
    description = result.steps[0].description
    assert "x < 1" in description
    assert "x \u2265 1" in description


def test_absolute_value_steps_zero_radius_returns_the_center_once():
    x = sympy.Symbol("x")
    equation = sympy.Eq(sympy.Abs(x - 1), sympy.Integer(0), evaluate=False)
    result = solve_service._absolute_value_steps(equation, x)
    assert result is not None
    steps, solutions = result
    assert solutions == [sympy.Integer(1)]
    assert len(steps) == 1
    assert steps[0].index == 0
    assert steps[0].title == "Dominio del valor absoluto"


def test_absolute_value_steps_negative_radius_reports_empty_domain_step():
    x = sympy.Symbol("x")
    equation = sympy.Eq(sympy.Abs(x - 1), sympy.Integer(-2), evaluate=False)
    result = solve_service._absolute_value_steps(equation, x)
    assert result is not None
    steps, solutions = result
    assert solutions == []
    step = steps[0]
    assert step.index == 0
    assert step.title == "Dominio del valor absoluto"
    assert step.description == (
        "El valor absoluto siempre es no negativo; como b < 0, "
        "no existe solución real."
    )
    assert step.latex_after == r"\varnothing"


def test_absolute_value_steps_rejects_radius_that_contains_the_variable():
    x = sympy.Symbol("x")
    equation = sympy.Eq(sympy.Abs(x), x, evaluate=False)
    assert solve_service._absolute_value_steps(equation, x) is None


def test_absolute_value_equidistance_rejects_one_sided_absolute_value():
    x = sympy.Symbol("x")
    equation = sympy.Eq(x, sympy.Abs(x - 1), evaluate=False)
    assert solve_service._absolute_value_equidistance_steps(equation, x) is None


def test_absolute_value_equidistance_rejects_constant_right_argument():
    x = sympy.Symbol("x")
    equation = sympy.Eq(sympy.Abs(x), sympy.Abs(3), evaluate=False)
    assert solve_service._absolute_value_equidistance_steps(equation, x) is None


def test_absolute_value_equidistance_reports_identity_when_centers_match():
    x = sympy.Symbol("x")
    equation = sympy.Eq(sympy.Abs(1 - x), sympy.Abs(x - 1), evaluate=False)
    result = solve_service._absolute_value_equidistance_steps(equation, x)
    assert result is not None
    steps, solutions = result
    assert solutions == [sympy.Integer(1)]
    assert steps[0].description == (
        "Como a = b, ambos valores absolutos son idénticos; "
        "toda x real es solución."
    )


def test_radical_case_solver_accepts_a_fourth_root_candidate():
    x = sympy.Symbol("x")
    equation = sympy.Eq(x ** sympy.Rational(1, 4), sympy.Integer(2), evaluate=False)
    result = solve_service._radical_cases_result(equation, x, [])
    assert result is not None
    assert result.result_type == solve_service.ResultType.EQUATION_SOLUTIONS
    assert {sympy.sympify(solution.text) for solution in result.solutions} == {
        sympy.Integer(16)
    }


def test_radical_case_solver_rejects_non_unit_numerator_exponent():
    x = sympy.Symbol("x")
    equation = sympy.Eq(x ** sympy.Rational(3, 2), sympy.Integer(8), evaluate=False)
    assert solve_service._radical_cases_result(equation, x, []) is None


def test_domain_step_keeps_index_title_and_every_exclusion():
    x = sympy.Symbol("x")
    equation = solve_service.parsing.parse_expression_tree(
        "1/x+1/(x-1)=0", allow_equation=True
    )
    step = solve_service._domain_step(
        equation, x, [sympy.Integer(0), sympy.Integer(1)], "descripción de prueba"
    )
    assert step.index == 0
    assert step.title == "Dominio de la ecuación"
    assert step.description == (
        "Restricción de dominio original: x\u22600, x\u22601. descripción de prueba"
    )
    assert step.latex_before == sympy.latex(equation)
    assert step.latex_after == r"x \neq 0, x \neq 1"


def test_rational_domain_identity_preserves_equation_and_step_contract():
    x = sympy.Symbol("x")
    equation = solve_service.parsing.parse_expression_tree("x/x=1", allow_equation=True)
    result = solve_service._rational_domain_result(equation, x, [sympy.Integer(0)], [])
    assert result is not None
    assert result.result_type == solve_service.ResultType.IDENTITY
    assert result.input_eq == equation
    assert result.variable == x
    assert result.solutions == []
    assert result.has_detailed_steps is True
    assert result.warnings == []
    assert result.steps[0].description.startswith(
        "Restricción de dominio original: x\u22600. "
        "La ecuación se cumple para toda x del dominio"
    )


def test_rational_domain_contradiction_reports_constant_numerator():
    x = sympy.Symbol("x")
    equation = solve_service.parsing.parse_expression_tree("1/x=0", allow_equation=True)
    result = solve_service._rational_domain_result(equation, x, [sympy.Integer(0)], [])
    assert result is not None
    assert result.result_type == solve_service.ResultType.CONTRADICTION
    assert result.input_eq == equation
    assert result.variable == x
    assert result.solutions == []
    assert result.has_detailed_steps is True
    assert result.warnings == []
    assert "constante no nula 1" in result.steps[0].description


def test_rational_domain_keeps_valid_root_when_numerator_has_variable():
    x = sympy.Symbol("x")
    equation = solve_service.parsing.parse_expression_tree(
        "((x-1)**2*(x-2))/(x-1)=0", allow_equation=True
    )
    result = solve_service._rational_domain_result(equation, x, [sympy.Integer(1)], [])
    assert result is not None
    assert result.result_type == solve_service.ResultType.EQUATION_SOLUTIONS
    assert [solution.text for solution in result.solutions] == ["2"]


# S19 targeted coverage r299 - remaining branches of the certified real-domain helpers
def test_absolute_value_steps_symbolic_radius_reports_conditional_branches():
    x = sympy.Symbol("x")
    b = sympy.Symbol("b")
    equation = sympy.Eq(sympy.Abs(x - 1), b, evaluate=False)
    steps, solutions = solve_service._absolute_value_steps(equation, x)
    assert solutions == [b + 1, 1 - b]
    assert steps[0].description == (
        "Para |x-a| = b: si b < 0 no hay solución; si b = 0, x = a; "
        "si b > 0, x = a ± b. Las dos expresiones son condicionales a b > 0."
    )


def test_absolute_value_steps_accepts_absolute_value_on_the_right():
    x = sympy.Symbol("x")
    equation = sympy.Eq(3, sympy.Abs(x - 1), evaluate=False)
    steps, solutions = solve_service._absolute_value_steps(equation, x)
    assert set(solutions) == {sympy.Integer(-2), sympy.Integer(4)}
    assert steps[0].description == (
        "Si b > 0, las dos ramas x = a + b y x = a - b dan las dos raíces reales."
    )


def test_absolute_value_steps_rejects_non_unit_slope():
    x = sympy.Symbol("x")
    equation = sympy.Eq(sympy.Abs(2 * x - 1), 3, evaluate=False)
    assert solve_service._absolute_value_steps(equation, x) is None


def test_absolute_value_steps_rejects_argument_without_variable():
    x = sympy.Symbol("x")
    equation = sympy.Eq(sympy.Abs(x - x + 3), 3, evaluate=False)
    assert solve_service._absolute_value_steps(equation, x) is None


def test_absolute_value_steps_negative_radius_preserves_step_contract():
    x = sympy.Symbol("x")
    equation = sympy.Eq(sympy.Abs(x - 1), -2, evaluate=False)
    steps, solutions = solve_service._absolute_value_steps(equation, x)
    assert solutions == []
    assert steps[0].rule == "AbsoluteValueDomain"
    assert steps[0].latex_before == sympy.latex(equation)


def test_absolute_value_equidistance_reports_distinct_centers_description():
    x = sympy.Symbol("x")
    equation = sympy.Eq(sympy.Abs(x - 1), sympy.Abs(x - 5), evaluate=False)
    steps, solutions = solve_service._absolute_value_equidistance_steps(equation, x)
    assert solutions == [sympy.Integer(3)]
    assert steps[0].description == (
        "Como a ≠ b, la única solución real es el punto medio x = (a+b)/2."
    )
    assert steps[0].latex_after == sympy.latex(sympy.Eq(x, sympy.Integer(3)))


def test_absolute_value_equidistance_reports_symbolic_conditional_description():
    x = sympy.Symbol("x")
    a = sympy.Symbol("a")
    b = sympy.Symbol("b")
    equation = sympy.Eq(sympy.Abs(x - a), sympy.Abs(x - b), evaluate=False)
    steps, solutions = solve_service._absolute_value_equidistance_steps(equation, x)
    assert solutions == [(a + b) / 2]
    assert steps[0].description == (
        "Si a ≠ b, la única solución real es x = (a+b)/2; "
        "si a = b, toda x real es solución. La raíz mostrada es condicional a a ≠ b."
    )


def test_absolute_value_equidistance_supports_negative_unit_slope():
    x = sympy.Symbol("x")
    equation = sympy.Eq(sympy.Abs(1 - x), sympy.Abs(x - 3), evaluate=False)
    steps, solutions = solve_service._absolute_value_equidistance_steps(equation, x)
    assert solutions == [sympy.Integer(2)]
    assert steps[0].title == "Equidistancia en la recta real"


def test_absolute_value_equidistance_rejects_non_unit_slopes():
    x = sympy.Symbol("x")
    equation = sympy.Eq(sympy.Abs(2 * x), sympy.Abs(x - 1), evaluate=False)
    assert solve_service._absolute_value_equidistance_steps(equation, x) is None


def test_absolute_value_equidistance_rejects_non_linear_argument():
    x = sympy.Symbol("x")
    equation = sympy.Eq(sympy.Abs(x ** 2), sympy.Abs(x - 1), evaluate=False)
    assert solve_service._absolute_value_equidistance_steps(equation, x) is None


def test_absolute_value_case_solver_assigns_roots_across_three_breakpoints():
    x = sympy.Symbol("x")
    equation = sympy.Eq(
        sympy.Abs(x) + sympy.Abs(x - 2) + sympy.Abs(x - 4), 6, evaluate=False
    )
    result = solve_service._absolute_value_cases_result(equation, x, [])
    assert result is not None
    assert result.result_type == solve_service.ResultType.EQUATION_SOLUTIONS
    assert [solution.text for solution in result.solutions] == ["0", "4"]
    description = result.steps[0].description
    assert "En 0 ≤ x < 2: x = 0, pertenece al tramo y se acepta." in description
    assert "En 2 ≤ x < 4: x = 4 no pertenece al tramo" in description
    assert "En x ≥ 4: x = 4, pertenece al tramo y se acepta." in description
    assert result.steps[0].title == "Análisis por casos del valor absoluto"
    assert result.steps[0].rule == "AbsoluteValueCases"
    assert result.has_detailed_steps is True


def test_absolute_value_case_solver_contradiction_preserves_step_contract():
    x = sympy.Symbol("x")
    equation = sympy.Eq(
        sympy.Abs(x) + sympy.Abs(x - 2), 1, evaluate=False
    )
    result = solve_service._absolute_value_cases_result(equation, x, [])
    assert result is not None
    assert result.steps[0].latex_after == r"\varnothing"
    assert result.steps[0].rule == "AbsoluteValueCases"
    assert "se descarta (raíz extraña)" in result.steps[0].description
    assert result.has_detailed_steps is True
    assert result.warnings == []


def test_absolute_value_case_solver_rejects_constant_absolute_node():
    x = sympy.Symbol("x")
    equation = sympy.Eq(
        sympy.Abs(x) + sympy.Abs(sympy.Integer(2), evaluate=False), 3, evaluate=False
    )
    assert solve_service._absolute_value_cases_result(equation, x, []) is None


def test_absolute_value_case_solver_rejects_non_polynomial_argument():
    x = sympy.Symbol("x")
    equation = sympy.Eq(
        sympy.Abs(x) + sympy.Abs(1 / x, evaluate=False), 2, evaluate=False
    )
    assert solve_service._absolute_value_cases_result(equation, x, []) is None


def test_absolute_value_case_solver_rejects_missing_or_foreign_symbols():
    x = sympy.Symbol("x")
    y = sympy.Symbol("y")
    assert solve_service._absolute_value_cases_result(
        sympy.Eq(x, 1, evaluate=False), x, []
    ) is None
    assert solve_service._absolute_value_cases_result(
        sympy.Eq(sympy.Abs(x) + y, 1, evaluate=False), x, []
    ) is None


def test_radical_case_solver_reports_no_real_candidates():
    x = sympy.Symbol("x")
    equation = sympy.Eq(sympy.sqrt(x ** 2 + 1), 0, evaluate=False)
    result = solve_service._radical_cases_result(equation, x, [])
    assert result is not None
    assert result.result_type == solve_service.ResultType.EQUATION_SOLUTIONS
    assert result.solutions == []
    assert result.steps[0].latex_after == r"\varnothing"
    assert result.steps[0].description == (
        "Al eliminar los radicales no aparece ningún candidato real."
    )


def test_radical_case_solver_rejects_abs_piecewise_and_foreign_symbols():
    x = sympy.Symbol("x")
    y = sympy.Symbol("y")
    assert solve_service._radical_cases_result(
        sympy.Eq(sympy.Abs(x), sympy.sqrt(x), evaluate=False), x, []
    ) is None
    assert solve_service._radical_cases_result(
        sympy.Eq(sympy.sqrt(x) + y, 1, evaluate=False), x, []
    ) is None


def test_radical_case_solver_rejects_non_polynomial_radicand():
    x = sympy.Symbol("x")
    equation = sympy.Eq(sympy.sqrt(1 / x), 2, evaluate=False)
    assert solve_service._radical_cases_result(equation, x, []) is None


def test_radical_case_solver_rejects_more_than_three_radicals():
    x = sympy.Symbol("x")
    equation = sympy.Eq(
        sympy.sqrt(x)
        + sympy.sqrt(x - 1)
        + sympy.sqrt(x - 2)
        + sympy.sqrt(x - 3),
        1,
        evaluate=False,
    )
    assert solve_service._radical_cases_result(equation, x, []) is None


def test_radical_case_solver_rejects_index_above_four():
    x = sympy.Symbol("x")
    equation = sympy.Eq(x ** sympy.Rational(1, 5), 2, evaluate=False)
    assert solve_service._radical_cases_result(equation, x, []) is None


def test_radical_case_solver_extraneous_step_names_the_reason():
    x = sympy.Symbol("x")
    equation = solve_service.parsing.parse_expression_tree(
        "sqrt(x)=x-2", allow_equation=True
    )
    result = solve_service._radical_cases_result(equation, x, [])
    assert result is not None
    assert result.steps[0].rule == "RadicalCandidates"
    assert result.steps[0].title == "Eliminación de radicales y verificación"
    assert "verifica la ecuación original" in result.steps[0].description
    assert "no satisface la ecuación original; se descarta (raíz extraña)" in (
        result.steps[0].description
    )


def test_rational_domain_rejects_numerator_above_degree_four():
    x = sympy.Symbol("x")
    equation = solve_service.parsing.parse_expression_tree(
        "x**6/x=0", allow_equation=True
    )
    assert solve_service._rational_domain_result(
        equation, x, [sympy.Integer(0)], []
    ) is None


def test_rational_domain_rejects_non_polynomial_numerator():
    x = sympy.Symbol("x")
    equation = solve_service.parsing.parse_expression_tree(
        "(x+sqrt(x))/x=0", allow_equation=True
    )
    assert solve_service._rational_domain_result(
        equation, x, [sympy.Integer(0)], []
    ) is None


def test_rational_domain_requires_original_exclusions():
    x = sympy.Symbol("x")
    equation = solve_service.parsing.parse_expression_tree("1/x=0", allow_equation=True)
    assert solve_service._rational_domain_result(equation, x, [], []) is None


@pytest.mark.parametrize(
    "text", ["P(1234,1)", "P(1,1234)", "P(-1,0)", "P(171,1)", "P(2,3)"]
)
def test_permutation_alias_reports_exact_range_message(text):
    with pytest.raises(solve_service.parsing.ParseSecurityError) as excinfo:
        solve_service.parsing.permutation_alias_args(text)
    assert str(excinfo.value) == (
        "Permutaciones: se requiere 0 <= r <= n <= 170, con enteros."
    )


def test_permutation_alias_accepts_explicit_positive_signs():
    assert solve_service.parsing.permutation_alias_args("P(+5,+2)") == (5, 2)


def test_inequality_tree_resolves_euler_constant_on_each_side():
    assert solve_service.parsing.parse_inequality_tree("e<x").lhs == sympy.E
    assert solve_service.parsing.parse_inequality_tree("x<e").rhs == sympy.E


# S19 targeted coverage r300 - exact step contract of real-domain helpers
def test_absolute_value_steps_zero_radius_is_a_single_root_step():
    x = sympy.Symbol("x")
    equation = sympy.Eq(sympy.Abs(x - 1), 0, evaluate=False)
    steps, solutions = solve_service._absolute_value_steps(equation, x)
    assert solutions == [sympy.Integer(1)]
    assert steps[0].index == 0
    assert steps[0].latex_before == sympy.latex(equation)
    assert steps[0].latex_after == sympy.latex(sympy.Eq(x, sympy.Integer(1)))
    assert steps[0].description == "Si b = 0, |x-a| solo vale cero en x = a."


def test_absolute_value_steps_positive_radius_orders_and_formats_both_roots():
    x = sympy.Symbol("x")
    equation = sympy.Eq(sympy.Abs(x - 1), 2, evaluate=False)
    steps, solutions = solve_service._absolute_value_steps(equation, x)
    assert solutions == [sympy.Integer(3), sympy.Integer(-1)]
    assert steps[0].index == 0
    assert steps[0].latex_before == sympy.latex(equation)
    assert steps[0].latex_after == r"x = 3,\quad x = -1"


def test_absolute_value_steps_negative_radius_reports_the_exact_reason():
    x = sympy.Symbol("x")
    equation = sympy.Eq(sympy.Abs(x - 1), -2, evaluate=False)
    steps, solutions = solve_service._absolute_value_steps(equation, x)
    assert solutions == []
    assert steps[0].description == (
        "El valor absoluto siempre es no negativo; como b < 0, "
        "no existe solución real."
    )


def test_absolute_value_equidistance_distinct_centers_preserve_step_contract():
    x = sympy.Symbol("x")
    equation = sympy.Eq(sympy.Abs(x - 1), sympy.Abs(x - 5), evaluate=False)
    steps, solutions = solve_service._absolute_value_equidistance_steps(equation, x)
    assert solutions == [sympy.Integer(3)]
    assert steps[0].index == 0
    assert steps[0].latex_before == sympy.latex(equation)
    assert steps[0].latex_after == sympy.latex(sympy.Eq(x, sympy.Integer(3)))


def test_absolute_value_case_solver_preserves_full_three_region_contract():
    x = sympy.Symbol("x")
    equation = sympy.Eq(
        sympy.Abs(x) + sympy.Abs(x - 2) + sympy.Abs(x - 4), 6, evaluate=False
    )
    result = solve_service._absolute_value_cases_result(equation, x, ["w"])
    assert result is not None
    assert [solution.text for solution in result.solutions] == ["0", "4"]
    assert result.input_eq == equation
    assert result.variable == x
    assert result.has_detailed_steps is True
    assert result.warnings == ["w"]
    assert result.steps[0].index == 0
    assert result.steps[0].latex_before == sympy.latex(equation)
    assert result.steps[0].latex_after == r"x = 0,\quad x = 4"
    assert result.steps[0].description == (
        "En x < 0: x = 0 no pertenece al tramo; se descarta (raíz extraña). "
        "En 0 ≤ x < 2: x = 0, pertenece al tramo y se acepta. "
        "En 2 ≤ x < 4: x = 4 no pertenece al tramo; se descarta (raíz extraña). "
        "En x ≥ 4: x = 4, pertenece al tramo y se acepta."
    )


def test_absolute_value_case_solver_contradiction_preserves_full_contract():
    x = sympy.Symbol("x")
    equation = sympy.Eq(sympy.Abs(x) + sympy.Abs(x - 2), 1, evaluate=False)
    result = solve_service._absolute_value_cases_result(equation, x, [])
    assert result is not None
    assert result.input_eq == equation
    assert result.variable == x
    assert result.has_detailed_steps is True
    assert result.steps[0].index == 0
    assert result.steps[0].latex_before == sympy.latex(equation)
    assert result.steps[0].description == (
        "En x < 0: x = 1/2 no pertenece al tramo; se descarta (raíz extraña). "
        "En 0 ≤ x < 2 la ecuación queda 1 = 0: sin solución. "
        "En x ≥ 2: x = 3/2 no pertenece al tramo; se descarta (raíz extraña)."
    )


def test_rational_domain_identity_preserves_full_step_contract():
    x = sympy.Symbol("x")
    equation = solve_service.parsing.parse_expression_tree("x/x=1", allow_equation=True)
    result = solve_service._rational_domain_result(equation, x, [sympy.Integer(0)], [])
    assert result is not None
    assert result.steps[0].index == 0
    assert result.steps[0].latex_before == sympy.latex(equation)
    assert result.steps[0].latex_after == r"x \neq 0"
    assert result.steps[0].description == (
        "Restricción de dominio original: x≠0. La ecuación se cumple para toda x "
        "del dominio; el punto excluido no pertenece al conjunto solución."
    )


def test_rational_domain_constant_numerator_preserves_full_step_contract():
    x = sympy.Symbol("x")
    equation = solve_service.parsing.parse_expression_tree("1/x=0", allow_equation=True)
    result = solve_service._rational_domain_result(equation, x, [sympy.Integer(0)], [])
    assert result is not None
    assert result.steps[0].index == 0
    assert result.steps[0].latex_before == sympy.latex(equation)
    assert result.steps[0].latex_after == r"x \neq 0"
    assert result.steps[0].description == (
        "Restricción de dominio original: x≠0. Al llevar todo a un denominador común "
        "el numerador es la constante no nula 1; no existe solución."
    )


def test_rational_domain_discarded_root_reports_exact_step():
    x = sympy.Symbol("x")
    equation = solve_service.parsing.parse_expression_tree(
        "((x-1)**2*(x-2))/(x-1)=0", allow_equation=True
    )
    result = solve_service._rational_domain_result(equation, x, [sympy.Integer(1)], [])
    assert result is not None
    assert result.steps[0].description == (
        "Restricción de dominio original: x≠1. x = 1 anula el numerador pero "
        "no pertenece al dominio; se descarta."
    )
    assert result.steps[0].latex_after == r"x \neq 1"


def test_rational_domain_all_roots_excluded_is_a_contradiction_step():
    x = sympy.Symbol("x")
    equation = sympy.Eq(x ** 2 - 1, sympy.Integer(0), evaluate=False)
    result = solve_service._rational_domain_result(
        equation, x, [sympy.Integer(1), sympy.Integer(-1)], []
    )
    assert result is not None
    assert result.result_type == solve_service.ResultType.CONTRADICTION
    assert result.solutions == []
    assert result.input_eq == equation
    assert result.variable == x
    assert result.has_detailed_steps is True
    assert result.warnings == []
    assert result.steps[0].description == (
        "Restricción de dominio original: x≠1, x≠-1. x = -1 anula el numerador "
        "pero no pertenece al dominio; se descarta. x = 1 anula el numerador "
        "pero no pertenece al dominio; se descarta."
    )
    assert result.steps[0].latex_after == r"x \neq 1, x \neq -1"


def test_rational_domain_uncancelled_degree_four_keeps_valid_root():
    x = sympy.Symbol("x")
    equation = solve_service.parsing.parse_expression_tree(
        "(x**4-1)/(x-1)=1", allow_equation=True
    )
    result = solve_service._rational_domain_result(
        equation, x, [sympy.Integer(1)], ["w"]
    )
    assert result is not None
    assert result.result_type == solve_service.ResultType.EQUATION_SOLUTIONS
    assert [solution.text for solution in result.solutions] == ["0"]
    assert result.input_eq == equation
    assert result.variable == x
    assert result.has_detailed_steps is True
    assert result.warnings == ["w"]
    assert result.steps[0].latex_before == sympy.latex(equation)
    assert result.steps[0].description == (
        "Restricción de dominio original: x≠1. x = 1 anula el numerador pero "
        "no pertenece al dominio; se descarta."
    )


def test_radical_case_solver_no_candidate_preserves_full_step_contract():
    x = sympy.Symbol("x")
    equation = sympy.Eq(sympy.sqrt(x ** 2 + 1), 0, evaluate=False)
    result = solve_service._radical_cases_result(equation, x, [])
    assert result is not None
    assert result.steps[0].index == 0
    assert result.steps[0].latex_before == sympy.latex(equation)
    assert result.steps[0].latex_after == r"\varnothing"


def test_radical_case_solver_extraneous_root_preserves_full_step_contract():
    x = sympy.Symbol("x")
    equation = sympy.Eq(sympy.sqrt(x), x - 2, evaluate=False)
    result = solve_service._radical_cases_result(equation, x, ["w"])
    assert result is not None
    assert [solution.text for solution in result.solutions] == ["4"]
    assert result.input_eq == equation
    assert result.variable == x
    assert result.has_detailed_steps is True
    assert result.warnings == ["w"]
    assert result.steps[0].index == 0
    assert result.steps[0].latex_before == sympy.latex(equation)
    assert result.steps[0].latex_after == r"x = 4"
    assert result.steps[0].description == (
        "Candidato x = 1: no satisface la ecuación original; se descarta "
        "(raíz extraña). Candidato x = 4: verifica la ecuación original."
    )


def test_radical_case_solver_reports_two_verified_roots():
    x = sympy.Symbol("x")
    equation = solve_service.parsing.parse_expression_tree(
        "sqrt(x**2-4)=0", allow_equation=True
    )
    result = solve_service._radical_cases_result(equation, x, ["w"])
    assert result is not None
    assert [solution.text for solution in result.solutions] == ["-2", "2"]
    assert result.input_eq == equation
    assert result.variable == x
    assert result.has_detailed_steps is True
    assert result.warnings == ["w"]
    assert result.steps[0].latex_after == r"x = -2,\quad x = 2"
    assert result.steps[0].description == (
        "Candidato x = -2: verifica la ecuación original. "
        "Candidato x = 2: verifica la ecuación original."
    )


def test_radical_case_solver_ignores_constant_radicals():
    x = sympy.Symbol("x")
    equation = solve_service.parsing.parse_expression_tree(
        "sqrt(2)+sqrt(x)=3", allow_equation=True
    )
    result = solve_service._radical_cases_result(equation, x, [])
    assert result is not None
    assert [solution.text for solution in result.solutions] == ["11 - 6*sqrt(2)"]
    assert result.steps[0].description == (
        "Candidato x = 11 - 6*sqrt(2): verifica la ecuación original."
    )
    assert result.steps[0].latex_after == r"x = 11 - 6 \sqrt{2}"


def test_radical_case_solver_reports_negative_radicand_with_three_radicals():
    x = sympy.Symbol("x")
    equation = solve_service.parsing.parse_expression_tree(
        "sqrt(x-1)+sqrt(x-2)+sqrt(x-3)=0", allow_equation=True
    )
    result = solve_service._radical_cases_result(equation, x, [])
    assert result is not None
    assert result.solutions == []
    assert result.steps[0].latex_after == r"\varnothing"
    assert result.steps[0].description == (
        "Candidato x = 2 - 2*sqrt(3)/3: radicando negativo en una raíz par; "
        "se descarta (raíz extraña). Candidato x = 2*sqrt(3)/3 + 2: no "
        "satisface la ecuación original; se descarta (raíz extraña)."
    )


def test_radical_case_solver_rejects_four_zero_sum_radicals():
    x = sympy.Symbol("x")
    equation = solve_service.parsing.parse_expression_tree(
        "sqrt(x-1)+sqrt(x-2)+sqrt(x-3)+sqrt(x-4)=0", allow_equation=True
    )
    assert solve_service._radical_cases_result(equation, x, []) is None


def test_absolute_value_steps_symbolic_radius_keeps_conditional_description():
    x = sympy.Symbol("x")
    radius = sympy.Symbol("r", real=True)
    equation = sympy.Eq(sympy.Abs(x), radius, evaluate=False)
    steps, solutions = solve_service._absolute_value_steps(equation, x)
    assert solutions == [radius, -radius]
    assert steps[0].description == (
        "Para |x-a| = b: si b < 0 no hay solución; si b = 0, x = a; "
        "si b > 0, x = a ± b. Las dos expresiones son condicionales a b > 0."
    )


@pytest.mark.parametrize(
    "text,expected",
    [
        ("P(0,0)", (0, 0)),
        ("P(1,1)", (1, 1)),
        ("P(170,170)", (170, 170)),
        ("P(170,0)", (170, 0)),
    ],
)
def test_permutation_alias_accepts_inclusive_boundaries(text, expected):
    assert solve_service.parsing.permutation_alias_args(text) == expected


@pytest.mark.parametrize(
    "text", ["P(1,2)", "P(0,1)", "P(171,171)", "P(171,0)", "P(-1,0)"]
)
def test_permutation_alias_rejects_out_of_range_boundaries(text):
    with pytest.raises(solve_service.parsing.ParseSecurityError):
        solve_service.parsing.permutation_alias_args(text)


_R544_SNAPSHOT_CASES = [('sec(x)=-2',
  'x',
  'rad',
  {'input_eq': 'Eq(sec(x), -2)',
   'variable': 'x',
   'result_type': 'equation_solutions',
   'solutions': [{'text': '2*pi/3', 'latex': '\\frac{2 \\pi}{3}', 'is_complex': False},
                 {'text': '4*pi/3', 'latex': '\\frac{4 \\pi}{3}', 'is_complex': False}],
   'steps': [{'index': 0,
              'title': 'Reducción de secante a coseno',
              'description': 'Se usa sec(x)=1/cos(x), de modo que cos(x)=-1/2. Se resuelve el coseno '
                             'directamente en [0, 2π), se expresa la segunda rama como 4π/3 (no como -2π/3) '
                             'y se verifican ambas raíces en la ecuación secante original.',
              'rule': 'SecantReciprocalIdentity',
              'latex_before': '\\sec{\\left(x \\right)} = -2',
              'latex_after': '\\left\\{\\frac{2 \\pi}{3},\\ \\frac{4 \\pi}{3}\\right\\}'}],
   'has_detailed_steps': True,
   'warnings': []}),
 ('sec(x)=-2',
  'x',
  None,
  {'input_eq': 'Eq(sec(x), -2)',
   'variable': 'x',
   'result_type': 'equation_solutions',
   'solutions': [{'text': '2*pi/3', 'latex': '\\frac{2 \\pi}{3}', 'is_complex': False},
                 {'text': '4*pi/3', 'latex': '\\frac{4 \\pi}{3}', 'is_complex': False}],
   'steps': [{'index': 0,
              'title': 'Reducción de secante a coseno',
              'description': 'Se usa sec(x)=1/cos(x), de modo que cos(x)=-1/2. Se resuelve el coseno '
                             'directamente en [0, 2π), se expresa la segunda rama como 4π/3 (no como -2π/3) '
                             'y se verifican ambas raíces en la ecuación secante original.',
              'rule': 'SecantReciprocalIdentity',
              'latex_before': '\\sec{\\left(x \\right)} = -2',
              'latex_after': '\\left\\{\\frac{2 \\pi}{3},\\ \\frac{4 \\pi}{3}\\right\\}'}],
   'has_detailed_steps': True,
   'warnings': []}),
 ('cot(x)=1',
  'x',
  'rad',
  {'input_eq': 'Eq(cot(x), 1)',
   'variable': 'x',
   'result_type': 'equation_solutions',
   'solutions': [{'text': 'pi/4', 'latex': '\\frac{\\pi}{4}', 'is_complex': False},
                 {'text': '5*pi/4', 'latex': '\\frac{5 \\pi}{4}', 'is_complex': False}],
   'steps': [{'index': 0,
              'title': 'Reducción de cotangente a tangente',
              'description': 'Se usa cot(x)=1/tan(x) para x con sin(x)≠0, de modo que tan(x)=1. Se resuelve '
                             'la tangente directamente en [0, 2π), se enumeran ambas ramas del período y se '
                             'verifican ambas raíces en la ecuación cotangente original.',
              'rule': 'CotangentReciprocalIdentity',
              'latex_before': '\\cot{\\left(x \\right)} = 1',
              'latex_after': '\\left\\{\\frac{\\pi}{4},\\ \\frac{5 \\pi}{4}\\right\\}'}],
   'has_detailed_steps': True,
   'warnings': []}),
 ('cot(x)=1',
  'x',
  None,
  {'input_eq': 'Eq(cot(x), 1)',
   'variable': 'x',
   'result_type': 'equation_solutions',
   'solutions': [{'text': 'pi/4', 'latex': '\\frac{\\pi}{4}', 'is_complex': False},
                 {'text': '5*pi/4', 'latex': '\\frac{5 \\pi}{4}', 'is_complex': False}],
   'steps': [{'index': 0,
              'title': 'Reducción de cotangente a tangente',
              'description': 'Se usa cot(x)=1/tan(x) para x con sin(x)≠0, de modo que tan(x)=1. Se resuelve '
                             'la tangente directamente en [0, 2π), se enumeran ambas ramas del período y se '
                             'verifican ambas raíces en la ecuación cotangente original.',
              'rule': 'CotangentReciprocalIdentity',
              'latex_before': '\\cot{\\left(x \\right)} = 1',
              'latex_after': '\\left\\{\\frac{\\pi}{4},\\ \\frac{5 \\pi}{4}\\right\\}'}],
   'has_detailed_steps': True,
   'warnings': []}),
 ('sin(2*x)=cos(x)',
  'x',
  'rad',
  {'input_eq': 'Eq(sin(2*x), cos(x))',
   'variable': 'x',
   'result_type': 'equation_solutions',
   'solutions': [{'text': 'pi/6', 'latex': '\\frac{\\pi}{6}', 'is_complex': False},
                 {'text': 'pi/2', 'latex': '\\frac{\\pi}{2}', 'is_complex': False},
                 {'text': '5*pi/6', 'latex': '\\frac{5 \\pi}{6}', 'is_complex': False},
                 {'text': '3*pi/2', 'latex': '\\frac{3 \\pi}{2}', 'is_complex': False}],
   'steps': [{'index': 0,
              'title': 'Factorización mediante ángulo doble',
              'description': 'Se aplica sin(2x)=2sin(x)cos(x), obteniendo cos(x)(2sin(x)-1)=0. Se resuelven '
                             'ambos factores dentro de [0, 2π) y se verifican las cuatro raíces en la '
                             'ecuación original.',
              'rule': 'DoubleAngleFactorization',
              'latex_before': '\\sin{\\left(2 x \\right)} = \\cos{\\left(x \\right)}',
              'latex_after': '\\left\\{\\frac{\\pi}{6},\\ \\frac{\\pi}{2},\\ \\frac{5 \\pi}{6},\\ \\frac{3 '
                             '\\pi}{2}\\right\\}'}],
   'has_detailed_steps': True,
   'warnings': []}),
 ('sin(2*x)=cos(x)',
  'x',
  None,
  {'input_eq': 'Eq(sin(2*x), cos(x))',
   'variable': 'x',
   'result_type': 'equation_solutions',
   'solutions': [{'text': 'pi/6', 'latex': '\\frac{\\pi}{6}', 'is_complex': False},
                 {'text': 'pi/2', 'latex': '\\frac{\\pi}{2}', 'is_complex': False},
                 {'text': '5*pi/6', 'latex': '\\frac{5 \\pi}{6}', 'is_complex': False},
                 {'text': '3*pi/2', 'latex': '\\frac{3 \\pi}{2}', 'is_complex': False}],
   'steps': [{'index': 0,
              'title': 'Factorización mediante ángulo doble',
              'description': 'Se aplica sin(2x)=2sin(x)cos(x), obteniendo cos(x)(2sin(x)-1)=0. Se resuelven '
                             'ambos factores dentro de [0, 2π) y se verifican las cuatro raíces en la '
                             'ecuación original.',
              'rule': 'DoubleAngleFactorization',
              'latex_before': '\\sin{\\left(2 x \\right)} = \\cos{\\left(x \\right)}',
              'latex_after': '\\left\\{\\frac{\\pi}{6},\\ \\frac{\\pi}{2},\\ \\frac{5 \\pi}{6},\\ \\frac{3 '
                             '\\pi}{2}\\right\\}'}],
   'has_detailed_steps': True,
   'warnings': []}),
 ('2*sin(x)^2-sin(x)-1=0',
  'x',
  'rad',
  {'input_eq': 'Eq(2*sin(x)**2 - sin(x) - 1*1, 0)',
   'variable': 'x',
   'result_type': 'equation_solutions',
   'solutions': [{'text': 'pi/2', 'latex': '\\frac{\\pi}{2}', 'is_complex': False},
                 {'text': '7*pi/6', 'latex': '\\frac{7 \\pi}{6}', 'is_complex': False},
                 {'text': '11*pi/6', 'latex': '\\frac{11 \\pi}{6}', 'is_complex': False}],
   'steps': [{'index': 0,
              'title': 'Reducción cuadrática con u = sin(x)',
              'description': 'Se resuelve el polinomio cuadrático en u=sin(x), se generan ambas ramas reales '
                             'del seno y se conservan las raíces distintas dentro de [0, 2π), verificadas en '
                             'la ecuación original.',
              'rule': 'QuadraticSineSubstitution',
              'latex_before': '2 \\sin^{2}{\\left(x \\right)} - \\sin{\\left(x \\right)} - 1 = 0',
              'latex_after': 'x = \\frac{\\pi}{2},\\quad x = \\frac{7 \\pi}{6},\\quad x = \\frac{11 '
                             '\\pi}{6}'}],
   'has_detailed_steps': True,
   'warnings': []}),
 ('2*sin(x)^2-sin(x)-1=0',
  'x',
  None,
  {'input_eq': 'Eq(2*sin(x)**2 - sin(x) - 1*1, 0)',
   'variable': 'x',
   'result_type': 'equation_solutions',
   'solutions': [{'text': 'pi/2', 'latex': '\\frac{\\pi}{2}', 'is_complex': False},
                 {'text': '7*pi/6', 'latex': '\\frac{7 \\pi}{6}', 'is_complex': False},
                 {'text': '11*pi/6', 'latex': '\\frac{11 \\pi}{6}', 'is_complex': False}],
   'steps': [{'index': 0,
              'title': 'Reducción cuadrática con u = sin(x)',
              'description': 'Se resuelve el polinomio cuadrático en u=sin(x), se generan ambas ramas reales '
                             'del seno y se conservan las raíces distintas dentro de [0, 2π), verificadas en '
                             'la ecuación original.',
              'rule': 'QuadraticSineSubstitution',
              'latex_before': '2 \\sin^{2}{\\left(x \\right)} - \\sin{\\left(x \\right)} - 1 = 0',
              'latex_after': 'x = \\frac{\\pi}{2},\\quad x = \\frac{7 \\pi}{6},\\quad x = \\frac{11 '
                             '\\pi}{6}'}],
   'has_detailed_steps': True,
   'warnings': []}),
 ('sin(x)^2=1/4',
  'x',
  'rad',
  {'input_eq': 'Eq(sin(x)**2, 1/4)',
   'variable': 'x',
   'result_type': 'equation_solutions',
   'solutions': [{'text': 'pi/6', 'latex': '\\frac{\\pi}{6}', 'is_complex': False},
                 {'text': '5*pi/6', 'latex': '\\frac{5 \\pi}{6}', 'is_complex': False},
                 {'text': '7*pi/6', 'latex': '\\frac{7 \\pi}{6}', 'is_complex': False},
                 {'text': '11*pi/6', 'latex': '\\frac{11 \\pi}{6}', 'is_complex': False}],
   'steps': [{'index': 0,
              'title': 'Reducción cuadrática con u = sin(x)',
              'description': 'Se resuelve el polinomio cuadrático en u=sin(x), se generan ambas ramas reales '
                             'del seno y se conservan las raíces distintas dentro de [0, 2π), verificadas en '
                             'la ecuación original.',
              'rule': 'QuadraticSineSubstitution',
              'latex_before': '\\sin^{2}{\\left(x \\right)} = 1 \\cdot \\frac{1}{4}',
              'latex_after': 'x = \\frac{\\pi}{6},\\quad x = \\frac{5 \\pi}{6},\\quad x = \\frac{7 '
                             '\\pi}{6},\\quad x = \\frac{11 \\pi}{6}'}],
   'has_detailed_steps': True,
   'warnings': []}),
 ('tanh(x)=1/2',
  'x',
  'rad',
  {'input_eq': 'Eq(tanh(x), 1/2)',
   'variable': 'x',
   'result_type': 'equation_solutions',
   'solutions': [{'text': 'log(3)/2', 'latex': '\\frac{\\log{\\left(3 \\right)}}{2}', 'is_complex': False}],
   'steps': [{'index': 0,
              'title': 'Raíz real única de la tangente hiperbólica',
              'description': 'Sea t=e^x>0. De tanh(x)=(t²-1)/(t²+1)=1/2 se obtiene t²=3; por positividad '
                             "t=√3 y x=ln(√3)=ln(3)/2. Como tanh'(x)=sech²(x)>0 en R, esta raíz es la única "
                             'real. La sustitución exacta en la ecuación original da cero.',
              'rule': 'HyperbolicTangentHalfUniqueReal',
              'latex_before': '\\tanh{\\left(x \\right)} = 1 \\cdot \\frac{1}{2}',
              'latex_after': 'x = \\frac{\\log{\\left(3 \\right)}}{2}'}],
   'has_detailed_steps': True,
   'warnings': []}),
 ('tanh(x)=1/2',
  'x',
  'deg',
  {'input_eq': 'Eq(tanh(x), 1/2)',
   'variable': 'x',
   'result_type': 'equation_solutions',
   'solutions': [{'text': 'log(3)/2', 'latex': '\\frac{\\log{\\left(3 \\right)}}{2}', 'is_complex': False}],
   'steps': [{'index': 0,
              'title': 'Raíz real única de la tangente hiperbólica',
              'description': 'Sea t=e^x>0. De tanh(x)=(t²-1)/(t²+1)=1/2 se obtiene t²=3; por positividad '
                             "t=√3 y x=ln(√3)=ln(3)/2. Como tanh'(x)=sech²(x)>0 en R, esta raíz es la única "
                             'real. La sustitución exacta en la ecuación original da cero.',
              'rule': 'HyperbolicTangentHalfUniqueReal',
              'latex_before': '\\tanh{\\left(x \\right)} = 1 \\cdot \\frac{1}{2}',
              'latex_after': 'x = \\frac{\\log{\\left(3 \\right)}}{2}'}],
   'has_detailed_steps': True,
   'warnings': []}),
 ('tanh(x)=1/2',
  'x',
  None,
  {'input_eq': 'Eq(tanh(x), 1/2)',
   'variable': 'x',
   'result_type': 'equation_solutions',
   'solutions': [{'text': 'log(3)/2', 'latex': '\\frac{\\log{\\left(3 \\right)}}{2}', 'is_complex': False}],
   'steps': [{'index': 0,
              'title': 'Raíz real única de la tangente hiperbólica',
              'description': 'Sea t=e^x>0. De tanh(x)=(t²-1)/(t²+1)=1/2 se obtiene t²=3; por positividad '
                             "t=√3 y x=ln(√3)=ln(3)/2. Como tanh'(x)=sech²(x)>0 en R, esta raíz es la única "
                             'real. La sustitución exacta en la ecuación original da cero.',
              'rule': 'HyperbolicTangentHalfUniqueReal',
              'latex_before': '\\tanh{\\left(x \\right)} = 1 \\cdot \\frac{1}{2}',
              'latex_after': 'x = \\frac{\\log{\\left(3 \\right)}}{2}'}],
   'has_detailed_steps': True,
   'warnings': []}),
 ('tan(x)=sqrt(3)',
  'x',
  'rad',
  {'input_eq': 'Eq(tan(x), sqrt(3))',
   'variable': 'x',
   'result_type': 'equation_solutions',
   'solutions': [{'text': 'ImageSet(Lambda(_n, _n*pi + pi/3), Integers)',
                  'latex': '\\left\\{n \\pi + \\frac{\\pi}{3}\\; \\middle|\\; n \\in \\mathbb{Z}\\right\\}',
                  'is_complex': False}],
   'steps': [{'index': 0,
              'title': 'Solución general por periodicidad',
              'description': 'La tangente tiene período fundamental π. La ImageSet expresa todas las '
                             'soluciones reales mediante un parámetro entero.',
              'rule': 'TangentPeriodicity',
              'latex_before': '\\tan{\\left(x \\right)} = \\sqrt{3}',
              'latex_after': '\\left\\{n \\pi + \\frac{\\pi}{3}\\; \\middle|\\; n \\in '
                             '\\mathbb{Z}\\right\\}'}],
   'has_detailed_steps': True,
   'warnings': []}),
 ('tan(x)=sqrt(3)',
  'x',
  'deg',
  {'input_eq': 'Eq(tan(x), sqrt(3))',
   'variable': 'x',
   'result_type': 'equation_solutions',
   'solutions': [{'text': '60', 'latex': '60', 'is_complex': False}],
   'steps': [],
   'has_detailed_steps': False,
   'warnings': []}),
 ('sin(x)=1/2',
  'x',
  'rad',
  {'input_eq': 'Eq(sin(x), 1/2)',
   'variable': 'x',
   'result_type': 'equation_solutions',
   'solutions': [{'text': 'pi/6', 'latex': '\\frac{\\pi}{6}', 'is_complex': False},
                 {'text': '5*pi/6', 'latex': '\\frac{5 \\pi}{6}', 'is_complex': False}],
   'steps': [],
   'has_detailed_steps': False,
   'warnings': []}),
 ('sin(x)=1/2',
  'x',
  'deg',
  {'input_eq': 'Eq(sin(x), 1/2)',
   'variable': 'x',
   'result_type': 'equation_solutions',
   'solutions': [{'text': '30', 'latex': '30', 'is_complex': False},
                 {'text': '150', 'latex': '150', 'is_complex': False}],
   'steps': [],
   'has_detailed_steps': False,
   'warnings': []}),
 ('sin(x)+cos(x)=1',
  'x',
  'rad',
  {'input_eq': 'Eq(sin(x) + cos(x), 1)',
   'variable': 'x',
   'result_type': 'equation_solutions',
   'solutions': [{'text': '0', 'latex': '0', 'is_complex': False},
                 {'text': 'pi/2', 'latex': '\\frac{\\pi}{2}', 'is_complex': False}],
   'steps': [],
   'has_detailed_steps': False,
   'warnings': []}),
 ('x**2-4',
  None,
  'rad',
  {'input_eq': 'Eq(x**2 - 1*4, 0)',
   'variable': 'x',
   'result_type': 'equation_solutions',
   'solutions': [{'text': '2', 'latex': '2', 'is_complex': False},
                 {'text': '-2', 'latex': '-2', 'is_complex': False}],
   'steps': [{'index': 0,
              'title': 'Normalización',
              'description': 'Se agrupan todos los términos en un lado de la ecuación.',
              'rule': 'Normalize',
              'latex_before': 'x^{2} - 4 = 0',
              'latex_after': 'x^{2} - 4 = 0'},
             {'index': 1,
              'title': 'Identificar coeficientes',
              'description': 'a = 1, b = 0, c = -4.',
              'rule': 'IdentifyCoefficients',
              'latex_before': 'x^{2} - 4 = 0',
              'latex_after': 'a=1,\\ b=0,\\ c=-4'},
             {'index': 2,
              'title': 'Calcular el discriminante',
              'description': 'D = b² - 4ac.',
              'rule': 'Discriminant',
              'latex_before': 'b^2-4ac',
              'latex_after': '16'},
             {'index': 3,
              'title': 'Fórmula general',
              'description': 'x = (-b ± √D) / (2a).',
              'rule': 'QuadraticFormula',
              'latex_before': 'x^{2} - 4 = 0',
              'latex_after': 'x_1=2,\\ x_2=-2'}],
   'has_detailed_steps': True,
   'warnings': ['Sin signo =: en Resolver se interpreta la expresión como una ecuación igual a 0.',
                "Variable inferida automáticamente: 'x'."]}),
 ('x**2-4=0',
  'x',
  'rad',
  {'input_eq': 'Eq(x**2 - 1*4, 0)',
   'variable': 'x',
   'result_type': 'equation_solutions',
   'solutions': [{'text': '2', 'latex': '2', 'is_complex': False},
                 {'text': '-2', 'latex': '-2', 'is_complex': False}],
   'steps': [{'index': 0,
              'title': 'Normalización',
              'description': 'Se agrupan todos los términos en un lado de la ecuación.',
              'rule': 'Normalize',
              'latex_before': 'x^{2} - 4 = 0',
              'latex_after': 'x^{2} - 4 = 0'},
             {'index': 1,
              'title': 'Identificar coeficientes',
              'description': 'a = 1, b = 0, c = -4.',
              'rule': 'IdentifyCoefficients',
              'latex_before': 'x^{2} - 4 = 0',
              'latex_after': 'a=1,\\ b=0,\\ c=-4'},
             {'index': 2,
              'title': 'Calcular el discriminante',
              'description': 'D = b² - 4ac.',
              'rule': 'Discriminant',
              'latex_before': 'b^2-4ac',
              'latex_after': '16'},
             {'index': 3,
              'title': 'Fórmula general',
              'description': 'x = (-b ± √D) / (2a).',
              'rule': 'QuadraticFormula',
              'latex_before': 'x^{2} - 4 = 0',
              'latex_after': 'x_1=2,\\ x_2=-2'}],
   'has_detailed_steps': True,
   'warnings': []}),
 ('a*x=b',
  'x',
  'rad',
  {'input_eq': 'Eq(a*x, b)',
   'variable': 'x',
   'result_type': 'equation_solutions',
   'solutions': [{'text': 'b/a', 'latex': '\\frac{b}{a}', 'is_complex': False}],
   'steps': [{'index': 0,
              'title': 'Normalización',
              'description': 'Se agrupan todos los términos en un lado de la ecuación.',
              'rule': 'Normalize',
              'latex_before': 'a x = b',
              'latex_after': 'a x - b = 0'},
             {'index': 1,
              'title': 'Despejar la variable',
              'description': 'x = -(- b)/(a).',
              'rule': 'IsolateVariable',
              'latex_before': 'a x - b = 0',
              'latex_after': 'x = \\frac{b}{a}'}],
   'has_detailed_steps': True,
   'warnings': ['Se despeja x; parámetros libres: a, b.']}),
 ('2*x+3=7',
  'x',
  'deg',
  {'input_eq': 'Eq(2*x + 3, 7)',
   'variable': 'x',
   'result_type': 'equation_solutions',
   'solutions': [{'text': '2', 'latex': '2', 'is_complex': False}],
   'steps': [{'index': 0,
              'title': 'Normalización',
              'description': 'Se agrupan todos los términos en un lado de la ecuación.',
              'rule': 'Normalize',
              'latex_before': '2 x + 3 = 7',
              'latex_after': '2 x - 4 = 0'},
             {'index': 1,
              'title': 'Despejar la variable',
              'description': 'x = -(-4)/(2).',
              'rule': 'IsolateVariable',
              'latex_before': '2 x - 4 = 0',
              'latex_after': 'x = 2'}],
   'has_detailed_steps': True,
   'warnings': []}),
 ('x-x=0',
  'x',
  'rad',
  {'input_eq': 'Eq(-x + x, 0)',
   'variable': None,
   'result_type': 'identity',
   'solutions': [],
   'steps': [],
   'has_detailed_steps': False,
   'warnings': []}),
 ('2=2',
  None,
  'rad',
  {'input_eq': 'Eq(2, 2)',
   'variable': None,
   'result_type': 'identity',
   'solutions': [],
   'steps': [],
   'has_detailed_steps': False,
   'warnings': []}),
 ('2=3',
  None,
  'rad',
  {'input_eq': 'Eq(2, 3)',
   'variable': None,
   'result_type': 'contradiction',
   'solutions': [],
   'steps': [],
   'has_detailed_steps': False,
   'warnings': []})]


# ---------------------------------------------------------------------------
# R544 — pruebas dirigidas para los sobrevivientes de mutación de S19 backend
# (solve_equation y helpers congelados de trigonometría/hiperbólicas).
# Estas pruebas viven en test_solve.py porque es uno de los cuatro archivos que
# mutmut selecciona (pytest_add_cli_args_test_selection). Los valores esperados
# son la salida verificada del código actual; no se cambió ningún umbral ni mutante.
# ---------------------------------------------------------------------------


def _r544_snapshot(result):
    return {
        "input_eq": str(result.input_eq),
        "variable": None if result.variable is None else str(result.variable),
        "result_type": result.result_type.value,
        "solutions": [
            {"text": s.text, "latex": s.latex, "is_complex": s.is_complex}
            for s in result.solutions
        ],
        "steps": [
            {
                "index": s.index,
                "title": s.title,
                "description": s.description,
                "rule": s.rule,
                "latex_before": s.latex_before,
                "latex_after": s.latex_after,
            }
            for s in result.steps
        ],
        "has_detailed_steps": result.has_detailed_steps,
        "warnings": list(result.warnings),
    }


@pytest.mark.parametrize(
    "equation,variable,angle_unit,expected",
    [(e, v, u, s) for e, v, u, s in _R544_SNAPSHOT_CASES],
    ids=[f"{e}|{v}|{u}" for e, v, u, _ in _R544_SNAPSHOT_CASES],
)
def test_r544_solve_equation_snapshot(equation, variable, angle_unit, expected):
    if angle_unit is None:
        result = solve_service.solve_equation(equation, variable)
    else:
        result = solve_service.solve_equation(equation, variable, angle_unit)
    assert _r544_snapshot(result) == expected


@pytest.mark.parametrize(
    "helper,equation",
    [
        (solve_service._secant_minus_two_interval_result, "sec(x)=-2"),
        (solve_service._cotangent_equals_one_interval_result, "cot(x)=1"),
        (solve_service._double_angle_sine_equals_cosine_interval_result, "sin(2*x)=cos(x)"),
        (solve_service._quadratic_sine_interval_result, "2*sin(x)^2-sin(x)-1=0"),
    ],
    ids=["secant", "cotangent", "double_angle", "quadratic_sine"],
)
def test_r544_radian_helpers_fire_only_in_radians(helper, equation):
    eq = solve_service.parsing.parse_expression_tree(equation, allow_equation=True)
    var = sympy.Symbol("x")
    assert helper(eq, var, "rad", []) is not None
    assert helper(eq, var, "deg", []) is None
    assert helper(eq, var, "RAD", []) is None
    assert helper(eq, var, "XXradXX", []) is None


def test_r544_hyperbolic_tangent_half_returns_real_log_solution():
    eq = solve_service.parsing.parse_expression_tree("tanh(x)=1/2", allow_equation=True)
    result = solve_service._hyperbolic_tangent_half_real_result(eq, sympy.Symbol("x"), [])
    assert result is not None
    assert [s.text for s in result.solutions] == ["log(3)/2"]


def test_r544_ambiguous_variable_without_hint_raises_with_every_free_symbol():
    with pytest.raises(solve_service.AmbiguousVariableError) as info:
        solve_service.solve_equation("a*x=b", None, "rad")
    message = str(info.value)
    assert "más de una variable libre" in message
    assert "a, b, x" in message


# S19: explicit frozen inverse-trig branch witnesses in the suite actually
# selected by Mutmut. The separate HTTP suites remain unchanged.
@pytest.mark.parametrize(
    "helper,lhs,rhs,expected,rule",
    [
        (solve_service._arctan_sum_quarter_pi_result,
         lambda x: sympy.atan(x) + sympy.atan(2*x), sympy.pi/4,
         (sympy.sqrt(17)-3)/4, "ArctanSumQuarterPiBranch"),
        (solve_service._arccot_two_pi_thirds_result,
         lambda x: sympy.acot(x), 2*sympy.pi/3,
         -sympy.sqrt(3)/3, "ArccotTwoPiThirdsPrincipalBranch"),
    ],
    ids=["EC-I-05", "EC-I-06"],
)
def test_s19_inverse_trig_helper_exact_branch_contract(helper, lhs, rhs, expected, rule):
    x = sympy.Symbol("x")
    warnings = ["test warning"]
    equation = sympy.Eq(lhs(x), rhs, evaluate=False)
    for eq in (equation, sympy.Eq(rhs, lhs(x), evaluate=False)):
        result = helper(eq, x, "rad", warnings)
        assert result is not None
        assert result.input_eq == eq
        assert result.variable == x
        assert result.result_type.value == "equation_solutions"
        assert result.has_detailed_steps is True
        assert result.warnings == warnings
        assert len(result.solutions) == 1
        solution = result.solutions[0]
        root = sympy.sympify(solution.text)
        assert sympy.simplify(root-expected) == 0
        assert solution.is_complex is False
        assert solution.latex == sympy.latex(expected)
        assert len(result.steps) == 1
        step = result.steps[0]
        assert step.index == 0
        assert step.rule == rule
        assert step.latex_before == sympy.latex(eq)
        assert step.latex_after == sympy.latex(sympy.Eq(x, expected))
        residual = (sympy.atan(root) + sympy.atan(2*root)-rhs
                    if rule == "ArctanSumQuarterPiBranch"
                    else sympy.pi/2-sympy.atan(root)-rhs)
        assert abs(sympy.N(residual, 30)) < 1e-12

    # Do not intercept nearby equations, alternate symbols, or degree mode.
    assert helper(equation, x, "deg", warnings) is None
    assert helper(sympy.Eq(lhs(x), rhs+1, evaluate=False), x, "rad", warnings) is None
    y = sympy.Symbol("y")
    assert helper(sympy.Eq(lhs(y), rhs, evaluate=False), y, "rad", warnings) is None
    assert helper(sympy.Eq(x, 1, evaluate=False), x, "rad", warnings) is None


# SCI DEP-06: independent mathematical oracles for the two largest
# survivor concentrations in S19 source run 47152877197. These are not
# snapshots of the implementation and do not grant mutation acceptance.
@pytest.mark.parametrize("lhs,rhs,roots,domain", [
    (lambda x: (x-2)*(x+3)*sympy.log(x), lambda x: 0, [1, 2], "x>0"),
    (lambda x: (x-1)**2*sympy.log(x), lambda x: 0, [1], "x>0"),
    (lambda x: (x+2)*(x+3)*sympy.log(x), lambda x: 0, [1], "x>0"),
    (lambda x: sympy.exp(2*x)-5*sympy.exp(x)+6, lambda x: 0,
     [sympy.log(2), sympy.log(3)], None),
    (lambda x: sympy.exp(2*x)+3*sympy.exp(x)+2, lambda x: 0, [], None),
    (lambda x: sympy.exp(2*x)-sympy.exp(x)-2, lambda x: 0,
     [sympy.log(2)], None),
    (lambda x: x**sympy.Rational(2, 3), lambda x: 4, [-8, 8], None),
    (lambda x: x**sympy.Rational(2, 3), lambda x: 0, [0], None),
    (lambda x: x**sympy.Rational(2, 3), lambda x: -1, [], None),
    (lambda x: sympy.Abs(sympy.sqrt(x)-3), lambda x: 1, [4, 16], "x>=0"),
    (lambda x: sympy.Abs(sympy.sqrt(x)-1), lambda x: 2, [9], "x>=0"),
    (lambda x: sympy.Abs(sympy.sqrt(x)-2), lambda x: 0, [4], "x>=0"),
    (lambda x: sympy.Abs(sympy.sqrt(x)-2), lambda x: -1, [], "x>=0"),
    (lambda x: sympy.log(sympy.Abs(x)), lambda x: 0, [-1, 1], "x!=0"),
    (lambda x: sympy.log(sympy.Abs(x)), lambda x: 2, [-sympy.exp(2), sympy.exp(2)], "x!=0"),
], ids=["log-positive", "log-duplicate", "log-excluded",
        "exp-two", "exp-empty", "exp-one", "power-two", "power-zero",
        "power-negative", "abs-two", "abs-one", "abs-zero", "abs-negative",
        "logabs-one", "logabs-exp"])
def test_sci_dep06_real_mixed_oracle(lhs, rhs, roots, domain):
    x = sympy.Symbol("x")
    a, b = sympy.sympify(lhs(x)), sympy.sympify(rhs(x))
    for eq in (sympy.Eq(a, b, evaluate=False), sympy.Eq(b, a, evaluate=False)):
        result = solve_service._real_mixed_result(eq, x, ["witness"])
        assert result is not None
        assert result.variable == x
        assert result.input_eq == eq
        assert result.warnings == ["witness"]
        assert result.has_detailed_steps is True
        assert result.result_type.value == ("equation_solutions" if roots else "contradiction")
        assert len(result.solutions) == len(roots)
        assert all(not sol.is_complex for sol in result.solutions)
        for sol, root in zip(result.solutions, roots):
            assert sympy.simplify(sympy.sympify(sol.text)-root) == 0
        assert [c.text for c in result.domain_conditions] == ([domain] if domain else [])
        assert len(result.steps) == 1
        assert result.steps[0].rule == "RealMixedEquation"
        assert result.steps[0].latex_before == sympy.latex(eq)
        assert result.steps[0].latex_after == result.result_latex


@pytest.mark.parametrize("equation,expected", [
    ("ln(sin(x))=0, x in [0,2*pi]", [sympy.pi/2]),
    ("0=ln(sin(x)), x in (pi/2,2*pi]", []),
    ("exp(sin(x))=1, x in [0,2*pi]", [0,sympy.pi,2*sympy.pi]),
    ("1=exp(sin(x)), x in (0,2*pi)", [sympy.pi]),
    ("exp(sin(x))=1, x in [0,2*pi)", [0,sympy.pi]),
    ("exp(sin(x))=1, x in (0,2*pi]", [sympy.pi,2*sympy.pi]),
    ("ln(tan(x))=0, x in [0,2*pi]", [sympy.pi/4,5*sympy.pi/4]),
    ("sin(ln(x))=0, x in [1,exp(2*pi)]", [1,sympy.exp(sympy.pi),sympy.exp(2*sympy.pi)]),
    ("0=sin(ln(x)), x in (1,exp(2*pi))", [sympy.exp(sympy.pi)]),
], ids=["logsin", "logsin-open", "exp-closed", "exp-open",
        "exp-right-open", "exp-left-open", "logtan", "logmap-closed", "logmap-open"])
def test_sci_dep06_mixed_interval_oracle(equation, expected):
    result = solve_service._bounded_mixed_interval_result(equation, "x", "rad")
    assert result is not None
    assert result.variable == sympy.Symbol("x")
    assert result.result_type.value == ("equation_solutions" if expected else "contradiction")
    assert len(result.solutions) == len(expected)
    assert all(not sol.is_complex for sol in result.solutions)
    for sol, root in zip(result.solutions, expected):
        assert sympy.simplify(sympy.sympify(sol.text)-root) == 0
    assert len(result.domain_conditions) == 1
    assert result.domain_conditions[0].variable == "x"
    assert result.has_detailed_steps is True
    assert len(result.steps) == 1
    assert result.steps[0].rule == "RealMixedInterval"
    assert result.steps[0].latex_after == result.result_latex


@pytest.mark.parametrize("equation,variable,angle", [
    ("exp(sin(x))=1, x in [2*pi,0]", "x", "rad"),
    ("exp(sin(x))=1, x in [0,2*pi]", "y", "rad"),
    ("exp(sin(x))=1, x in [0,2*pi]", "x", "deg"),
    ("exp(sin(x))=1, x in [0,pi/0]", "x", "rad"),
])
def test_sci_dep06_mixed_interval_invalid(equation, variable, angle):
    with pytest.raises(solve_service.parsing.ParseSecurityError):
        solve_service._bounded_mixed_interval_result(equation, variable, angle)


# SCI-DEP-08: independent monotonicity/inversion witnesses for the six
# transcendental branches not exercised by the earlier mixed-oracle table.
# Scope: the existing bounded real helper, not a general solver contract.
@pytest.mark.parametrize("family,parameter,name", [
    ("fixed-cos", None, "t"),
    ("exp-difference", sympy.Rational(3, 2), "x"),
    ("exp-difference", sympy.Rational(-3, 2), "y"),
    ("exp-difference", 0, "t"),
    ("exp-difference", 100, "x"),
    ("exp-difference", -100, "y"),
    ("log-cosh", sympy.Rational(5, 3), "x"),
    ("log-cosh", 1, "y"),
    ("log-cosh", sympy.Rational(1, 2), "t"),
    ("log-cosh", 100, "x"),
    ("atan-exp", None, "y"),
    ("sqrt-log", None, "t"),
    ("square-exp", None, "x"),
])
def test_sci_dep08_transcendental_real_branches(family, parameter, name):
    import math
    v = sympy.Symbol(name)
    domain = []
    if family == "fixed-cos":
        a, b = v, sympy.cos(v)
        # cos maps [-1,1] into itself and x-cos(x) is strictly increasing.
        expected = [0.7390851332151607]
        residual = lambda r: r-math.cos(r)
    elif family == "exp-difference":
        a, b = sympy.exp(v)-sympy.exp(-v), sympy.sympify(parameter)
        # 2*sinh is strictly increasing and onto R; inverse is independent
        # of the solver's positive-quadratic/log construction.
        expected = [math.asinh(float(b)/2)]
        residual = lambda r: 2*math.sinh(r)-float(b)
    elif family == "log-cosh":
        a, b = sympy.log(sympy.cosh(v)), sympy.log(parameter)
        # cosh is even, strictly increasing for nonnegative input, min 1.
        p = float(parameter)
        expected = [] if p < 1 else [0.0] if p == 1 else [-math.acosh(p), math.acosh(p)]
        residual = lambda r: math.cosh(r)-p
    elif family == "atan-exp":
        a, b = sympy.atan(sympy.exp(v)), sympy.pi/4
        expected = [0.0]  # both compositions are strictly increasing
        residual = lambda r: math.atan(math.exp(r))-math.pi/4
    elif family == "sqrt-log":
        a, b = sympy.sqrt(v), sympy.log(v)
        # On x>0, sqrt(x)-ln(x) has its global minimum 2-ln(4)>0.
        assert 2-math.log(4) > 0
        expected, domain = [], [f"{name}>0"]
        residual = lambda r: math.sqrt(r)-math.log(r)
    else:
        a, b = v**2, sympy.exp(v)
        # Negative half-line strictly decreasing; positive half-line has
        # x-2*ln(x) >= 2-2*ln(2)>0. Independent numeric bracket, no Lambert W.
        assert 2-2*math.log(2) > 0
        residual = lambda r: r*r-math.exp(r)
        lo, hi = -1.0, 0.0
        assert residual(lo) > 0 > residual(hi)
        for _ in range(53):
            mid = (lo+hi)/2
            if residual(mid) > 0:
                lo = mid
            else:
                hi = mid
        expected = [(lo+hi)/2]
    for eq in (sympy.Eq(a, b, evaluate=False), sympy.Eq(b, a, evaluate=False)):
        result = solve_service._real_mixed_result(eq, v, ["witness"])
        assert result is not None
        assert result.input_eq == eq and result.variable == v
        assert result.warnings == ["witness"] and result.has_detailed_steps is True
        assert result.result_type.value == ("equation_solutions" if expected else "contradiction")
        assert len(result.solutions) == len(expected)
        assert [c.text for c in result.domain_conditions] == domain
        for solution, target in zip(result.solutions, expected):
            root = float(sympy.sympify(solution.text))
            assert not solution.is_complex
            assert math.isclose(root, target, rel_tol=1e-12, abs_tol=1e-12)
            assert abs(residual(root)) < 1e-10
        assert len(result.steps) == 1
        step = result.steps[0]
        assert step.index == 0 and step.rule == "RealMixedEquation"
        assert step.latex_before == sympy.latex(eq)
        assert step.latex_after == result.result_latex


@pytest.mark.parametrize("family", ["shifted-cos", "exp-outside", "cosh-outside",
    "atan-other", "foreign-variable", "logabs-outside"])
def test_sci_dep08_real_mixed_scope_negatives(family):
    x, y = sympy.symbols("x y")
    cases = {
        "shifted-cos": (x, sympy.cos(x)+1),
        "exp-outside": (sympy.exp(x)-sympy.exp(-x), 101),
        "cosh-outside": (sympy.log(sympy.cosh(x)), sympy.log(101)),
        "atan-other": (sympy.atan(sympy.exp(x)), sympy.pi/6),
        "foreign-variable": (x, sympy.cos(y)),
        "logabs-outside": (sympy.log(sympy.Abs(x)), 21),
    }
    a, b = cases[family]
    for eq in (sympy.Eq(a, b, evaluate=False), sympy.Eq(b, a, evaluate=False)):
        assert solve_service._real_mixed_result(eq, x, []) is None



# SCI-DEP-08: completeness and boundary witnesses for the residual bounded
# interval family. Expected roots are derived from periodic families and
# the stated interval, not from solveset or a solver snapshot.
@pytest.mark.parametrize("source,name,suffix,lo,hi,left_open,right_open,expected", [
    ("sqrt(sin(x))=1/2", "x", "[-2*pi,2*pi]", -2*sympy.pi, 2*sympy.pi, False, False,
     [sympy.asin(sympy.Rational(1,4))-2*sympy.pi, -sympy.pi-sympy.asin(sympy.Rational(1,4)), sympy.asin(sympy.Rational(1,4)), sympy.pi-sympy.asin(sympy.Rational(1,4))]),
    ("1/2=sqrt(sin(x))", "x", "[-pi,0]", -sympy.pi, 0, False, False, []),
    ("4^(sin(x)^2)+4^(cos(x)^2)=5", "x", "[-pi,pi)", -sympy.pi, sympy.pi, False, True,
     [k*sympy.pi/2 for k in range(-2,2)]),
    ("5=4^(sin(x)^2)+4^(cos(x)^2)", "x", "(0,pi/2)", 0, sympy.pi/2, True, True, []),
    ("sqrt(cos(x))=cos(x)", "x", "[-pi,2*pi]", -sympy.pi, 2*sympy.pi, False, False,
     [-sympy.pi/2, 0, sympy.pi/2, 3*sympy.pi/2, 2*sympy.pi]),
    ("cos(x)=sqrt(cos(x))", "x", "(0,pi/2]", 0, sympy.pi/2, True, False, [sympy.pi/2]),
    ("exp(sin(x))=1", "x", "[pi,pi]", sympy.pi, sympy.pi, False, False, [sympy.pi]),
    ("exp(sin(x))=1", "x", "[pi,pi)", sympy.pi, sympy.pi, False, True, []),
    ("ln(tan(x))=0", "x", "[-3*pi/4,pi/4)", -3*sympy.pi/4, sympy.pi/4, False, True, [-3*sympy.pi/4]),
    ("sin(ln(x))=0", "x", "[exp(-2*pi),exp(2*pi)]", sympy.exp(-2*sympy.pi), sympy.exp(2*sympy.pi), False, False,
     [sympy.exp(k*sympy.pi) for k in range(-2,3)]),
    ("0=sin(ln(x))", "x", "(exp(-1*pi),1]", sympy.exp(-sympy.pi), 1, True, False, [1]),
    ("exp(sin(y))=1", "y", "[-1,1]", -1, 1, False, False, [0]),
    ("ln(sin(x))=0", "x", "[+pi/99,16*pi]", sympy.pi/99, 16*sympy.pi, False, False,
     [(4*k+1)*sympy.pi/2 for k in range(8)]),
])
def test_sci_dep08_interval_completeness(source,name,suffix,lo,hi,left_open,right_open,expected):
    interval = sympy.Interval(lo, hi, left_open=left_open, right_open=right_open)
    # An explicit hint and an inferred hint must identify the same variable.
    for hint in (None,name):
        result = solve_service._bounded_mixed_interval_result(f"{source}, {name} in {suffix}", hint, "rad")
        assert result is not None
        assert result.variable == sympy.Symbol(name)
        assert result.result_type.value == ("equation_solutions" if expected else "contradiction")
        assert len(result.solutions) == len(expected)
        for solution, root in zip(result.solutions, expected):
            value = sympy.sympify(solution.text)
            assert not solution.is_complex and sympy.simplify(value-root) == 0
            assert interval.contains(value) is sympy.S.true
        assert len(result.domain_conditions) == 1
        domain = result.domain_conditions[0]
        assert domain.variable == name and domain.text == f"{name} in {interval}"
        assert domain.latex == sympy.latex(sympy.Symbol(name))+r"\in"+sympy.latex(interval)
        assert result.has_detailed_steps is True and result.warnings == []
        assert len(result.steps) == 1
        step = result.steps[0]
        assert step.index == 0 and step.rule == "RealMixedInterval"
        assert step.latex_before == sympy.latex(result.input_eq)
        assert step.latex_after == result.result_latex


@pytest.mark.parametrize("equation,exception", [
    ("exp(sin(z))=1, z in [0,pi]", "security"),
    ("exp(sin(y))=1, x in [0,pi]", "security"),
    ("exp(sin(x)), x in [0,pi]", "security"),
    ("exp(sin(x))=1, x in [0,17*pi]", "security"),
    ("sin(ln(x))=0, x in [1,exp(5*pi)]", "security"),
    ("exp(sin(x))=1, x in [0,pi/100]", "security"),
    ("sin(ln(x))=0, x in [0,1]", "unsupported"),
    ("exp(sin(x))=1, x in [-99,99]", "unsupported"),
    ("exp(sin(x))=2, x in [0,pi]", "unsupported"),
])
def test_sci_dep08_interval_rejects_outside_scope(equation,exception):
    expected = solve_service.parsing.ParseSecurityError if exception == "security" else NotImplementedError
    with pytest.raises(expected):
        solve_service._bounded_mixed_interval_result(equation,None,"rad")


def test_sci_dep08_interval_no_suffix_does_not_intercept():
    assert solve_service._bounded_mixed_interval_result("exp(sin(x))=1","x","rad") is None


@pytest.mark.parametrize("kind", ["nonfinite", "outside", "outside_log_map"])
def test_sci_dep08_interval_inconclusive_solver_fails_closed(monkeypatch,kind):
    # Fault injection into the existing symbolic dependency, not a claim
    # that these are normal SymPy outputs. Never silently discard bad roots.
    x = sympy.Symbol("x")
    if kind == "nonfinite":
        raw = sympy.ImageSet(sympy.Lambda(x,x*sympy.pi),sympy.S.Integers)
        # A broken guard must fail immediately, not enumerate an infinite
        # set until Mutmut's timeout. Preserve the native nonfinite type.
        def forbidden_iteration(_):
            raise AssertionError("nonfinite set must be rejected before enumeration")
        monkeypatch.setattr(type(raw),"__iter__",forbidden_iteration)
        equation = "exp(sin(x))=1, x in [0,pi]"
    elif kind == "outside":
        raw = sympy.FiniteSet(2*sympy.pi)
        equation = "exp(sin(x))=1, x in [0,pi]"
    else:
        raw = sympy.FiniteSet(-sympy.pi)
        equation = "sin(ln(x))=0, x in [1,exp(1*pi)]"
    monkeypatch.setattr(sympy,"solveset",lambda *args,**kwargs:raw)
    with pytest.raises(NotImplementedError):
        solve_service._bounded_mixed_interval_result(equation,"x","rad")


# SCI-DEP-06: the exact S19 mutant 16 changes continue to break while
# scanning Pow atoms. Atom traversal is unordered: a constant radical must
# not prevent discovery of a variable radical. Exercise both orderings of
# the same native atom set without changing the mathematical expression.
@pytest.mark.parametrize("name,n,sign", [("x",2,1),("y",3,1),("x",2,-1)])
@pytest.mark.parametrize("constant_first", [True,False])
def test_sci_dep06_radical_scan_order(monkeypatch,name,n,sign,constant_first):
    v = sympy.Symbol(name)
    eq = sympy.Eq(sympy.sqrt(v),sign*sympy.sqrt(n),evaluate=False)
    difference = eq.lhs-eq.rhs
    original_atoms = sympy.Basic.atoms
    powers = original_atoms(difference,sympy.Pow)
    assert len(powers) == 2
    assert sum(v in p.base.free_symbols for p in powers) == 1
    ordered = sorted(powers,key=lambda p:(v in p.base.free_symbols) == constant_first)
    assert (v not in ordered[0].base.free_symbols) is constant_first
    visited = []

    def atoms(expr,*types):
        if expr == difference and types == (sympy.Pow,):
            visited.append(True)
            return tuple(ordered)
        return original_atoms(expr,*types)

    monkeypatch.setattr(sympy.Basic,"atoms",atoms)
    result = solve_service._radical_cases_result(eq,v,["witness"])
    assert visited, "must exercise native radical scan"
    assert result is not None
    assert result.input_eq == eq and result.variable == v
    assert result.result_type.value == "equation_solutions"
    assert result.warnings == ["witness"]
    expected = [sympy.Integer(n)] if sign == 1 else []
    assert [sympy.sympify(s.text) for s in result.solutions] == expected
    assert all(not s.is_complex for s in result.solutions)
    assert result.steps[0].rule == "RadicalCandidates"


# S19 mutant 17 changes the separate integer-exponent continue into break.
# The same mathematical expression must retain both roots under either
# traversal order; integer powers are not candidate radicals.
@pytest.mark.parametrize("name", ["x","y"])
@pytest.mark.parametrize("integer_first", [True,False])
def test_sci_dep06_integer_power_does_not_interrupt_radical_scan(monkeypatch,name,integer_first):
    v = sympy.Symbol(name)
    eq = sympy.Eq(sympy.sqrt(v),v**2,evaluate=False)
    difference = eq.lhs-eq.rhs
    original_atoms = sympy.Basic.atoms
    powers = original_atoms(difference,sympy.Pow)
    assert len(powers) == 2
    assert sum(bool(p.exp.is_Integer) for p in powers) == 1
    ordered = sorted(powers,key=lambda p:bool(p.exp.is_Integer)!=integer_first)
    assert bool(ordered[0].exp.is_Integer) is integer_first
    visited = []

    def atoms(expr,*types):
        if expr == difference and types == (sympy.Pow,):
            visited.append(True)
            return tuple(ordered)
        return original_atoms(expr,*types)

    monkeypatch.setattr(sympy.Basic,"atoms",atoms)
    result = solve_service._radical_cases_result(eq,v,["witness"])
    assert visited
    assert result is not None
    assert result.input_eq == eq and result.variable == v
    assert result.result_type.value == "equation_solutions"
    assert result.warnings == ["witness"]
    assert [sympy.sympify(s.text) for s in result.solutions] == [0,1]
    assert all(not s.is_complex for s in result.solutions)
