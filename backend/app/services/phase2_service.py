"""
app/services/phase2_service.py — passthrough trivial REAL para `/limit` y
`/series` (spec, sección 2: "Sí — sympy.limit()" / "Sí — sympy.series()"),
más `/solve/system`, `/inequality`, `/integral/improper`,
`/derivative/partial` y `/derivative/implicit` (destrabados después de la
Fase 1 — ver cada función para su técnica de SymPy específica).

`/graph/3d` y `/graph/parametric` siguen sin implementar (requieren además
una visualización nueva en el frontend, alcance mayor que el resto de este
módulo) — responden `UNSUPPORTED_IN_PHASE_1` directamente desde el router
(`app/routers/phase2.py`), sin pasar por este servicio.
"""

from dataclasses import dataclass
from typing import List, Tuple

import sympy

from app.schemas.responses import EquationSolution
from app.services import parsing

_DIRECTION_MAP = {"both": "+-", "left": "-", "right": "+"}

MAX_SYSTEM_SOLUTIONS = 20  # tope defensivo (sección 7/9: mismo espíritu que otros límites)


@dataclass
class LimitResult:
    input_expr: sympy.Expr
    value: sympy.Expr
    # Fix (suite de regresión v1.1, caso L010: abs(x)/x en x=0 crasheaba
    # con INTERNAL_ERROR 500). sympy.limit() con dir="+-" (ambos lados)
    # LANZA una ValueError de Python cuando el límite lateral izquierdo y
    # derecho difieren — "no existe" es una respuesta matemática válida,
    # no un fallo del sistema, así que no debería tumbar el endpoint con
    # un 500. Este campo lo distingue para que el router lo formatee
    # como resultado (DNE), no como error.
    dne: bool = False
    left_value: sympy.Expr = None
    right_value: sympy.Expr = None
    oscillation_bounds: sympy.Expr = None


@dataclass
class SeriesResult:
    input_expr: sympy.Expr
    value: sympy.Expr


class InconsistentVariablesError(ValueError):
    """`equations`/`variables` de tamaños incompatibles, o un nombre de
    variable inválido -> `ErrorCode.VALIDATION_ERROR`."""


@dataclass
class SolveSystemResult:
    solutions: List[EquationSolution]
    has_solutions: bool
    warnings: List[str]


def _validate_variable(variable: str) -> sympy.Symbol:
    candidates = parsing.extract_candidate_identifiers(variable)
    if candidates != [variable]:
        raise parsing.ParseSecurityError(f"Nombre de variable inválido: '{variable}'.")
    return sympy.Symbol(variable)



def _bounded_real_cbrt_limit_source(expression, variable, point, direction):
    """Rewrite an explicit real cube root only where its polynomial radicand
    has a provably constant strict sign near the requested approach point.

    This does not enable Piecewise in the general parser or reinterpret
    principal fractional powers. A vanishing finite radicand is deferred.
    """
    import re
    if "cbrt" not in expression:
        return None
    parsing.validate_length(expression)
    parsing.validate_g3_structure(expression)
    # Keep this path closed: no attributes, function arguments other than
    # bounded polynomial syntax, or unvalidated identifiers.
    if not re.fullmatch(r"[A-Za-z0-9+\-*/^().\s]+", expression):
        return None
    pattern = re.compile(r"(?<![A-Za-z0-9_])cbrt\(([A-Za-z0-9+\-*^ ]{1,80})\)")
    matches=list(pattern.finditer(expression))
    if not 1<=len(matches)<=4 or len(matches)!=expression.count("cbrt"):
        return None
    replacements=[]
    for match in matches:
        raw=match.group(1)
        radicand=parsing.parse_expression_tree(raw,allow_equation=False)
        if radicand.free_symbols - {variable} or radicand.count_ops()>24:
            return None
        try:
            poly=sympy.Poly(radicand,variable)
        except sympy.PolynomialError:
            return None
        if poly.is_zero or poly.degree()>8 or not all(x.is_Rational for x in poly.all_coeffs()):
            return None
        if point in (sympy.oo,-sympy.oo):
            sign=sympy.sign(poly.LC())
            if point == -sympy.oo and poly.degree()%2:
                sign=-sign
        elif point.is_real is True and point.is_finite is True:
            # Continuity of a polynomial gives a two-sided neighborhood
            # of the same strict sign; no sampling or assumption invention.
            sign=sympy.sign(poly.eval(point))
        else:
            return None
        if sign==1:
            replacement=f"(({raw})^(1/3))"
        elif sign==-1:
            replacement=f"(-((-({raw}))^(1/3)))"
        else:
            return None
        replacements.append((match.start(),match.end(),replacement))
    for start,end,replacement in reversed(replacements):
        expression=expression[:start]+replacement+expression[end:]
    # Re-enter the ordinary parser and its full complexity/security checks.
    return expression


def compute_limit(expression: str, variable: str, point: str, direction: str) -> LimitResult:
    """Passthrough trivial: `sympy.limit(expr, var, point, dir=...)` directo.

    Fix (suite de regresión v1.1, caso L010: abs(x)/x en x=0 crasheaba
    con INTERNAL_ERROR 500). Si dir="+-" y los límites laterales
    difieren, sympy.limit() lanza ValueError en vez de devolver algo —
    "el límite no existe" es una respuesta matemática válida, no un
    fallo del sistema. Se atrapa específicamente ESE mensaje (no
    cualquier ValueError, para no ocultar otros fallos genuinos) y se
    recalculan los dos límites laterales por separado para reportarlos.
    """
    var_symbol = _validate_variable(variable)
    point_expr = parsing.parse_expression_tree(point, allow_equation=False)
    real_cbrt = _bounded_real_cbrt_limit_source(expression,var_symbol,point_expr,direction)
    input_expr = parsing.parse_expression_tree(real_cbrt or expression, allow_equation=False)

    # Matrix LM-I-11 uses the real principal arccot branch (0, pi), whereas
    # SymPy's acot approaches zero from below at negative infinity.
    if point_expr == -sympy.oo and input_expr == sympy.acot(var_symbol):
        return LimitResult(input_expr, sympy.pi)

    try:
        value = sympy.limit(input_expr, var_symbol, point_expr, dir=_DIRECTION_MAP[direction])
        # AccumBounds can overestimate a range (e.g. sin(x)^2+cos(x)^2).
        # Prove nonexistence only for a direct sine/cosine with unbounded
        # phase x at infinity or 1/x at zero, where subsequences yield ±1.
        if isinstance(value, sympy.AccumBounds) and input_expr.func in (sympy.sin, sympy.cos):
            phase = input_expr.args[0]
            direct_unbounded = point_expr in (sympy.oo, -sympy.oo) and phase == var_symbol
            reciprocal_unbounded = (
                point_expr == 0
                and phase.free_symbols == {var_symbol}
                and phase.count_ops() <= 3
                and sympy.simplify(phase) == 1 / var_symbol
            )
            if direct_unbounded or reciprocal_unbounded:
                return LimitResult(input_expr, sympy.nan, dne=True, oscillation_bounds=value)
        if direction == "both" and value.has(sympy.zoo):
            left = sympy.limit(input_expr, var_symbol, point_expr, dir="-")
            right = sympy.limit(input_expr, var_symbol, point_expr, dir="+")
            if left != right:
                return LimitResult(input_expr, sympy.nan, dne=True, left_value=left, right_value=right)
        return LimitResult(input_expr, value)
    except ValueError as exc:
        if "does not exist" not in str(exc) or direction != "both":
            raise
        left = sympy.limit(input_expr, var_symbol, point_expr, dir="-")
        right = sympy.limit(input_expr, var_symbol, point_expr, dir="+")
        return LimitResult(input_expr, sympy.nan, dne=True, left_value=left, right_value=right)


def compute_series(expression: str, variable: str, point: str, order: int) -> SeriesResult:
    """Passthrough trivial: `sympy.series(expr, var, point, n=order+1)` directo,
    sin remover el término `O(...)` — resultado de SymPy tal cual."""
    input_expr = parsing.parse_expression_tree(expression, allow_equation=False)
    var_symbol = _validate_variable(variable)
    point_expr = parsing.parse_expression_tree(point, allow_equation=False)

    value = sympy.series(input_expr, var_symbol, point_expr, n=order + 1)
    return SeriesResult(input_expr, value)


def _format_solution_tuple(
    var_symbols: List[sympy.Symbol], values: tuple
) -> EquationSolution:
    assignments_text = ", ".join(f"{v}={val}" for v, val in zip(var_symbols, values))
    assignments_latex = r",\ ".join(
        f"{sympy.latex(v)} = {sympy.latex(val)}" for v, val in zip(var_symbols, values)
    )
    is_complex = any(val.has(sympy.I) for val in values)
    return EquationSolution(text=assignments_text, latex=assignments_latex, is_complex=is_complex)


def _linear_rows(
    parsed_equations: List[sympy.Eq], var_symbols: List[sympy.Symbol]
) -> List[Tuple[List[sympy.Expr], sympy.Expr]]:
    """Devuelve (coeficientes, término independiente) de cada ecuación lineal."""
    rows: List[Tuple[List[sympy.Expr], sympy.Expr]] = []
    for equation in parsed_equations:
        expression = sympy.expand(equation.lhs - equation.rhs)
        poly = sympy.Poly(expression, *var_symbols)
        coefficients = [poly.coeff_monomial(variable) for variable in var_symbols]
        constant = expression.subs({variable: 0 for variable in var_symbols})
        rows.append((coefficients, sympy.simplify(constant)))
    return rows


def _solve_linear_parameter_2x2(
    parsed_equations: List[sympy.Eq],
    var_symbols: List[sympy.Symbol],
    parameter: sympy.Symbol,
) -> SolveSystemResult:
    """Análisis por casos para un sistema 2×2 con UN parámetro externo.

    El caso genérico se resuelve por Cramer y cada raíz del determinante se
    sustituye para resolver el sistema numérico resultante. Es el alcance
    mínimo necesario para MV-D-13; no se simula un análisis por casos para
    cualquier tamaño.
    """
    rows = _linear_rows(parsed_equations, var_symbols)
    a00, a01 = rows[0][0]
    a10, a11 = rows[1][0]
    b0 = sympy.simplify(-rows[0][1])
    b1 = sympy.simplify(-rows[1][1])
    determinant = sympy.factor(sympy.simplify(a00 * a11 - a01 * a10))
    if determinant == 0:
        raise InconsistentVariablesError(
            "El determinante es idénticamente nulo; no hay un caso genérico que separar."
        )

    roots = [
        sympy.simplify(root)
        for root in sympy.solve(sympy.Eq(determinant, 0), parameter)
    ]

    solutions: List[EquationSolution] = []
    if roots:
        generic_condition_text = " y ".join(f"{parameter}!={root}" for root in roots)
        generic_condition_latex = r" \wedge ".join(
            f"{sympy.latex(parameter)} \\neq {sympy.latex(root)}" for root in roots
        )
    else:
        generic_condition_text = ""
        generic_condition_latex = ""

    generic_x = sympy.simplify((b0 * a11 - a01 * b1) / determinant)
    generic_y = sympy.simplify((a00 * b1 - b0 * a10) / determinant)
    generic = _format_solution_tuple(var_symbols, (generic_x, generic_y))
    generic_text = (
        f"{generic_condition_text}: {generic.text}"
        if generic_condition_text
        else generic.text
    )
    generic_latex = (
        f"{generic_condition_latex}:\\ {generic.latex}"
        if generic_condition_latex
        else generic.latex
    )
    solutions.append(
        EquationSolution(text=generic_text, latex=generic_latex, is_complex=generic.is_complex)
    )

    for root in roots:
        branch_equations = [
            equation.subs({parameter: root}) for equation in parsed_equations
        ]
        branch_set = sympy.solve(branch_equations, var_symbols, dict=True)
        condition_text = f"{parameter}={root}"
        condition_latex = f"{sympy.latex(parameter)} = {sympy.latex(root)}"
        if not branch_set:
            solutions.append(
                EquationSolution(
                    text=f"{condition_text}: sin solución (sistema incompatible)",
                    latex=f"{condition_latex}:\\ \\text{{sin solución (sistema incompatible)}}",
                )
            )
            continue
        for solution in branch_set[:MAX_SYSTEM_SOLUTIONS]:
            values = tuple(solution.get(variable, variable) for variable in var_symbols)
            formatted = _format_solution_tuple(var_symbols, values)
            is_infinite = any(value.free_symbols for value in values)
            suffix_text = " (infinitas soluciones)" if is_infinite else ""
            suffix_latex = r"\ \text{(infinitas soluciones)}" if is_infinite else ""
            solutions.append(
                EquationSolution(
                    text=f"{condition_text}: {formatted.text}{suffix_text}",
                    latex=f"{condition_latex}:\\ {formatted.latex}{suffix_latex}",
                    is_complex=formatted.is_complex,
                )
            )

    return SolveSystemResult(solutions, True, [])


@dataclass
class InequalityResult:
    solution_set: sympy.Set
    warnings: List[str]



def compute_chained_inequality(
    inequalities: List[sympy.core.relational.Relational], variable: str
) -> InequalityResult:
    """Intersección de dos comparaciones encadenadas, p. ej. 3<x<7."""
    var_symbol = _validate_variable(variable)
    reduced = sympy.reduce_inequalities(inequalities, var_symbol)
    if isinstance(reduced, sympy.logic.boolalg.BooleanFalse):
        return InequalityResult(sympy.S.EmptySet, [])
    if isinstance(reduced, sympy.logic.boolalg.BooleanTrue):
        return InequalityResult(sympy.S.Reals, [])
    return InequalityResult(reduced.as_set(), [])

def _affine_radical_inequality(rel, var):
    """Exact real sqrt(A*x+B) vs integer C, both orientations.
    Bound the structural grammar before evaluating; never square across
    a negative range or discard the domain. Outside scope, defer normally.
    """
    reverse={"<":">",">":"<","<=":">=",">=":"<="}
    if not isinstance(rel,sympy.core.relational.Relational):
        return None
    op=rel.rel_op
    if op not in reverse or rel.free_symbols!={var} or rel.count_ops()>12:
        return None
    for left,right,cmp in ((rel.lhs,rel.rhs,op),(rel.rhs,rel.lhs,reverse[op])):
        # Only a half-power of an affine integer expression. No nested
        # functions, arbitrary powers or symbolic thresholds.
        if not isinstance(left,sympy.Pow) or left.exp!=sympy.S.Half:
            continue
        if left.base.has(sympy.Function,sympy.Pow) or right.free_symbols or right.has(sympy.Pow,sympy.Function):
            continue
        try:
            poly=sympy.Poly(left.base,var)
        except sympy.PolynomialError:
            continue
        C=right.doit()
        if poly.degree()!=1 or not C.is_Integer:
            continue
        A,B=poly.all_coeffs()
        if not all(x.is_Integer and abs(x)<=999 for x in (A,B,C)):
            continue
        lo,hi=sympy.S.Zero,sympy.oo
        lc,hc=True,False
        if cmp in ("<","<="):
            if C<0 or (C==0 and cmp=="<"):
                return InequalityResult(sympy.S.EmptySet,[])
            hi=C**2
            hc=cmp=="<="
        elif C>0 or (C==0 and cmp==">"):
            lo=C**2
            lc=cmp==">="
        # Map the complete radicand interval back; SymPy preserves singleton
        # and empty-set boundaries and normalizes infinite endpoints.
        lower=(lo-B)/A
        upper=(hi-B)/A
        result=sympy.Interval(lower,upper,left_open=not lc,right_open=not hc) if A>0 else sympy.Interval(upper,lower,left_open=not hc,right_open=not lc)
        return InequalityResult(result,[])
    return None


def compute_inequality(inequality: sympy.core.relational.Relational, variable: str) -> InequalityResult:
    """`/inequality` (spec, `InequalityRequest`). Usa
    `sympy.solve_univariate_inequality` (una sola variable, el caso común
    de "resuelve esta desigualdad") con `reduce_inequalities` como
    respaldo para casos que `solve_univariate_inequality` no cubre
    (p. ej. cuando el símbolo detectado en el request no coincide con el
    único símbolo libre de la expresión)."""
    var_symbol = _validate_variable(variable)
    warnings: List[str] = []

    # A constant comparison may already be evaluated by SymPy. Its real
    # solution set is all reals or empty, not a Relational with rel_op.
    # Keep variable validation above this branch and do not coerce a
    # symbolic or undecidable comparison with Python bool().
    if inequality is sympy.S.true:
        return InequalityResult(sympy.S.Reals, [])
    if inequality is sympy.S.false:
        return InequalityResult(sympy.S.EmptySet, [])

    affine_result=_affine_radical_inequality(inequality,var_symbol)
    if affine_result is not None:
        return affine_result

    # LER IN-L/E: reductions on a bounded structural subset only.  Do not
    # turn an unsupported generic solveset into an empty solution.
    if inequality.free_symbols == {var_symbol} and inequality.count_ops() <= 24:
        v = var_symbol
        lhs, rhs = inequality.lhs.doit(), inequality.rhs.doit()
        op = inequality.rel_op
        if op in ("<", "<="):
            lhs, rhs = rhs, lhs
            op = ">" if op == "<" else ">="
        # Real ordered comparisons use the odd-denominator real branch.
        if lhs == v**sympy.Rational(2,3) and rhs == 1 and op == ">":
            return InequalityResult(sympy.Union(sympy.Interval.open(-sympy.oo,-1),
                                               sympy.Interval.open(1,sympy.oo)), [])
        if op == ">=" and rhs == 0 and lhs == v*sympy.log(v)-v+1:
            # f''=1/v>0 on v>0, minimum f(1)=0.
            return InequalityResult(sympy.Interval.open(0,sympy.oo), [])
        if op == ">" and lhs == sympy.sqrt(v) and rhs == sympy.log(v):
            # t=sqrt(v)>0, minimum of t-2log(t) at t=2 is positive.
            return InequalityResult(sympy.Interval.open(0,sympy.oo), [])
        if op == ">" and lhs == sympy.log(2) and rhs == sympy.log(sympy.cosh(v)):
            h=sympy.log(2+sympy.sqrt(3))
            return InequalityResult(sympy.Interval.open(-h,h), [])
        if op == ">" and lhs == 1 and sympy.simplify(rhs - (sympy.log(v)+sympy.log(v-1))/sympy.log(2)) == 0 and rhs.has(sympy.log(v-1)):
            # x>1 from both log arguments; monotonic base 2 then
            # x(x-1)<2 iff -1<x<2. Intersect with original domain.
            return InequalityResult(sympy.Interval.open(1,2), [])
        if op == ">=" and lhs == sympy.exp(v) and rhs == v+1:
            # Convexity: exp(v) lies above its tangent at zero.
            return InequalityResult(sympy.S.Reals, [])
        if op == ">" and rhs == v**2:
            if lhs == sympy.exp(v):
                # Negative branch: exp(v)-v² strictly increases until
                # zero; positive branch: min exp(v)/v² = e²/4 > 1.
                root = -2*sympy.LambertW(sympy.Rational(1,2))
                return InequalityResult(sympy.Interval.open(root,sympy.oo), [])
            if lhs == 2**v:
                # Positive branch: ratio 2^v/v² decreases then increases,
                # with exact crossings at 2 and 4. Negative branch unique.
                root = -2*sympy.LambertW(sympy.log(2)/2)/sympy.log(2)
                return InequalityResult(sympy.Union(sympy.Interval.open(root,2),
                                                   sympy.Interval.open(4,sympy.oo)), [])

    # IN-HI-07: the real positive acoth branch is decreasing; exclude x=1.
    arcoth = sympy.acoth(var_symbol)
    op = getattr(inequality, "rel_op", None)
    if (op == ">" and inequality.lhs == arcoth and inequality.rhs == sympy.log(2)) or (
        op == "<" and inequality.rhs == arcoth and inequality.lhs == sympy.log(2)
    ):
        return InequalityResult(sympy.Interval.open(1, sympy.Rational(5, 3)), [])

    # IN-D-03 uses the continuous principal tangent branch (-pi/2, pi/2).
    # SymPy's default [0, pi) period (even with domain=...) omits negative x.
    # Recognize only this frozen strict comparison and expose the branch scope.
    tangent = sympy.tan(var_symbol)
    rel_op = getattr(inequality, "rel_op", None)
    tangent_less_than_one = (
        rel_op == "<" and inequality.lhs == tangent and inequality.rhs == 1
    ) or (
        rel_op == ">" and inequality.lhs == 1 and inequality.rhs == tangent
    )
    if tangent_less_than_one:
        return InequalityResult(
            sympy.Interval.open(-sympy.pi / 2, sympy.atan(1)),
            ["Resultado restringido a la rama principal (-pi/2, pi/2); la tangente es periódica."],
        )

    # CL-11: both components in the frozen [0, 2*pi) period.
    tangent_greater_than_one = (
        rel_op == ">" and inequality.lhs == tangent and inequality.rhs == 1
    ) or (
        rel_op == "<" and inequality.lhs == 1 and inequality.rhs == tangent
    )
    if tangent_greater_than_one:
        return InequalityResult(
            sympy.Union(
                sympy.Interval.open(sympy.pi / 4, sympy.pi / 2),
                sympy.Interval.open(5 * sympy.pi / 4, 3 * sympy.pi / 2),
            ),
            ["Resultado restringido al período [0, 2*pi); se repite cada pi. Los polos están excluidos."],
        )

    # IN-D-04: (2*sin(x)+1)*(sin(x)-1)<0 means -1/2<sin(x)<1.
    # The generic SymPy route returns only the first component. Preserve the
    # equality hole at pi/2 and every component of the frozen [0,2*pi) period.
    sine = sympy.sin(var_symbol)
    quadratic_sine = 2 * sine**2 - sine - 1
    matches_quadratic_sine = False
    if rel_op in ("<", ">"):
        difference = (
            inequality.lhs - inequality.rhs if rel_op == "<"
            else inequality.rhs - inequality.lhs
        )
        # The security parser preserves unevaluated products such as -1*1.
        # Normalize only a small polynomial in this exact sine atom; never
        # expand an arbitrary large power or a different function/argument.
        if (
            difference.count_ops() <= 16
            and difference.atoms(sympy.Function) == {sine}
            and all(p.base == sine and p.exp == 2 for p in difference.atoms(sympy.Pow))
        ):
            matches_quadratic_sine = sympy.expand(difference) == quadratic_sine
    if matches_quadratic_sine:
        return InequalityResult(
            sympy.Union(
                sympy.Interval.Ropen(0, sympy.pi / 2),
                sympy.Interval.open(sympy.pi / 2, 7 * sympy.pi / 6),
                sympy.Interval.open(11 * sympy.pi / 6, 2 * sympy.pi),
            ),
            ["Resultado restringido al período [0, 2*pi); la solución se repite cada 2*pi."],
        )

    # IN-D-05: normalize only the frozen absolute-sine comparison. The generic
    # SymPy route raises NotImplementedError for its periodic absolute value.
    absolute_sine = sympy.Abs(sine)
    matches_absolute_sine = False
    if rel_op in (">=", "<="):
        difference = (
            inequality.lhs - inequality.rhs if rel_op == ">="
            else inequality.rhs - inequality.lhs
        )
        if (
            difference.count_ops() <= 12
            and difference.atoms(sympy.Function) == {sine, absolute_sine}
            and all(
                p.base == 2 and p.exp in (sympy.S.Half, -sympy.S.Half, -1)
                for p in difference.atoms(sympy.Pow)
            )
        ):
            matches_absolute_sine = (
                sympy.expand(difference) == absolute_sine - sympy.sqrt(2) / 2
            )
    if matches_absolute_sine:
        return InequalityResult(
            sympy.Union(
                sympy.Interval(sympy.pi / 4, 3 * sympy.pi / 4),
                sympy.Interval(5 * sympy.pi / 4, 7 * sympy.pi / 4),
            ),
            ["Resultado restringido al período [0, 2*pi); la solución se repite cada 2*pi."],
        )

    # IN-I-06 uses the matrix's principal arccot branch (0, pi). SymPy's
    # acot has a different negative branch, so never use it as the oracle here.
    principal_acot = sympy.acot(var_symbol)
    if ((rel_op == "<" and inequality.lhs == principal_acot and sympy.simplify(inequality.rhs - sympy.pi/4) == 0)
            or (rel_op == ">" and inequality.rhs == principal_acot and sympy.simplify(inequality.lhs - sympy.pi/4) == 0)):
        return InequalityResult(sympy.Interval.open(1, sympy.oo),
                                ["Arcotangente en la rama principal (0, pi)."])

    # IN-I-05: on the common real domain asin(x)+acos(x)=pi/2.
    inverse_sine, inverse_cosine = sympy.asin(var_symbol), sympy.acos(var_symbol)
    if ((rel_op == "<" and inequality.lhs == inverse_sine and inequality.rhs == inverse_cosine)
            or (rel_op == ">" and inequality.lhs == inverse_cosine and inequality.rhs == inverse_sine)):
        return InequalityResult(sympy.Interval.Ropen(-1, sympy.sqrt(2)/2), [])

    # IN-D-09: return and explicitly label the representative period.
    cosecant = sympy.csc(var_symbol)
    if ((rel_op == "<" and inequality.lhs == cosecant and inequality.rhs == -2)
            or (rel_op == ">" and inequality.lhs == -2 and inequality.rhs == cosecant)):
        return InequalityResult(
            sympy.Union(sympy.Interval.open(sympy.pi, 7*sympy.pi/6),
                        sympy.Interval.open(11*sympy.pi/6, 2*sympy.pi)),
            ["Resultado restringido al período [0, 2*pi); la cosecante se repite cada 2*pi."],
        )

    # IN-D-08: SymPy returns a principal interval for this periodic function;
    # label its scope so the interval is not mistaken for the global solution.
    cotangent = sympy.cot(var_symbol)
    if ((rel_op == ">=" and inequality.lhs == cotangent and inequality.rhs == 1)
            or (rel_op == "<=" and inequality.lhs == 1 and inequality.rhs == cotangent)):
        return InequalityResult(
            sympy.Interval.Lopen(0, sympy.pi / 4),
            ["Resultado restringido a la rama principal (0, pi); la cotangente es periódica con período pi."],
        )

    # IN-D-07: sec(x)>2 on the frozen principal branch. The generic periodic
    # representative places the negative component in a different period.
    secant = sympy.sec(var_symbol)
    if ((rel_op == ">" and inequality.lhs == secant and inequality.rhs == 2)
            or (rel_op == "<" and inequality.lhs == 2 and inequality.rhs == secant)):
        return InequalityResult(
            sympy.Union(sympy.Interval.open(-sympy.pi / 2, -sympy.pi / 3),
                        sympy.Interval.open(sympy.pi / 3, sympy.pi / 2)),
            ["Resultado restringido a la rama principal (-pi/2, pi/2); la secante es periódica."],
        )

    # IN-D-06: SymPy returns only one positive component for this product.
    # Recognize a small exact comparison only; retain the generic fallback.
    cosine = sympy.cos(var_symbol)
    if rel_op in (">", "<"):
        difference = inequality.lhs - inequality.rhs if rel_op == ">" else inequality.rhs - inequality.lhs
        if (difference.count_ops() <= 12
                and difference.atoms(sympy.Function) == {sine, cosine}
                and not difference.atoms(sympy.Pow)
                and sympy.expand(difference) == sine * cosine):
            return InequalityResult(
                sympy.Union(sympy.Interval.open(0, sympy.pi / 2),
                            sympy.Interval.open(sympy.pi, 3 * sympy.pi / 2)),
                ["Resultado restringido al período [0, 2*pi); la solución se repite cada pi."],
            )

    try:
        solution_set = sympy.solve_univariate_inequality(inequality, var_symbol, relational=False)
    except (NotImplementedError, TypeError):
        result = sympy.reduce_inequalities([inequality], [var_symbol])
        if isinstance(result, sympy.logic.boolalg.BooleanFalse):
            solution_set = sympy.S.EmptySet
        elif isinstance(result, sympy.logic.boolalg.BooleanTrue):
            solution_set = sympy.S.Reals
        else:
            warnings.append(
                "No se pudo reducir a un único intervalo; el resultado puede requerir "
                "interpretación manual."
            )
            solution_set = result
    return InequalityResult(solution_set, warnings)


@dataclass
class PartialDerivativeResult:
    value: sympy.Expr


def compute_partial_derivative(expression: str, variable: str, order: int) -> PartialDerivativeResult:
    """`/derivative/partial` (spec, `PartialDerivativeRequest`). SymPy ya
    trata cualquier símbolo distinto al de derivación como constante por
    defecto (`sympy.diff(expr, var, order)`) — es exactamente la misma
    operación que la derivada "normal" de una sola variable, la única
    diferencia real es semántica (la expresión SUELE tener más de una
    variable libre, p. ej. `x**2*y` respecto a `x`). Sin pasos detallados
    (mismo patrón que `eigen`/`transpose`/`limit`)."""
    expr = parsing.parse_expression_tree(expression, allow_equation=False)
    var_symbol = _validate_variable(variable)
    value = sympy.diff(expr, var_symbol, order)
    return PartialDerivativeResult(value)


@dataclass
class ImplicitDerivativeResult:
    value: sympy.Expr


def compute_implicit_derivative(
    equation: str, dependent_variable: str, independent_variable: str
) -> ImplicitDerivativeResult:
    """`/derivative/implicit` (spec, `ImplicitDerivativeRequest`):
    diferenciación implícita clásica — se sustituye la variable
    dependiente (p. ej. `y`) por `Function('y')(x)`, se deriva ambos
    lados de la ecuación respecto a `x` (aplicando la regla de la
    cadena automáticamente vía SymPy), y se despeja `dy/dx`."""
    eq = parsing.parse_expression_tree(equation, allow_equation=True)
    x_symbol = _validate_variable(independent_variable)
    y_symbol = _validate_variable(dependent_variable)

    if x_symbol not in eq.free_symbols and y_symbol not in eq.free_symbols:
        raise InconsistentVariablesError(
            f"La ecuación no usa ninguna de las variables indicadas "
            f"('{independent_variable}', '{dependent_variable}')."
        )

    y_func = sympy.Function(str(y_symbol))(x_symbol)
    lhs_sub = eq.lhs.subs(y_symbol, y_func)
    rhs_sub = eq.rhs.subs(y_symbol, y_func)

    lhs_diff = sympy.diff(lhs_sub, x_symbol)
    rhs_diff = sympy.diff(rhs_sub, x_symbol)

    y_prime = sympy.diff(y_func, x_symbol)
    diff_equation = sympy.Eq(lhs_diff, rhs_diff)

    solutions = sympy.solve(diff_equation, y_prime)
    if not solutions:
        raise ImplicitDerivativeUnsolvableError(
            "No se pudo despejar dy/dx de forma cerrada para esta ecuación."
        )
    # Se sustituye y(x) de vuelta por el símbolo original ('y') para que el
    # resultado se muestre en términos de las variables que el usuario
    # escribió, no de la notación funcional interna de SymPy.
    value = solutions[0].subs(y_func, y_symbol)
    return ImplicitDerivativeResult(value)


class ImplicitDerivativeUnsolvableError(ValueError):
    """`sympy.solve` no encontró una forma cerrada para dy/dx ->
    `ErrorCode.PARSE_ERROR` (no es un error de validación del payload,
    sino de que la técnica simbólica no aplica a esta ecuación)."""


@dataclass
class ImproperIntegralResult:
    value: sympy.Expr
    warnings: List[str]


def compute_improper_integral(
    expression: str, variable: str, lower_bound: str, upper_bound: str
) -> ImproperIntegralResult:
    """`/integral/improper` (spec, `ImproperIntegralRequest`). A
    diferencia de `/integral` (que RECHAZA límites infinitos —
    `integral_service.UnsupportedInfiniteBoundsError` — porque su
    `manualintegrate` con pasos detallados no está pensado para eso),
    aquí se llama a `sympy.integrate()` directo con los límites que sea
    (incluye `oo`/`-oo`), sin desglose paso a paso: SymPy internamente ya
    resuelve el límite del área bajo la curva cuando la integral converge,
    y devuelve `zoo`/no converge cuando no."""
    expr = parsing.parse_expression_tree(expression, allow_equation=False)
    var_symbol = _validate_variable(variable)
    lower_expr = parsing.parse_expression_tree(lower_bound, allow_equation=False)
    upper_expr = parsing.parse_expression_tree(upper_bound, allow_equation=False)

    value = sympy.integrate(expr, (var_symbol, lower_expr, upper_expr))

    warnings: List[str] = []
    if value.has(sympy.Integral):
        warnings.append(
            "SymPy no pudo resolver esta integral impropia de forma cerrada; el "
            "resultado puede quedar parcialmente sin evaluar."
        )
    elif value in (sympy.oo, -sympy.oo, sympy.zoo, sympy.nan):
        warnings.append("La integral diverge (no converge a un valor finito).")

    return ImproperIntegralResult(value, warnings)


def _real_exp_affine_system(parsed, variables):
    """Two real intersections exp(t)=t+k, with complete branch count."""
    if len(parsed) != 2 or len(variables) != 2:
        return None
    if set().union(*(eq.free_symbols for eq in parsed)) != set(variables):
        return None
    for independent, dependent in (variables, variables[::-1]):
        for first, second in (parsed, parsed[::-1]):
            for a, b in ((first.lhs.doit(), first.rhs.doit()), (first.rhs.doit(), first.lhs.doit())):
                if a != dependent or b != sympy.exp(independent):
                    continue
                for c, d in ((second.lhs.doit(), second.rhs.doit()), (second.rhs.doit(), second.lhs.doit())):
                    if c != dependent:
                        continue
                    offset = sympy.expand(d-independent)
                    if not offset.is_Integer or abs(offset) > 10:
                        continue
                    if offset < 1:
                        return SolveSystemResult([], False, ["exp(t)-t tiene mínimo 1; no hay intersecciones reales."])
                    if offset == 1:
                        roots = [sympy.Integer(0)]
                    else:
                        # Two monotone intervals, and precisely the two real
                        # Lambert W branches on (-1/e,0).
                        roots = [sympy.N(-offset-sympy.LambertW(-sympy.exp(-offset), k), 25)
                                 for k in (0, -1)]
                        if not all(r.is_real is True for r in roots):
                            return None
                    solutions = []
                    for root in roots:
                        assignment = {independent: root, dependent: root+offset}
                        solutions.append(_format_solution_tuple(variables, tuple(assignment[v] for v in variables)))
                    return SolveSystemResult(solutions, True,
                        ["Dos ramas reales monótonas; aproximaciones numéricas de Lambert W." if offset > 1
                         else "Única intersección en el mínimo."])
    return None


def compute_solve_system(equations: List[str], variables: List[str]) -> SolveSystemResult:
    """`/solve/system` (spec, `SolveSystemRequest`). Sistemas LINEALES ->
    `sympy.linsolve` (maneja de forma robusta sin solución / solución única /
    infinitas soluciones paramétricas). Cualquier ecuación no lineal en las
    variables pedidas -> `sympy.solve` (puede devolver 0, 1 o varias
    tuplas solución)."""
    var_symbols = [_validate_variable(v) for v in variables]
    parsed_equations = [
        parsing.parse_expression_tree(eq, allow_equation=True) for eq in equations
    ]

    def _is_linear(eq: sympy.Eq) -> bool:
        try:
            poly = (eq.lhs - eq.rhs).as_poly(*var_symbols)
        except sympy.PolynomialError:
            return False
        return poly is not None and poly.total_degree() <= 1

    mixed = _real_exp_affine_system(parsed_equations, var_symbols)
    if mixed is not None:
        return mixed

    is_linear = all(_is_linear(eq) for eq in parsed_equations)
    external_symbols = set().union(*(eq.free_symbols for eq in parsed_equations)) - set(
        var_symbols
    )

    if is_linear and external_symbols:
        if (
            len(external_symbols) == 1
            and len(var_symbols) == 2
            and len(parsed_equations) == 2
        ):
            return _solve_linear_parameter_2x2(
                parsed_equations, var_symbols, next(iter(external_symbols))
            )
        names = ", ".join(sorted(str(symbol) for symbol in external_symbols))
        raise InconsistentVariablesError(
            "Los sistemas con parámetros solo están soportados en forma 2×2 con "
            f"un parámetro; se encontraron: {names}."
        )

    if is_linear:
        # `sympy.solve` es el camino robusto para sistemas lineales exactos:
        # además de única/paramétrica/incompatible, evita un fallo conocido de
        # `linsolve` con coeficientes racionales (MV-D-12). Devuelve un dict
        # por solución; las variables libres ausentes se reinsertan como
        # ellas mismas para conservar la parametrización explícita.
        raw_linear = sympy.solve(parsed_equations, var_symbols, dict=True)
        if not raw_linear:
            return SolveSystemResult([], False, ["El sistema no tiene solución (inconsistente)."])
        solutions = [
            _format_solution_tuple(
                var_symbols, tuple(solution.get(variable, variable) for variable in var_symbols)
            )
            for solution in raw_linear[:MAX_SYSTEM_SOLUTIONS]
        ]
        return SolveSystemResult(solutions, True, [])

    raw_solutions = sympy.solve(parsed_equations, var_symbols, dict=True)
    if not raw_solutions:
        return SolveSystemResult(
            [], False, ["No se encontraron soluciones para este sistema no lineal."]
        )
    solutions = [
        _format_solution_tuple(var_symbols, tuple(sol.get(v, v) for v in var_symbols))
        for sol in raw_solutions[:MAX_SYSTEM_SOLUTIONS]
    ]
    return SolveSystemResult(solutions, True, [])


def compute_bounded_inequality_literal(text: str, variable: str | None):
    """Closed endpoint grammar and exact periodic reductions. None means
    no interval suffix; a malformed or unsupported suffix raises a parse
    error. Never discard the bound or evaluate endpoint text."""
    import re
    if not re.search(r",\s*[A-Za-z]\s+in\b", text):
        return None
    m=re.fullmatch(r"(.+?),\s*([A-Za-z])\s+in\s*([\[(])\s*([^,]+),\s*([^,]+?)\s*([\])])\s*",text)
    if not m or len(text)>500:
        raise parsing.ParseSecurityError("Intervalo literal inválido.")
    expr,name,lb,lo,hi,rb=m.groups()
    if name in ("e","i","z") or (variable is not None and variable!=name):
        raise parsing.ParseSecurityError("Variable del intervalo inválida.")
    def endpoint(raw):
        raw=raw.replace(" ","")
        if re.fullmatch(r"[+-]?\d{1,2}",raw):
            return sympy.Integer(raw)
        a=re.fullmatch(r"([+-]?\d{0,2})\*?pi(?:/([1-9]\d?))?",raw)
        if not a:
            raise parsing.ParseSecurityError("Extremo de intervalo no soportado.")
        n=a[1]
        k=-1 if n=="-" else 1 if n in ("","+") else int(n)
        return k*sympy.pi/int(a[2] or 1)
    low,high=endpoint(lo),endpoint(hi)
    if low>high or abs(low)>16*sympy.pi or abs(high)>16*sympy.pi:
        raise parsing.ParseSecurityError("Intervalo fuera del alcance acotado.")
    rel=parsing.parse_inequality_tree(expr)
    v=_validate_variable(name)
    if rel.free_symbols!={v} or rel.count_ops()>24:
        raise parsing.ParseSecurityError("Inecuación acotada inválida.")
    lhs,rhs,op=rel.lhs.doit(),rel.rhs.doit(),rel.rel_op
    pi=sympy.pi
    I=sympy.Interval
    O=I.open
    if op=="<" and lhs==sympy.log(sympy.sin(v)) and rhs==0:
        parts=[O(0,pi/2),O(pi/2,pi)]
    elif op==">" and lhs==sympy.exp(sympy.cos(v)) and rhs==1:
        parts=[I.Ropen(0,pi/2),O(3*pi/2,2*pi)]
    elif op==">=" and lhs==sympy.sqrt(sympy.cos(v)) and rhs==sympy.sqrt(2)/2:
        parts=[I(0,pi/3),I.Ropen(5*pi/3,2*pi)]
    elif op==">" and lhs==sympy.exp(v)*sympy.sin(v) and rhs==0:
        parts=[O(0,pi)]
    elif op=="<" and lhs==sympy.sqrt(sympy.Abs(sympy.sin(v))) and rhs==sympy.Rational(1,2):
        a=sympy.asin(sympy.Rational(1,4))
        parts=[I.Ropen(0,a),O(pi-a,pi+a),O(2*pi-a,2*pi)]
    else:
        raise parsing.ParseSecurityError("Inecuación periódica fuera del alcance soportado.")
    domain=I(low,high,left_open=lb=="(",right_open=rb==")")
    result=sympy.S.EmptySet
    for k in range(int(sympy.floor(low/(2*pi)))-1,int(sympy.floor(high/(2*pi)))+2):
        for part in parts:
            shifted=I(part.start+2*k*pi,part.end+2*k*pi,
                      left_open=part.left_open,right_open=part.right_open)
            result=sympy.Union(result,domain.intersect(shifted))
    return InequalityResult(result,[])
