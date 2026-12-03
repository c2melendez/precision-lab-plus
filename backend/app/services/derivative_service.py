"""
app/services/derivative_service.py — `/derivative` (spec, sección 8.3,
`DerivativeRequest`).
"""

from dataclasses import dataclass
from typing import List, Optional

import sympy

from app.schemas.responses import Step
from app.services import parsing
from app.services.derivative_engine import engine


@dataclass
class DerivativeResult:
    input_expr: sympy.Expr
    result_expr: sympy.Expr
    steps: List[Step]
    has_detailed_steps: bool
    warnings: List[str]


class RealDerivativeDomainError(ValueError):
    """The explicitly real derivative at a point is undefined."""


def compute_derivative(expression: str, variable: str, order: int, real_point: Optional[str] = None) -> DerivativeResult:
    input_expr = parsing.parse_expression_tree(expression, allow_equation=False)

    # La variable de derivación pasa por la misma validación de
    # identificador que cualquier variable de la expresión (sección 7,
    # etapa 5) — reutilizamos extract_candidate_identifiers, igual que ya
    # se hace para los nombres de `substitutions` en evaluate_service.
    candidates = parsing.extract_candidate_identifiers(variable)
    if candidates != [variable]:
        raise parsing.ParseSecurityError(f"Nombre de variable inválido: '{variable}'.")

    var_symbol = sympy.Symbol(variable)
    # A real logarithm of an absolute value is differentiable on each
    # connected component of its nonzero real domain. The unconstrained
    # complex-symbol CAS derivative otherwise introduces re/im derivatives.
    # Only first-order, real affine arguments with exact constant
    # coefficients are covered; this is not a holomorphic derivative.
    affine = None
    if order == 1 and input_expr.func == sympy.log and input_expr.args[0].func == sympy.Abs:
        arg = input_expr.args[0].args[0]
        slope = sympy.diff(arg, var_symbol)
        intercept = arg.subs(var_symbol, 0)
        if (slope.is_Rational and slope != 0 and intercept.is_Rational
                and sympy.expand(arg - (slope * var_symbol + intercept)) == 0):
            affine = (arg, slope)
    if affine is not None:
        arg, slope = affine
        result_expr = slope / arg
        steps, has_detailed_steps = [], False
        warnings = ["Derivada en el dominio real: argumento del valor absoluto distinto de cero; no es una derivada holomorfa."]
    else:
        result_expr, steps, has_detailed_steps, warnings = engine.compute(input_expr, var_symbol, order)

    if real_point is not None:
        point = parsing.parse_expression_tree(real_point, allow_equation=False)
        if point.free_symbols or point.is_real is not True or point.is_finite is not True:
            raise RealDerivativeDomainError("El punto debe ser real y finito.")
        original_value = input_expr.subs(var_symbol, point)
        evaluated = result_expr.subs(var_symbol, point)
        if any(value.is_real is not True or value.is_finite is not True for value in (original_value, evaluated)):
            raise RealDerivativeDomainError("La derivada no está definida en este punto del dominio real.")
        result_expr = sympy.simplify(evaluated)
        warnings = list(warnings) + ["Derivada evaluada en el punto real " + str(point) + "."]

    return DerivativeResult(
        input_expr=input_expr,
        result_expr=result_expr,
        steps=steps,
        has_detailed_steps=has_detailed_steps,
        warnings=warnings,
    )
