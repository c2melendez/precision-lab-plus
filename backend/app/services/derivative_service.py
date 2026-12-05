"""
app/services/derivative_service.py — `/derivative` (spec, sección 8.3,
`DerivativeRequest`).
"""

from dataclasses import dataclass
from typing import List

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


def compute_derivative(expression: str, variable: str, order: int) -> DerivativeResult:
    input_expr = parsing.parse_expression_tree(expression, allow_equation=False)

    # La variable de derivación pasa por la misma validación de
    # identificador que cualquier variable de la expresión (sección 7,
    # etapa 5) — reutilizamos extract_candidate_identifiers, igual que ya
    # se hace para los nombres de `substitutions` en evaluate_service.
    candidates = parsing.extract_candidate_identifiers(variable)
    if candidates != [variable]:
        raise parsing.ParseSecurityError(f"Nombre de variable inválido: '{variable}'.")

    var_symbol = sympy.Symbol(variable)
    result_expr, steps, has_detailed_steps, warnings = engine.compute(input_expr, var_symbol, order)

    return DerivativeResult(
        input_expr=input_expr,
        result_expr=result_expr,
        steps=steps,
        has_detailed_steps=has_detailed_steps,
        warnings=warnings,
    )



class RealDerivativeDomainError(ValueError):
    """The requested point or derivative is outside the real finite domain."""


def compute_real_derivative_at(expression: str, variable: str, order: int, point: str) -> sympy.Expr:
    """Internal real-point evaluation; no change to the existing HTTP schema.

    Require real finite values of the original expression and the derivative.
    This is a pointwise domain check, not a proof of differentiability for
    arbitrary piecewise or nonsmooth functions.
    """
    result = compute_derivative(expression, variable, order)
    symbol = sympy.Symbol(variable)
    value = parsing.parse_expression_tree(point, allow_equation=False)
    if value.free_symbols or value.is_real is not True or value.is_finite is not True:
        raise RealDerivativeDomainError("El punto debe ser real, finito y numérico.")
    # For a direct real arcsec derivative, the endpoints +/-1 are not
    # differentiable, and the interior (-1,1) is outside the real domain.
    if result.input_expr == sympy.asec(symbol) and (abs(value) > 1) != sympy.true:
        raise RealDerivativeDomainError("La derivada de arcsec exige |x| > 1.")
    for expr in (result.input_expr, result.result_expr):
        at_point = sympy.simplify(expr.subs(symbol, value))
        if at_point.free_symbols or at_point.is_real is not True or at_point.is_finite is not True:
            raise RealDerivativeDomainError("La expresión o su derivada no es real finita en el punto.")
    return at_point
