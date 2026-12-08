"""
app/services/evaluate_service.py — `/evaluate` (spec, secciones 3, 5, 6, 7).

`/evaluate`: sin variables libres sin sustituir -> numérico; con variables
libres sin sustituir -> simbólico (sección 6). `angle_unit` solo dentro de
argumentos de funciones trig DIRECTAS (`sin`,`cos`,`tan`,`sec`,`csc`,`cot`);
las inversas siempre en radianes (sección 3). `substitutions` deben parsear
a valores PURAMENTE numéricos (sin variables libres) — si no, `VALIDATION_ERROR`.

`/evaluate` no está en la lista de operaciones con procedimiento paso a paso
(sección 8, 8.2-8.6) — nunca genera `steps` detallados, siempre
`has_detailed_steps: false`.
"""

from dataclasses import dataclass
from math import isqrt
import re
from typing import Dict, Optional

import sympy
from sympy import cos, cot, csc, pi, sec, sin, tan

from app.services import parsing

_DIRECT_TRIG_FUNCTIONS = (sin, cos, tan, sec, csc, cot)


class SubstitutionValidationError(ValueError):
    """Un valor (o nombre) de `substitutions` no cumple el contrato de la
    sección 5 — se traduce a `ErrorCode.VALIDATION_ERROR`."""


class DomainErrorResult(ValueError):
    """El resultado numérico final no está definido (NaN/infinito/
    indeterminado) — se traduce a `ErrorCode.DOMAIN_ERROR`."""


@dataclass
class EvaluateResult:
    expr: sympy.Expr
    input_expr: sympy.Expr
    is_numeric: bool
    approx_value: Optional[float] = None


def _validate_and_parse_substitutions(
    substitutions: Optional[Dict[str, str]],
) -> Dict[sympy.Symbol, sympy.Expr]:
    if not substitutions:
        return {}

    parsed: Dict[sympy.Symbol, sympy.Expr] = {}
    for name, raw_value in substitutions.items():
        try:
            candidates = parsing.extract_candidate_identifiers(name)
        except parsing.ParseSecurityError as exc:
            raise SubstitutionValidationError(
                f"Nombre de variable inválido en substitutions: '{name}' ({exc})"
            ) from exc
        if candidates != [name]:
            raise SubstitutionValidationError(
                f"Nombre de variable inválido en substitutions: '{name}'."
            )

        try:
            value_expr = parsing.parse_expression_tree(raw_value, allow_equation=False)
        except Exception as exc:
            raise SubstitutionValidationError(
                f"El valor de substitutions['{name}'] no es una expresión numérica "
                f"válida: {exc}"
            ) from exc

        if value_expr.free_symbols:
            free_names = sorted(s.name for s in value_expr.free_symbols)
            raise SubstitutionValidationError(
                f"substitutions['{name}'] debe ser puramente numérico "
                f"(contiene variables libres: {free_names})."
            )
        parsed[sympy.Symbol(name)] = value_expr

    return parsed


def _apply_degree_conversion(expr: sympy.Expr) -> sympy.Expr:
    """Convierte grados -> radianes SOLO dentro de argumentos de funciones
    trig directas (sección 3: "alcance limitado a funciones trig directas").

    Corrección del pendiente #7 (equivalente Full del pendiente #6 de
    Lite): si el argumento YA contiene π no se vuelve a multiplicar por
    π/180 — evita la doble conversión cuando el usuario usa la tecla °
    con angle_unit="deg" activo al mismo tiempo.
    """

    def _is_direct_trig(node: sympy.Basic) -> bool:
        return isinstance(node, _DIRECT_TRIG_FUNCTIONS)

    def _convert(node: sympy.Basic) -> sympy.Basic:
        if node.args[0].has(pi):
            return node
        return node.func(node.args[0] * pi / 180)

    return expr.replace(_is_direct_trig, _convert)


def _exact_numeric_output(expr: sympy.Expr) -> sympy.Expr:
    """Reduce supported exact numeric forms without expanding the input."""
    if expr.is_Add:
        total = 0
        for term in expr.args:
            if term.is_Integer:
                total += int(term)
            elif (
                term.is_Mul
                and len(term.args) == 2
                and term.args[0] == -1
                and term.args[1].is_Integer
            ):
                total -= int(term.args[1])
            else:
                return expr
        return sympy.Integer(total)
    if expr.is_Pow and expr.base == sympy.I and expr.exp.is_Integer:
        return (sympy.S.One, sympy.I, -sympy.S.One, -sympy.I)[int(expr.exp) % 4]
    # A positive perfect integer root has an exact scalar display. The
    # unevaluated parser may represent 1/n as Mul(1, Pow(n,-1)).
    # Recognize only this bounded shape; do not expand general powers or
    # reinterpret negative radicands as real roots.
    if expr.is_Pow and expr.base.is_Integer and expr.base >= 0:
        exponent = expr.exp
        degree = None
        if exponent.is_Rational and exponent.p == 1:
            degree = int(exponent.q)
        elif exponent.is_Mul and len(exponent.args) == 2 and exponent.args[0] == 1:
            reciprocal = exponent.args[1]
            if reciprocal.is_Pow and reciprocal.exp == -1 and reciprocal.base.is_Integer:
                degree = int(reciprocal.base)
        if degree is not None and 2 <= degree <= 64:
            root, exact = sympy.integer_nthroot(int(expr.base), degree)
            if exact:
                return sympy.Integer(root)
    if expr.is_Pow and expr.exp == sympy.S.Half and expr.base.is_Integer:
        radicand = int(expr.base)
        root = isqrt(abs(radicand))
        if root * root == abs(radicand):
            return root * sympy.I if radicand < 0 else sympy.Integer(root)
    return expr



def _plain_inline_math(source: str) -> str:
    # The existing safe parser still validates every mathematical fragment.
    parsing.validate_length(source)
    text = parsing.normalize_unicode(source).strip()
    if not re.fullmatch(r"[A-Za-z0-9_+\-*/^().,\s{}]+", text):
        raise parsing.ParseSecurityError("Sintaxis no admitida en la sustitución inline.")
    stack = []
    for char in text:
        if char in "({":
            stack.append(char)
        elif char in ")}":
            if not stack or stack.pop() != ({"}": "{", ")": "("}[char]):
                raise parsing.ParseSecurityError("Agrupación desequilibrada en sustitución inline.")
    if stack:
        raise parsing.ParseSecurityError("Agrupación incompleta en sustitución inline.")
    return text.replace("{", "(").replace("}", ")")


def normalize_inline_substitution(expression, substitutions):
    normalized = (expression.replace("\\text{con}", " con ")
                  .replace("\\mathrm{con}", " con ").replace("\\ ", " "))
    inline = re.fullmatch(r"\s*(.+?)\s+con\s+([A-Za-z])\s*=\s*(.+?)\s*", normalized, re.S)
    if not inline:
        return expression, substitutions
    body, variable, raw_value = inline.groups()
    if len(re.findall(r"\bcon\b", normalized)) != 1:
        raise SubstitutionValidationError("Solo se admite una sustitución inline.")
    if variable in {"e", "i", "E", "I"} or substitutions:
        raise SubstitutionValidationError("Sustitución inline reservada o mezclada con substitutions.")
    value = _plain_inline_math(raw_value)
    parsed = _validate_and_parse_substitutions({variable: value})[sympy.Symbol(variable)]
    if parsed.is_real is not True or parsed.is_finite is not True:
        raise SubstitutionValidationError("El valor inline debe ser un número real finito.")
    return _plain_inline_math(body), {variable: value}


def evaluate(
    expression: str,
    angle_unit: str = "rad",
    substitutions: Optional[Dict[str, str]] = None,
) -> EvaluateResult:
    expression, substitutions = normalize_inline_substitution(expression, substitutions)
    substitution_map = _validate_and_parse_substitutions(substitutions)

    input_expr = parsing.parse_expression_tree(expression, allow_equation=False)
    expr = input_expr

    if angle_unit == "deg":
        expr = _apply_degree_conversion(expr)

    if substitution_map:
        expr = expr.subs(substitution_map)

    if expr.free_symbols:
        # Variables libres sin sustituir -> resultado simbólico (sección 6).
        return EvaluateResult(expr=expr, input_expr=input_expr, is_numeric=False)

    # Sin variables libres sin sustituir -> numérico (sección 6).
    # Fix (suite de regresión v1.1, caso E147: tan(pi/2) evaluate daba un
    # número finito gigante en vez de clasificarse como indefinido). El
    # parser preserva "pi/2" en forma exacta (Rational * pi, no un
    # Float), pero `expr.evalf()` no simplifica primero — numéricamente
    # aproxima tan(pi/2) sin darse cuenta de que es una asíntota exacta.
    # Un `simplify()` SÍ la resuelve a zoo exactamente (trabaja
    # simbólicamente), pero llamarlo en CADA evaluate (incluso para
    # expresiones que no tienen ninguna función trig) resultó demasiado
    # lento en la práctica (~decenas de veces más lento, tumbó el
    # servidor en la corrida de la suite). Se acota el chequeo caro a
    # los dos casos donde puede pasar esto: la expresión evalúa a un
    # número sospechosamente grande, o contiene una función trig directa
    # aplicada a algo que involucra pi (que es como se cuela un float en
    # vez de la forma exacta) — evalf() normal sigue siendo el camino
    # rápido para todo lo demás.
    # Para funciones trig directas evaluadas en argumentos exactos con π,
    # resolver primero el posible polo simbólico. Esto evita que expresiones
    # como sec(pi/2) entren en evalf() antes de que SymPy las reduzca a zoo.
    exact_trig_with_pi = expr.has(sympy.tan, sympy.sec, sympy.csc, sympy.cot) and expr.has(sympy.pi)
    if exact_trig_with_pi:
        try:
            simplified_pole = sympy.simplify(expr)
        except (AttributeError, ZeroDivisionError, ValueError, OverflowError):
            simplified_pole = None
        if simplified_pole is not None and simplified_pole.has(
            sympy.zoo, sympy.oo, -sympy.oo, sympy.nan
        ):
            raise DomainErrorResult("El resultado no está definido en este dominio.")

    exact_output = _exact_numeric_output(expr)
    try:
        numeric_value = exact_output.evalf()
    except (AttributeError, ZeroDivisionError, ValueError, OverflowError) as exc:
        raise DomainErrorResult("El resultado no está definido en este dominio.") from exc
    needs_pole_check = (
        numeric_value.is_number
        and numeric_value.is_finite is not False
        and not numeric_value.has(sympy.zoo, sympy.oo, -sympy.oo, sympy.nan)
        and exact_trig_with_pi
    )
    if needs_pole_check:
        try:
            got_big = abs(complex(numeric_value)) > 1e8
        except Exception:
            got_big = False
        if got_big and sympy.simplify(expr).has(sympy.zoo, sympy.oo, -sympy.oo, sympy.nan):
            raise DomainErrorResult("El resultado no está definido en este dominio.")
    if numeric_value.has(sympy.zoo, sympy.oo, -sympy.oo, sympy.nan):
        raise DomainErrorResult("El resultado no está definido en este dominio.")

    approx = float(numeric_value) if numeric_value.is_real else None

    return EvaluateResult(
        expr=exact_output, input_expr=input_expr, is_numeric=True, approx_value=approx
    )
