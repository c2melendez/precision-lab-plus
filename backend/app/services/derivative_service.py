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


def _rational_affine_coefficients(node, variable):
    """Extract ax+b from the original unevaluated tree without erasing holes.

    Only rational constants, sums, products by constants, and reciprocals
    of nonzero rational constants are supported. Do not cancel variable
    denominators or simplify nonlinear terms into apparently affine ones.
    """
    if node == variable:
        return sympy.S.One, sympy.S.Zero
    if isinstance(node, sympy.Rational):
        return sympy.S.Zero, node
    if node.func == sympy.Add:
        parts = [_rational_affine_coefficients(term, variable) for term in node.args]
        if any(part is None for part in parts):
            return None
        return tuple(sum((part[i] for part in parts), sympy.S.Zero) for i in (0, 1))
    if node.func == sympy.Mul:
        scale, affine = sympy.S.One, None
        for factor in node.args:
            part = _rational_affine_coefficients(factor, variable)
            if part is None:
                return None
            if factor.has(variable):
                if affine is not None:
                    return None
                affine = part
            else:
                scale *= part[1]
        return (sympy.S.Zero, scale) if affine is None else (scale*affine[0], scale*affine[1])
    if node.func == sympy.Pow and node.exp == -1 and not node.base.has(variable):
        part = _rational_affine_coefficients(node.base, variable)
        if part is not None and part[1] != 0:
            return sympy.S.Zero, 1/part[1]
    return None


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
        coefficients = _rational_affine_coefficients(input_expr.args[0].args[0], var_symbol)
        if coefficients is not None:
            slope, intercept = coefficients
            if slope != 0:
                affine = (slope * var_symbol + intercept, slope)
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
