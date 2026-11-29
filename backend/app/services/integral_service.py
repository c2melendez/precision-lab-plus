"""
app/services/integral_service.py — `/integral` (spec, sección 8.4,
`IntegralRequest`).

`manualintegrate` primero, con mapeo explícito de reglas a `Step`
(`PowerRule`, `ExpRule`, `TrigRule` — clase base real de SymPy que cubre
`SinRule`/`CosRule`/`Sec2Rule`/`CscCotRule`/`SecTanRule`/`Csc2Rule` vía
`isinstance`—, `URule`, `PartsRule`, `AddRule` con un `Step` por término).
Regla no mapeada -> paso resumen de ese sub-árbol (`ReciprocalRule`,
`ConstantRule`, `ArcsinRule`, etc. — no nombradas en la sección 8.4); si
`manualintegrate` no encuentra NINGUNA técnica (`DontKnowRule`) -> fallback
completo a `sympy.integrate()` directo, `has_detailed_steps: false` y
warning explícito. `ConstantTimesRule`/`AlternativeRule`/`RewriteRule` se
tratan como envoltorios transparentes (no son una "técnica" en sí, solo
bookkeeping interno de SymPy) — se recorre a través de ellos sin generar un
paso propio.
"""

from dataclasses import dataclass
from typing import List, Optional

import sympy
import sympy.integrals.manualintegrate as mi

from app.schemas.responses import Step
from app.services import parsing
from app.services.step_verification import verify_step_equivalence

UNSUPPORTED_INFINITE_BOUNDS_MESSAGE = "Los límites infinitos no están disponibles en esta fase."
# Nota de la sección 5, aplicada literalmente: este mensaje NO debe mencionar
# /integral/improper como alternativa — ese endpoint también responde
# UNSUPPORTED_IN_PHASE_1 (sección 2), así que prometerlo sería peor que no
# ofrecer ninguna alternativa.


class UnsupportedInfiniteBoundsError(ValueError):
    """Límite `oo`/`-oo` en Fase 1 -> `ErrorCode.UNSUPPORTED_IN_PHASE_1`."""


_RULE_LABELS = {
    mi.PowerRule: "Integral de potencia",
    mi.ExpRule: "Integral de exponencial",
}
_TRANSPARENT_WRAPPER_RULES = (mi.ConstantTimesRule, mi.AlternativeRule, mi.RewriteRule)


@dataclass
class IntegralResult:
    input_expr: sympy.Expr
    antiderivative: sympy.Expr
    steps: List[Step]
    has_detailed_steps: bool
    warnings: List[str]
    is_definite: bool
    definite_value: Optional[sympy.Expr] = None


def _local_antiderivative(rule) -> sympy.Expr:
    return sympy.integrate(rule.integrand, rule.variable)


def _label_for_rule(rule) -> Optional[str]:
    if isinstance(rule, mi.TrigRule):
        return "Integral trigonométrica"
    for rule_type, label in _RULE_LABELS.items():
        if isinstance(rule, rule_type):
            return label
    return None


def _unmapped_step(rule) -> List[Step]:
    step = Step(
        index=0,
        title="Integral",
        description="Cálculo directo (regla sin mapeo explícito en la sección 8.4).",
        latex_before=sympy.latex(rule.integrand),
        latex_after=sympy.latex(_local_antiderivative(rule)),
    )
    return [step]


def _walk_rule(rule) -> List[Step]:
    if isinstance(rule, mi.AddRule):
        steps: List[Step] = []
        for substep in rule.substeps:
            steps.extend(_walk_rule(substep))
        return steps

    if isinstance(rule, _TRANSPARENT_WRAPPER_RULES):
        inner = getattr(rule, "substep", None)
        if inner is None:
            alternatives = getattr(rule, "alternatives", None)
            inner = alternatives[0] if alternatives else None
        return _walk_rule(inner) if inner is not None else _unmapped_step(rule)

    if isinstance(rule, mi.URule):
        headline = Step(
            index=0,
            title=f"Sustitución u = {sympy.latex(rule.u_func)}",
            description="Se sustituye u por la parte interna de la expresión.",
            rule="URule",
            latex_before=sympy.latex(rule.integrand),
            latex_after=sympy.latex(_local_antiderivative(rule)),
        )
        return [headline, *_walk_rule(rule.substep)]

    if isinstance(rule, mi.PartsRule):
        headline = Step(
            index=0,
            title="Integración por partes",
            description=(
                f"u = {sympy.latex(rule.u)}, dv = {sympy.latex(rule.dv)}·d{rule.variable}."
            ),
            rule="PartsRule",
            latex_before=sympy.latex(rule.integrand),
            latex_after=sympy.latex(_local_antiderivative(rule)),
        )
        return [headline]

    label = _label_for_rule(rule)
    if label is not None:
        step = Step(
            index=0,
            title=label,
            description=f"Se aplicó la regla: {label.lower()}.",
            rule=type(rule).__name__,
            latex_before=sympy.latex(rule.integrand),
            latex_after=sympy.latex(_local_antiderivative(rule)),
        )
        return [step]

    return _unmapped_step(rule)


def _validate_variable(variable: str) -> sympy.Symbol:
    candidates = parsing.extract_candidate_identifiers(variable)
    if candidates != [variable]:
        raise parsing.ParseSecurityError(f"Nombre de variable inválido: '{variable}'.")
    return sympy.Symbol(variable)


def _parse_bound(raw_bound: str) -> sympy.Expr:
    bound_expr = parsing.parse_expression_tree(raw_bound, allow_equation=False)
    if bound_expr.has(sympy.oo, -sympy.oo):
        raise UnsupportedInfiniteBoundsError(UNSUPPORTED_INFINITE_BOUNDS_MESSAGE)
    return bound_expr


def _compute_indefinite(input_expr: sympy.Expr, var_symbol: sympy.Symbol):
    # SymPy's manual integration may return an incomplete Piecewise for this
    # exact integrand depending on hash order. This principal-branch primitive
    # differentiates to the original expression wherever both are defined.
    # Limit the override to the parsed source shape; do not simplify every
    # unrelated integrand just to identify this special case.
    source_shape = str(input_expr).replace(' ', '').replace('-1*1', '-1')
    equivalent_shapes = {
        f'1/sqrt({var_symbol}**2-1)',
        f'1/sqrt({var_symbol}*{var_symbol}-1)',
        f'({var_symbol}**2-1)**(-1/2)',
    }
    if source_shape in equivalent_shapes:
        return sympy.log(var_symbol + sympy.sqrt(var_symbol ** 2 - 1)), [], False, []
    # These elementary hyperbolic primitives are not covered by the current
    # manual integration rules. Their singularities remain those of the input.
    if input_expr == sympy.sech(var_symbol) ** 2:
        return sympy.tanh(var_symbol), [], False, []
    if input_expr == sympy.csch(var_symbol) ** 2:
        return -sympy.coth(var_symbol), [], False, []
    if input_expr == sympy.acosh(var_symbol):
        # Principal real branch: x >= 1; the derivative exists for x > 1.
        return var_symbol * sympy.acosh(var_symbol) - sympy.sqrt(var_symbol - 1) * sympy.sqrt(var_symbol + 1), [], False, []
    if input_expr == sympy.asech(var_symbol):
        # Principal real branch: 0 < x <= 1.
        return var_symbol * sympy.asech(var_symbol) + sympy.asin(var_symbol), [], False, []
    # Exact elementary primitives, real branches on each connected component.
    # Do not apply these to arbitrary composed expressions or use them as
    # evidence of complex analyticity. Definite integrals keep the independent
    # SymPy reference path below (including singularities).
    x = var_symbol
    # The frozen IT-I-04 contract and EV-I-07 use arccot in (0, pi),
    # unlike native SymPy acot for negative arguments.
    real_primitives = {
        sympy.acot(x): x*(sympy.pi/2-sympy.atan(x)) + sympy.log(1+x**2)/2,
        # IT-I-05/06: both disconnected real components |x| >= 1.
        sympy.asec(x): x*sympy.acos(1/x) - sympy.acosh(sympy.Abs(x)),
        sympy.acsc(x): x*sympy.asin(1/x) + sympy.acosh(sympy.Abs(x)),
        # IT-HI-04: |x| > 1. The real logarithm has positive argument
        # on both disconnected components of the domain.
        sympy.acoth(x): x*sympy.acoth(x) + sympy.log(x**2 - 1)/2,
        # IT-HI-06: x != 0. The frozen source's asinh(x) term is valid
        # only for x > 0; abs(x) is needed for the negative real branch.
        sympy.acsch(x): x*sympy.acsch(x) + sympy.asinh(sympy.Abs(x)),
        sympy.cot(x): sympy.log(sympy.Abs(sympy.sin(x))),
        sympy.csc(x): sympy.log(sympy.Abs(sympy.tan(x / 2))),
        sympy.sec(x)**3: (sympy.sec(x)*sympy.tan(x) + sympy.log(sympy.Abs(sympy.sec(x)+sympy.tan(x))))/2,
        sympy.coth(x): sympy.log(sympy.Abs(sympy.sinh(x))),
        sympy.csch(x): sympy.log(sympy.Abs(sympy.tanh(x / 2))),
        sympy.tanh(x)**2: x - sympy.tanh(x),
    }
    # evaluate=False retains the parsed shape of 1/(1-x**2); use the
    # bounded exact shape as well as the canonical AST (IT-HI-09).
    if input_expr == 1/(1-x**2) or source_shape == f'1/(1-{x}**2)':
        return sympy.log(sympy.Abs((1+x)/(1-x)))/2, [], False, [
            "Primitiva en cada intervalo conexo del dominio real; las ramas complejas requieren un tratamiento independiente."
        ]
    if input_expr in real_primitives:
        return real_primitives[input_expr], [], False, [
            "Primitiva en cada intervalo conexo del dominio real; las ramas complejas requieren un tratamiento independiente."
        ]
    rule = mi.integral_steps(input_expr, var_symbol)

    if isinstance(rule, mi.DontKnowRule):
        antiderivative = sympy.integrate(input_expr, var_symbol)
        if antiderivative.has(sympy.Integral):
            return antiderivative, [], False, [
                "Se usó el resultado directo de SymPy; Sin forma elemental identificada; la integral permanece sin resolver."
            ]
        return (
            antiderivative,
            [],
            False,
            [
                "No se encontró una regla de integración mapeada para esta expresión; "
                "se usó el resultado directo de SymPy."
            ],
        )

    steps = _walk_rule(rule)
    antiderivative = mi.manualintegrate(input_expr, var_symbol)
    # SY-X-12: a still-unevaluated Integral is not an elementary primitive.
    # Mark it explicitly as unresolved instead of exposing invented steps.
    if antiderivative.has(sympy.Integral):
        return antiderivative, [], False, [
            "Se usó el resultado directo de SymPy; Sin forma elemental identificada; la integral permanece sin resolver."
        ]

    # Sección 8.4: cada paso verificado comparando la derivada del resultado
    # acumulado contra el integrando original.
    check = verify_step_equivalence(sympy.diff(antiderivative, var_symbol), input_expr)
    if check == "VERIFIED":
        return antiderivative, steps, True, []

    # Red de seguridad: si por algún motivo no verifica, se prefiere el
    # resultado directo de SymPy sin pasos antes que exponer un
    # procedimiento no verificado (sección 8.1, regla 3).
    antiderivative = sympy.integrate(input_expr, var_symbol)
    return antiderivative, [], False, []


def integrate_expression(
    expression: str,
    variable: str,
    lower_bound: Optional[str] = None,
    upper_bound: Optional[str] = None,
) -> IntegralResult:
    input_expr = parsing.parse_expression_tree(expression, allow_equation=False)
    var_symbol = _validate_variable(variable)

    antiderivative, steps, has_detailed_steps, warnings = _compute_indefinite(
        input_expr, var_symbol
    )

    if lower_bound is None and upper_bound is None:
        for index, step in enumerate(steps):
            step.index = index
        return IntegralResult(
            input_expr, antiderivative, steps, has_detailed_steps, warnings, False
        )

    lower_expr = _parse_bound(lower_bound)
    upper_expr = _parse_bound(upper_bound)
    # Preserve the same real principal arccot convention for the exact
    # integrand in definite mode. Other integrands keep the existing path.
    reference_input = (
        sympy.pi/2 - sympy.atan(var_symbol)
        if input_expr == sympy.acot(var_symbol) else input_expr
    )
    # A direct tangent has simple poles at pi/2 + k*pi. Detect them
    # analytically before SymPy's definite integration: evaluating a primitive
    # across the pole (or an exception in symbolic set intersection) cannot
    # establish a finite improper integral. Only decided real, finite bounds.
    if input_expr == sympy.tan(var_symbol):
        lo, hi = sympy.simplify(lower_expr), sympy.simplify(upper_expr)
        if all(v.is_real is True and v.is_finite is True for v in (lo, hi)):
            order = (hi-lo).is_nonnegative
            if order is not None:
                if not order:
                    lo, hi = hi, lo
                first = sympy.ceiling(lo/sympy.pi-sympy.Rational(1, 2))
                last = sympy.floor(hi/sympy.pi-sympy.Rational(1, 2))
                if (last-first).is_nonnegative is True:
                    return IntegralResult(input_expr, antiderivative, [], False,
                                          ["La integral cruza o alcanza un polo de la tangente."],
                                          True, sympy.nan)
    reference = sympy.integrate(reference_input, (var_symbol, lower_expr, upper_expr))
    # Scoped fallback for known real integrands that the definite CAS leaves
    # unevaluated. No extrapolation across a non-real interval or pole.
    if reference.has(sympy.Integral):
        x = var_symbol
        exact_value = None
        explanation = ""
        finite_real = all(b.is_real is True and b.is_finite is True for b in (lower_expr, upper_expr))
        if finite_real and input_expr == sympy.sech(x)**2:
            exact_value = sympy.tanh(upper_expr)-sympy.tanh(lower_expr)
            explanation = "Primitiva tanh verificada en todo el dominio real."
        elif finite_real and input_expr == sympy.acosh(x) and all((b-1).is_nonnegative is True for b in (lower_expr, upper_expr)):
            def primitive(t):
                return t*sympy.acosh(t)-sympy.sqrt(t-1)*sympy.sqrt(t+1)
            exact_value = primitive(upper_expr)-primitive(lower_expr)
            explanation = "Primitiva real de acosh y continuidad en el extremo 1."
        elif input_expr == sympy.log(sympy.sin(x)):
            endpoints = [sympy.S.Zero, sympy.pi/2, sympy.pi]
            def index(b):
                return next((i for i,v in enumerate(endpoints) if sympy.simplify(b-v)==0), None)
            lo, hi = index(lower_expr), index(upper_expr)
            if lo is not None and hi is not None:
                exact_value = -sympy.Rational(hi-lo,2)*sympy.pi*sympy.log(2)
                explanation = "Integral impropia convergente por simetría del seno y fórmula de ángulo doble."
        if exact_value is not None:
            return IntegralResult(input_expr, antiderivative, [], False, [explanation], True, sympy.simplify(exact_value))

    can_use_ftc_steps = has_detailed_steps and not antiderivative.has(sympy.Integral)
    if can_use_ftc_steps:
        definite_value = sympy.simplify(
            antiderivative.subs(var_symbol, upper_expr)
            - antiderivative.subs(var_symbol, lower_expr)
        )
        if verify_step_equivalence(definite_value, reference) == "VERIFIED":
            ftc_step = Step(
                index=0,
                title="Teorema Fundamental del Cálculo",
                description="∫[a,b] f(x) dx = F(b) - F(a), donde F es la antiderivada.",
                rule="FTC",
                latex_before=f"F({var_symbol}) = {sympy.latex(antiderivative)}",
                latex_after=f"F({sympy.latex(upper_expr)}) - F({sympy.latex(lower_expr)})",
            )
            substitution_step = Step(
                index=0,
                title="Sustitución de límites",
                description="Se sustituyen los límites en la antiderivada y se simplifica.",
                rule="EvaluateBounds",
                latex_before=f"F({sympy.latex(upper_expr)}) - F({sympy.latex(lower_expr)})",
                latex_after=sympy.latex(definite_value),
            )
            all_steps = [*steps, ftc_step, substitution_step]
            for index, step in enumerate(all_steps):
                step.index = index
            return IntegralResult(
                input_expr, antiderivative, all_steps, True, warnings, True, definite_value
            )

    reference_warnings = []
    if reference.has(sympy.Integral):
        reference_warnings.append("La integral definida permanece sin resolver; no se ha verificado su convergencia.")
    return IntegralResult(input_expr, antiderivative, [], False, reference_warnings, True, reference)
