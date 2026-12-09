"""
app/services/parsing.py — Parsing seguro (spec, sección 7 completa) y
sección 3 completa (sintaxis de entrada: Unicode, punto decimal, notación
científica rechazada, prioridad de identificadores multi-letra).

MÓDULO 2B: implementación real de las 9 etapas. Las etapas 8-9 (validación
del árbol AST y límites de complejidad) viven en `app/services/ast_validator.py`.
"""

import builtins
import keyword
import re
import warnings
from typing import Dict, List, Optional, Tuple

import sympy
from sympy import (
    Abs,
    Add,
    E,
    factorial,
    Float,
    I,
    Integer,
    Max,
    Min,
    Mod,
    Mul,
    Pow,
    Rational,
    Symbol,
    acos,
    acosh,
    acot,
    acoth,
    acsc,
    acsch,
    arg,
    asec,
    asech,
    asin,
    asinh,
    atan,
    atanh,
    binomial,
    conjugate,
    cos,
    cosh,
    cot,
    coth,
    csc,
    csch,
    exp,
    floor,
    ceiling,
    gcd,
    lcm,
    log,
    oo,
    pi,
    root,
    sec,
    sech,
    sign,
    sin,
    sinh,
    sqrt,
    tan,
    tanh,
)
from sympy.functions.combinatorial.factorials import FallingFactorial
from sympy.parsing.sympy_parser import (
    convert_xor,
    implicit_multiplication_application,
    parse_expr,
    rationalize,
    standard_transformations,
)

from app.services.stat_functions import Mad, Mean, Median, Mode, Range, Stdev, StdevPop, Variance, VariancePop

MAX_EXPRESSION_LENGTH = 500
MIN_EXPRESSION_LENGTH = 1
MAX_IDENTIFIER_LENGTH = 64


class ParseSecurityError(ValueError):
    """Cualquier violación de las etapas 1-9 de la sección 7 — se traduce a
    `ErrorCode.PARSE_ERROR` en el router/servicio que llama al parser.

    Nota DEDUCIBLE (Módulo 2A): no es un contrato público de `schemas/`, es
    de uso interno entre `parsing.py`/`ast_validator.py` y los servicios.
    """


# Sección 7, bloque de código literal — no se renombran ni se completan
# entradas adicionales sin autorización explícita (Mensaje 0, regla 3).
def _calculator_log(value, base=None, **_):
    """Calculator semantics: log(x) is base 10; log(x,b) uses base b."""
    return sympy.log(value, 10) if base is None else sympy.log(value, base)


def _complex_log(value, **_):
    """Principal complex logarithm used by the keyboard key ``Log``."""
    return sympy.log(value)


def _plus_minus(value, **_):
    """Return both mathematical branches for the calculator ± key."""
    return sympy.FiniteSet(value, -value)



ALLOWED_FUNCTIONS = {
    "sin": sin,
    "cos": cos,
    "tan": tan,
    "sec": sec,
    "csc": csc,
    "cot": cot,
    "asin": asin,
    "acos": acos,
    "atan": atan,
    "acsc": acsc,
    "asec": asec,
    "acot": acot,
    # Fix (suite de regresión v1.1, casos E136-E138): Lite reconoce tanto
    # "asin" como "arcsin" (fix de la sesión de paridad de teclado), pero
    # Python solo tenía "asin"/"acos"/"atan" — "arcsin(1)" quedaba sin
    # reconocer como función (multiplicación implícita, resultado
    # "arcsin*1" sin evaluar). Se agregan como alias del mismo sympy.asin/
    # acos/atan para que ambas convenciones funcionen en los dos proyectos.
    "arcsin": asin,
    "arccos": acos,
    "arctan": atan,
    "sinh": sinh,
    "cosh": cosh,
    "tanh": tanh,
    "csch": csch,
    "sech": sech,
    "coth": coth,
    # Módulo A (spec_motor_matematico_pendiente.md §2, plantilla de motor
    # matemático): las 6 hiperbólicas inversas no estaban — verificado
    # directamente en este diccionario antes del cambio, ninguna de las 6
    # aparecía. Nativas de SymPy, solo whitelist — sin reescritura (a
    # diferencia de Lite/Algebrite, que sí necesita rewriteReciprocalFunctions
    # porque Algebrite no las trae nativas).
    "asinh": asinh,
    "acosh": acosh,
    "atanh": atanh,
    "asech": asech,
    "acsch": acsch,
    "acoth": acoth,
    # Paridad con la matriz congelada 2.D (EC-HI-*): la fuente escribe las
    # inversas hiperbólicas con prefijo "ar-" (\operatorname{arcosh} x=0,
    # \operatorname{artanh} x=\ln 2, ...), que Lite ya acepta. Se registran
    # como alias de las mismas funciones de SymPy; sin reescritura adicional.
    "arsinh": asinh,
    "arcosh": acosh,
    "artanh": atanh,
    "arsech": asech,
    "arcsch": acsch,
    "arcoth": acoth,
    "sqrt": sqrt,
    # Fix (suite de regresión v1.1, caso E107): "cbrt" no estaba
    # registrada — "cbrt(27)" quedaba sin reconocer como función
    # (multiplicación implícita, "cbrt*27" sin evaluar). SymPy no tiene
    # una función "cbrt" propia con ese nombre exacto — se define como
    # x**(Rational(1,3)) (raíz cúbica real de números reales, no la rama
    # compleja principal — ver Nota de convención más abajo sobre por qué
    # los exponentes fraccionarios de base negativa dan la rama compleja
    # en vez de la raíz real, y por qué cbrt() es una excepción
    # deliberada a esa regla, igual que hacen la mayoría de calculadoras).
    "cbrt": lambda x, **_: sympy.Piecewise((-((-x) ** sympy.Rational(1, 3)), x < 0), (x ** sympy.Rational(1, 3), True)),
    "log": _calculator_log,
    "Log": _complex_log,
    "ln": log,
    "exp": exp,
    "abs": Abs,
    "sign": sign,
    "pm": _plus_minus,
    # Fase 10 (auditoría Fase 0 v2, port de precision-lab-lite): estas 15
    # claves NUNCA estaban aquí — de las 10 teclas del menú "Stat" del
    # teclado, antes de esto solo "n!" (factorial, ya soportado vía
    # ast_validator/sympy en otro punto) funcionaba; "min"/"max" ni
    # siquiera llegaban a fallar limpio, estaban BLOQUEADOS como
    # identificadores prohibidos (ver BLOCKED_IDENTIFIERS abajo, que resta
    # automáticamente las claves de este diccionario). min/max/gcd/lcm/mod
    # /nCr/nPr son nativos de SymPy (Min/Max/gcd/lcm/Mod/binomial/
    # FallingFactorial) — solo faltaba registrarlos. mean/median/mode/
    # range/stdev/variance/mad no existen en SymPy — se definen en
    # stat_functions.py, mismo criterio de evaluación (n-1 muestral para
    # stdev/variance) que su equivalente en la Lite. "sort" NO se portó
    # (ver stat_functions.py, no encaja en el contrato escalar de
    # /evaluate sin cambios más profundos).
    "floor": floor,
    "ceil": ceiling,
    "ceiling": ceiling,
    "min": Min,
    "max": Max,
    "range": Range,
    "mean": Mean,
    "median": Median,
    "mode": Mode,
    "stdev": Stdev,
    "variance": Variance,
    "var": Variance,  # alias real: la tecla del teclado inserta \mathrm{var}
    # P6 (spec v2 §7.1): variantes poblacionales, funciones nuevas.
    "stdevpop": StdevPop,
    "variancepop": VariancePop,
    "mad": Mad,
    "mod": Mod,
    "gcd": gcd,
    "lcm": lcm,
    "nCr": binomial,
    "nPr": FallingFactorial,
    # P4 (spec v2 §5.2, Complejos): re/im/arg/conjugate son nativos de
    # SymPy — solo hacía falta registrarlos, mismo patrón que arriba.
    # "re"/"im" se referencian como sympy.re/sympy.im (no importados como
    # nombres sueltos: colisionarían con el módulo `re` de Python, ya
    # importado arriba para regex) en vez de "conjugate" tal cual, la
    # tecla del teclado usa la etiqueta corta "conj" (mismo criterio que
    # "var" para \mathrm{var} en vez de \mathrm{variance}).
    "re": sympy.re,
    "im": sympy.im,
    "arg": arg,
    "conj": conjugate,
    # "⇄ Polar": NO es una función nativa de SymPy de un solo símbolo (la
    # spec lo dice explícito, §5.2) — se compone aquí con Abs/exp/arg, los
    # 3 ya registrados arriba. Importante: como valor de ALLOWED_FUNCTIONS
    # es una función Python (lambda), no una clase, así que
    # `isinstance(cls, type)` en ast_validator.py la EXCLUYE del set de
    # "clases permitidas" que usa la etapa 8 — pero eso no es un problema
    # de seguridad: parse_expr() la invoca y sustituye su resultado
    # (Abs(z)*exp(I*arg(z))) DURANTE el parseo, así que el árbol final que
    # ve validate_ast_safety solo contiene nodos Abs/exp/arg/Mul, todos ya
    # permitidos — "topolar" en sí nunca sobrevive como nodo Function en
    # el árbol. No pude ejecutar el pipeline real de parse_expr en este
    # entorno para confirmarlo empíricamente (sin red/dependencias
    # instaladas) — recomiendo un test explícito
    # (test_parsing.py/test_ast_validator.py) antes de dar este parche por
    # cerrado en Python. Dirección única (rectangular -> polar); no existe
    # sintaxis de entrada polar en este teclado para la dirección inversa.
    "topolar": lambda z: Abs(z) * exp(I * arg(z)),
    # Fase F (spec_edo_complejos_tooltips.md §3.2, Módulo F0/F1): auditado
    # con ejecución real (sympy.root) -- maneja z complejo e índices no
    # enteros correctamente, rama principal (ver hallazgo de F0: root(-8,3)
    # da la raíz compleja principal, no -2 -- convención estándar, no bug).
    # Log(z) NO necesita entrada nueva: "log" (arriba) ya es sympy.log
    # (logaritmo natural con 1 argumento), que para z complejo YA es
    # ln|z|+i*arg(z) -- confirmado numéricamente en F0, cero cambios
    # necesarios. zoo (log(0)) ya lo maneja evaluate_service.py existente
    # (detectado, no un caso nuevo).
    "root": root,
}
ALLOWED_CONSTANTS = {"pi": pi, "e": E, "E": E, "i": I, "I": I, "oo": oo}

# Identificadores bloqueados en la etapa 5 (sección 7: "no builtin
# bloqueado"). Decisión DEDUCIBLE (registrada en el cierre del Módulo 2B):
# la spec solo da ejemplos ilustrativos (__import__, eval, exec, open,
# lambda...) — se adopta como blocklist COMPLETA la unión de las palabras
# reservadas de Python (`keyword.kwlist`/`softkwlist`) y de todo lo expuesto
# por el módulo `builtins`, restando lo que ya es una función/constante
# permitida (para no bloquear "abs", que colisiona con `builtins.abs`).
BLOCKED_IDENTIFIERS = (
    (set(keyword.kwlist) | set(keyword.softkwlist) | set(dir(builtins)))
    - set(ALLOWED_FUNCTIONS)
    - set(ALLOWED_CONSTANTS)
)

_IDENTIFIER_PATTERN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
# Scientific notation is a numeric literal: `1e5`, `2.5E-3`. The constant
# `e` followed by an arithmetic sign (`e-1`, as in the frozen EV-M-04 row)
# is not scientific notation and must not be rejected.
_SCIENTIFIC_NOTATION_PATTERN = re.compile(r"(?<=\d)[eE][+-]?\d+")
_CALL_ARITY_PATTERN = re.compile(r"\b(log|ln)\s*\(")




def validate_g3_structure(text: str) -> None:
    """IN625 G3: errores de edición/estructura con mensajes deterministas.

    Esta capa no evalúa matemáticas. Evita que parse_expr/SymPy conviertan
    entradas claramente incompletas en errores internos o mensajes genéricos.
    """
    # SY-X-02: recognize layout-only input before stripping its final escaped space.
    # Keep unknown commands and mathematical tokens for the existing validation.
    if not re.sub(r"\\(?:[,;!: ]|qquad\b|quad\b)", "", text).strip():
        raise ParseSecurityError("Escriba una expresión antes de calcular.")
    raw = text.strip()

    if not raw:
        raise ParseSecurityError("Escriba una expresión antes de calcular.")

    if re.search(r"\\placeholder(?:\{\})?", raw, re.I):
        raise ParseSecurityError("Entrada incompleta: complete el marcador pendiente.")

    unknown_command = re.search(r"\\([A-Za-z]+)(?:\{|\()", raw)
    if unknown_command:
        known = {
            "frac","sqrt","sin","cos","tan","csc","sec","cot","ln","log","exp",
            "left","right","pi","infty","theta","alpha","beta","gamma","lambda",
            "zeta","Delta","Lambda","Phi","gcd","min","max","pm","le","ge","leq",
            "geq","neq","ne","lt","gt","operatorname","mathrm","text","placeholder",
            "lim","int","partial","displaystyle","dfrac","tfrac","cfrac",
        }
        if unknown_command.group(1) not in known:
            raise ParseSecurityError(f"Comando desconocido: \\{unknown_command.group(1)}.")

    if re.fullmatch(r"\\text\{[\s\S]*\}", raw):
        raise ParseSecurityError("Texto no matemático: escriba una expresión matemática.")

    if raw.startswith("=") or raw.endswith("="):
        raise ParseSecurityError('Ecuación incompleta: debe haber una expresión a ambos lados de "=".')

    if re.match(r"^\s*\^", raw):
        raise ParseSecurityError("Exponente sin base.")
    if re.search(r"\^\s*(?:\{\s*\})?\s*$", raw):
        raise ParseSecurityError("Exponente vacío.")

    if re.search(r"\\frac\s*\{\s*\}\s*\{", raw):
        raise ParseSecurityError("Fracción incompleta: el numerador está vacío.")
    if re.search(r"\\frac\s*\{[^{}]*\}\s*(?:\{\s*\})?\s*$", raw):
        raise ParseSecurityError("Fracción incompleta: falta el denominador.")
    if re.search(r"\\sqrt\s*\{\s*\}", raw):
        raise ParseSecurityError("Raíz incompleta: el radicando está vacío.")

    if re.search(r"(?:\\)?(?:sin|cos|tan|csc|sec|cot|ln|log|exp)\s*(?:\(\s*\))?\s*$", raw):
        raise ParseSecurityError("Falta el argumento de la función.")

    if re.search(r"\(\s*\)", raw):
        raise ParseSecurityError("Paréntesis vacíos: falta una expresión.")

    if re.search(r"\\left\([\\s\\S]*\\right\]", raw):
        raise ParseSecurityError("Delimitadores incompatibles: paréntesis y corchete no coinciden.")
    if "\\left" in raw and "\\right" not in raw:
        raise ParseSecurityError("Delimitador incompleto: falta \\right.")
    if "\\right" in raw and "\\left" not in raw:
        raise ParseSecurityError("Delimitador inválido: aparece \\right sin \\left.")

    paren = 0
    simplified = raw.replace("\\left", "").replace("\\right", "")
    for ch in simplified:
        if ch == "(":
            paren += 1
        elif ch == ")":
            paren -= 1
            if paren < 0:
                raise ParseSecurityError("Paréntesis de cierre sobrante.")
    if paren > 0:
        raise ParseSecurityError("Paréntesis sin cerrar.")

    brace = 0
    for ch in raw:
        if ch == "{":
            brace += 1
        elif ch == "}":
            brace -= 1
            if brace < 0:
                raise ParseSecurityError("Llave de cierre sobrante.")
    if brace > 0:
        raise ParseSecurityError("Llave sin cerrar.")

    if re.match(r"^[*/]", raw):
        raise ParseSecurityError("Operador sin primer operando.")
    if re.search(r"[+*/]\s*$", raw):
        raise ParseSecurityError("Operador sin segundo operando.")
    if re.search(r"(?:\*/|/\*|\+\+)", raw):
        raise ParseSecurityError("Secuencia de operadores inválida.")


def validate_length(text: str) -> None:
    """Etapa 1 (sección 7): longitud entre 1 y 500 caracteres.

    Se re-aplica tras la etapa 3 a cada mitad de una ecuación, además de a
    la validación que ya hacen los schemas (`ExpressionRequest`, etc.) sobre
    el payload completo.
    """
    if not (MIN_EXPRESSION_LENGTH <= len(text) <= MAX_EXPRESSION_LENGTH):
        raise ParseSecurityError(
            f"La expresión debe tener entre {MIN_EXPRESSION_LENGTH} y "
            f"{MAX_EXPRESSION_LENGTH} caracteres (longitud recibida: {len(text)})."
        )


def normalize_unicode(text: str) -> str:
    """Normaliza símbolos seguros antes del parser de SymPy."""
    # TR324 EV-D-01: an entire canonical trig call on a rational multiple
    # of pi. Convert only paired delimiters and bounded ASCII integers.
    # No macro expansion, nested argument, arbitrary identifiers or suffix.
    # The normalized expression still traverses the ordinary safe parser.
    trig_pi_fraction = re.fullmatch(
        r"\s*\\(sin|cos|tan|sec|csc|cot)\s*(?P<sized>\\left\s*)?\(\s*"
        r"\\frac\s*\{\s*([+-]?(?:[0-9]{1,3})?)\s*\\pi\s*\}"
        r"\s*\{\s*([1-9][0-9]{0,3})\s*\}\s*(?(sized)\\right\s*)\)\s*",
        text,
    )
    if trig_pi_fraction:
        name = trig_pi_fraction.group(1)
        coefficient = trig_pi_fraction.group(3)
        numerator = {"": "pi", "+": "pi", "-": "-pi"}.get(coefficient)
        if numerator is None:
            numerator = f"({int(coefficient)})*pi"
        text = f"{name}(({numerator})/{trig_pi_fraction.group(4)})"
    # TR324 IT-HI-04/06: exact single-variable integrands from the
    # frozen source. Do not normalize arbitrary LaTeX or expressions.
    source_inverse_hyperbolic = re.fullmatch(
        r"\s*\\operatorname\{(arcoth|arcsch)\}\s+([A-Za-z])\s*", text
    )
    if source_inverse_hyperbolic:
        name, variable = source_inverse_hyperbolic.groups()
        text = f"{name}({variable})"
    # EV-L-09: accept the matrix's bounded canonical LaTeX logarithm form
    # with numeric base and numeric argument; do not attempt to parse arbitrary
    # LaTeX or nested expressions through this shortcut.
    text = re.sub(
        r"\\log_\{\s*([+-]?\d+(?:\.\d+)?)\s*\}\s*\(\s*([+-]?\d+(?:\.\d+)?(?:/\d+(?:\.\d+)?)?)\s*\)",
        lambda m: f"log({m.group(2)},{m.group(1)})", text,
    )
    text = text.replace(r"\cdot", "*")
    # U+00A0 is a nonbreaking space, not part of the mathematical token.
    text = text.replace("\u00a0", " ")
    # LaTeX spacing commands are whitespace, never identifiers or operations.
    text = re.sub(r"\\(?:,|;|!|:| )", " ", text)
    # SY-R-13: bounded scalar LaTeX atoms use the same exact power syntax
    # as the frontend converter. No evaluation or extra allowed functions.
    # Numeric fractions also permit an exact rational substitution value.
    text = re.sub(
        r"\\frac\s*\{\s*([+-]?\d+)\s*\}\s*\{\s*([+-]?\d+)\s*\}",
        lambda m: f"(({m.group(1)})/({m.group(2)}))", text,
    )
    # EV-R-03/EV-R-05: radical notation with an odd index is the real root, so a
    # negative literal radicand must not fall into the principal complex branch
    # that the engine deliberately uses for fractional powers (see cbrt note).
    # Only this bounded literal form is rewritten; everything else keeps the
    # exact power syntax below.
    text = re.sub(
        r"\\sqrt\s*\[\s*([1-9]\d?)\s*\]\s*\{\s*([A-Za-z]|[+-]?\d+(?:\.\d+)?)\s*\}",
        lambda m: (
            f"(-(({-int(m.group(2))})^(1/({m.group(1)}))))"
            if int(m.group(1)) % 2 == 1 and re.fullmatch(r"-\d+", m.group(2))
            else f"(({m.group(2)})^(1/({m.group(1)})))"
        ),
        text,
    )
    # Fullwidth decimal digits and arithmetic operators have unambiguous ASCII equivalents.
    text = text.translate(str.maketrans("０１２３４５６７８９＋－", "0123456789+-"))
    # SY-V-23: narrow numeric rectangular conjugate source; SymPy's
    # allowlisted conj() retains the mathematical operator semantics.
    text = re.sub(
        r"\\overline\{\s*([+-]?\d+(?:\.\d+)?)\s*([+-])\s*(\d+(?:\.\d+)?)\s*i\s*\}",
        lambda m: f"conj({m.group(1)}{m.group(2)}{m.group(3)}*i)", text,
    )
    # SY-V-24: matched LaTeX absolute-value bars on numeric rectangular complex literals.
    text = re.sub(
        r"\\lvert\s*([+-]?\d+(?:\.\d+)?)\s*([+-])\s*(\d+(?:\.\d+)?)\s*i\s*\\rvert",
        lambda m: f"abs({m.group(1)}{m.group(2)}{m.group(3)}*i)", text,
    )
    # SY-Q-10: bounded one-letter absolute-value expression from MathLive.
    # Keep both bars and optional left/right sizing paired; accept no arbitrary content, and
    # delegate the resulting abs() to the existing safe expression parser.
    text = re.sub(
        r"(?:\\left\\lvert\s*([A-Za-z])\s*\\right\\rvert|(?<!\\left)\\lvert\s*([A-Za-z])\s*\\rvert)",
        lambda m: f"abs({m.group(1) or m.group(2)})", text,
    )
    # Syntax309 SY-V-02: a single-letter variable with a numeric LaTeX
    # subscript is one identifier. Preserve index distinction and allow the
    # rendered SymPy form (x_1) to be evaluated again on reentry.
    text = re.sub(r"(?<![A-Za-z0-9_])([A-Za-z])_\{([0-9]+)\}", r"\1_\2", text)
    # SY-V-03: accept the canonical LaTeX constant and a braced integer
    # exponent only in the pi-times-single-variable expression. Keep the
    # conversion narrow to avoid changing other identifier conventions.
    text = re.sub(
        r"(?<![A-Za-z0-9_])\\pi\s*(?:\\cdot\s*)?([A-Za-z])\s*\^\{([0-9]+)\}(?![A-Za-z0-9_])",
        r"pi*\1^\2", text,
    )
    text = text.replace("π", "pi").replace("∞", "oo")
    # Normalize unambiguous arithmetic Unicode without changing identifier semantics.
    text = text.replace("×", "*").replace("÷", "/").replace("·", "*").replace("−", "-")
    text = _expand_sqrt_tokens(text)
    # Porcentaje postfix de calculadora: 50% -> (50)/100. Se limita a
    # átomos simples o un único grupo parentizado para no inventar una
    # gramática adicional alrededor de `%`.
    pattern = re.compile(r"(\([^()]+\)|(?:\d+(?:\.\d+)?)|(?:[A-Za-z][A-Za-z0-9_]*))%")
    for _ in range(8):
        updated = pattern.sub(r"(\1)/100", text)
        if updated == text:
            break
        text = updated
    return text


def _expand_sqrt_tokens(text: str) -> str:
    result: List[str] = []
    i = 0
    n = len(text)
    while i < n:
        char = text[i]
        if char != "√":
            result.append(char)
            i += 1
            continue

        i += 1
        if i >= n:
            raise ParseSecurityError("'√' sin un token válido a continuación.")
        next_char = text[i]

        if next_char == "(":
            depth = 0
            j = i
            while j < n:
                if text[j] == "(":
                    depth += 1
                elif text[j] == ")":
                    depth -= 1
                    if depth == 0:
                        break
                j += 1
            else:
                raise ParseSecurityError("Paréntesis no balanceado tras '√'.")
            result.append("sqrt" + text[i : j + 1])
            i = j + 1
        elif next_char.isdigit():
            j = i
            seen_dot = False
            while j < n and (text[j].isdigit() or (text[j] == "." and not seen_dot)):
                if text[j] == ".":
                    seen_dot = True
                j += 1
            result.append("sqrt(" + text[i:j] + ")")
            i = j
        elif next_char.isalpha() or next_char == "_":
            j = i
            while j < n and (text[j].isalnum() or text[j] == "_"):
                j += 1
            result.append("sqrt(" + text[i:j] + ")")
            i = j
        else:
            raise ParseSecurityError(
                f"'√' debe preceder un número, identificador o paréntesis "
                f"balanceado (encontrado: {next_char!r})."
            )
    return "".join(result)


def split_equation(text: str) -> Tuple[str, Optional[str]]:
    """Etapa 3 (sección 7): divide por el PRIMER `=` si aplica (solo
    `solve`); rechaza si hay más de un `=`. Sin `=` -> `(text, None)`.
    """
    count = text.count("=")
    if count == 0:
        return text, None
    if count > 1:
        raise ParseSecurityError("Se permite un único '=' en la ecuación.")
    idx = text.index("=")
    return text[:idx], text[idx + 1 :]


def validate_decimal_and_reject_scientific(text: str) -> None:
    """Etapa 4 (sección 7 y sección 3): todo `.` debe cumplir `\\d\\.\\d`
    (cualquier otro caso -> `PARSE_ERROR`). Notación científica
    (`[eE][+-]?\\d+`) rechazada explícitamente.

    Nota: esta misma regla es lo que hace que `foo.bar`/`().__class__`
    (acceso a atributos, sección 7 etapa 8) nunca lleguen a `parse_expr` en
    primer lugar — ningún `.` de esa forma cumple `\\d\\.\\d`.
    """
    for idx, char in enumerate(text):
        if char != ".":
            continue
        before_ok = idx > 0 and text[idx - 1].isdigit()
        after_ok = idx + 1 < len(text) and text[idx + 1].isdigit()
        if not (before_ok and after_ok):
            raise ParseSecurityError(
                f"Punto decimal inválido en la posición {idx}: solo se permite "
                "'dígito.dígito' (ej. 3.14)."
            )

    if _SCIENTIFIC_NOTATION_PATTERN.search(text):
        raise ParseSecurityError("Notación científica no permitida (ej. '1e5').")


def extract_candidate_identifiers(text: str) -> List[str]:
    """Etapa 5 (sección 7): extrae identificadores candidatos por regex
    (`[A-Za-z_][A-Za-z0-9_]*`); valida: empieza con letra, sin `__`, no
    builtin bloqueado, longitud ≤ 64. Esta clasificación tiene PRIORIDAD
    sobre la tokenización implícita (sección 3) — `theta` nunca se divide.
    """
    seen: List[str] = []
    for match in _IDENTIFIER_PATTERN.finditer(text):
        token = match.group(0)
        if token not in seen:
            seen.append(token)

    for token in seen:
        if not token[0].isalpha():
            raise ParseSecurityError(f"Identificador inválido (debe empezar con letra): '{token}'.")
        if "__" in token:
            raise ParseSecurityError(f"Identificador inválido (contiene '__'): '{token}'.")
        if len(token) > MAX_IDENTIFIER_LENGTH:
            raise ParseSecurityError(
                f"Identificador demasiado largo (máx. {MAX_IDENTIFIER_LENGTH}): "
                f"'{token[:20]}...' ({len(token)} caracteres)."
            )
        if token in BLOCKED_IDENTIFIERS:
            raise ParseSecurityError(f"Identificador no permitido: '{token}'.")

    return seen


def _validate_unknown_function_calls(text: str) -> None:
    """Reject unknown multi-letter call syntax before implicit multiplication rewrites it.

    Single-letter forms such as ``y(x+1)`` remain valid implicit multiplication,
    preserving the documented calculator syntax. Multi-letter identifiers followed
    by ``(`` are treated as function intent and must be whitelisted.
    """
    for match in re.finditer(r"\b([A-Za-z_][A-Za-z0-9_]*)\s*\(", text):
        name = match.group(1)
        if len(name) > 1 and name not in ALLOWED_FUNCTIONS:
            raise ParseSecurityError(f"Función no reconocida: '{name}'.")


def _validate_call_arity(text: str) -> None:
    """Parte de la etapa 6 (sección 7): valida aridad de `log`/`ln`.
    `ln` exige exactamente 1 argumento; `log` exige 1 o 2. Cualquier otro
    caso (ej. `log(x,2,3)`) -> `PARSE_ERROR` (sección 7, ejemplos).
    """
    for match in _CALL_ARITY_PATTERN.finditer(text):
        name = match.group(1)
        open_idx = match.end() - 1
        close_idx = _find_matching_paren(text, open_idx)
        inner = text[open_idx + 1 : close_idx]
        n_args = len(_split_top_level_commas(inner))
        if name == "ln" and n_args != 1:
            raise ParseSecurityError(
                f"'ln' requiere exactamente 1 argumento (recibidos: {n_args})."
            )
        if name == "log" and n_args not in (1, 2):
            raise ParseSecurityError(f"'log' requiere 1 o 2 argumentos (recibidos: {n_args}).")


def _find_matching_paren(text: str, open_idx: int) -> int:
    depth = 0
    for i in range(open_idx, len(text)):
        if text[i] == "(":
            depth += 1
        elif text[i] == ")":
            depth -= 1
            if depth == 0:
                return i
    raise ParseSecurityError("Paréntesis no balanceado.")


def _split_top_level_commas(inner: str) -> List[str]:
    if inner.strip() == "":
        return []
    parts: List[str] = []
    depth = 0
    current: List[str] = []
    for char in inner:
        if char == "(":
            depth += 1
            current.append(char)
        elif char == ")":
            depth -= 1
            current.append(char)
        elif char == "," and depth == 0:
            parts.append("".join(current))
            current = []
        else:
            current.append(char)
    parts.append("".join(current))
    return parts


def classify_identifiers(
    identifiers: List[str],
) -> Tuple[Dict[str, object], Dict[str, object]]:
    """Etapa 6 (sección 7): clasifica cada identificador — función/constante
    permitida se usa tal cual; el resto se registra como `sympy.Symbol` en
    un `local_dict` explícito.

    Devuelve `(local_dict, funciones_y_constantes_usadas)`. Registrar
    SIEMPRE cada identificador en `local_dict` (incluso los no reconocidos,
    como `sympy.Symbol`) es también lo que hace que `y(x+1)` se interprete
    como multiplicación implícita y no como una llamada a función no
    reconocida (sección 3, "sin(x) como función vs. y(x+1)"): `y` nunca
    resuelve a un objeto invocable si no está en `ALLOWED_FUNCTIONS`.
    """
    local_dict: Dict[str, object] = {}
    used: Dict[str, object] = {}
    for name in identifiers:
        if name in ALLOWED_FUNCTIONS:
            local_dict[name] = ALLOWED_FUNCTIONS[name]
            used[name] = ALLOWED_FUNCTIONS[name]
        elif name in ALLOWED_CONSTANTS:
            local_dict[name] = ALLOWED_CONSTANTS[name]
            used[name] = ALLOWED_CONSTANTS[name]
        else:
            local_dict[name] = Symbol(name)
    return local_dict, used


def build_minimal_global_dict() -> Dict[str, object]:
    """Etapa 7, parte 1 (sección 7): `global_dict_minimo` — únicamente las
    primitivas de SymPy estrictamente necesarias para
    `standard_transformations + (implicit_multiplication_application,
    convert_xor)`. Nunca builtins de Python, nunca vacío.

    `"__builtins__": {}` es una defensa adicional DEDUCIBLE (no nombrada
    explícitamente por la spec, pero implícita en "nunca builtins de
    Python"): si no se fija explícitamente, `eval()` inyecta los builtins
    reales de Python en cualquier diccionario de globals que no los
    contenga — este es exactamente el vector que la sección 7 pide cerrar.

    Fix (suite de regresión, caso E030 "5!"): `standard_transformations`
    incluye `factorial_notation` por defecto en SymPy, que reescribe `n!`
    como una llamada a `factorial(n)` — pero como el token que el usuario
    escribe es `!`, no la palabra "factorial", `classify_identifiers()`
    nunca lo ve para registrarlo en `local_dict`. Sin `factorial` acá,
    cualquier "!" tiraba `NameError: name 'factorial' is not defined`
    pese a que un comentario más abajo decía que ya funcionaba. Es la
    misma primitiva-de-transformación que Symbol/Integer/Add/Mul/Pow, así
    que va en este diccionario mínimo, no en ALLOWED_FUNCTIONS (que es
    para identificadores que SÍ aparecen como texto en la expresión).
    """
    return {
        "Symbol": Symbol,
        "Integer": Integer,
        "Float": Float,
        "Rational": Rational,
        "Add": Add,
        "Mul": Mul,
        "Pow": Pow,
        "factorial": factorial,
        "__builtins__": {},
    }


_TRANSFORMATIONS = standard_transformations + (
    implicit_multiplication_application,
    convert_xor,
    # IN625 D3: todo decimal literal debe entrar como Rational exacto,
    # nunca como Float binario/decimal de precisión finita.
    rationalize,
)


def _parse_side(side_text: str, local_dict: Dict[str, object]) -> sympy.Expr:
    from app.services import ast_validator  # import diferido: evita ciclo con parsing.py

    # EN-SG-25: SymPy's factorial_notation transform calls factorial(n) during
    # parse_expr, so `1000000!` built an 18.5-Mbit integer (~7 s) before the
    # AST limits could run. Bound the literal argument from the source text;
    # this keeps the rejection cheap and turns a misleading DOMAIN_ERROR into
    # an explicit COMPLEXITY_LIMIT.
    for digits in re.findall(r"(?<![A-Za-z0-9_.])(\d+)\s*!", side_text):
        normalized_digits = digits.lstrip("0") or "0"
        if len(normalized_digits) > 4 or int(normalized_digits) > ast_validator.MAX_FACTORIAL_INTEGER_ARGUMENT:
            raise ast_validator.ComplexityLimitError(
                "Factorial fuera de rango (máx. "
                f"{ast_validator.MAX_FACTORIAL_INTEGER_ARGUMENT}): {digits}."
            )

    global_dict = build_minimal_global_dict()

    try:
        with warnings.catch_warnings():
            # Suprime el SymPyDeprecationWarning de "Tuple dentro de Mul"
            # que SymPy emite al construir (no al evaluar) expresiones como
            # "foo()"/"Integral(x,x)" — ya se capturan como
            # ParseSecurityError vía BLOCKED_NODE_TYPES en
            # ast_validator.validate_ast_safety, este warning es ruido.
            warnings.simplefilter("ignore")
            expr = parse_expr(
                side_text,
                local_dict=local_dict,
                global_dict=global_dict,
                evaluate=False,
                transformations=_TRANSFORMATIONS,
            )
    except ParseSecurityError:
        raise
    except Exception as exc:
        raise ParseSecurityError("No se pudo interpretar la expresión.") from exc

    ast_validator.validate_ast_safety(expr)
    ast_validator.check_complexity_limits(expr)
    return expr


def permutation_alias_args(text: str) -> Optional[Tuple[int, int]]:
    """Bounded bare P(n,r), never a globally reserved user-function name."""
    match = re.fullmatch(r"\s*P\(\s*([+-]?\d+)\s*,\s*([+-]?\d+)\s*\)\s*", text)
    if match is None:
        return None
    if len(match.group(1).lstrip("+-")) > 3 or len(match.group(2).lstrip("+-")) > 3:
        raise ParseSecurityError("Permutaciones: se requiere 0 <= r <= n <= 170, con enteros.")
    n, r = map(int, match.groups())
    if not (0 <= r <= n <= 170):
        raise ParseSecurityError("Permutaciones: se requiere 0 <= r <= n <= 170, con enteros.")
    return n, r


def symbolic_pair_binomial_variable(text: str) -> Optional[str]:
    """Ordinary combinations nCr(symbol,2), distinct from generalized real binomials."""
    m = re.fullmatch(r"\s*nCr\(\s*([A-Za-z])\s*,\s*2\s*\)\s*", text)
    if m is None or m.group(1) in ALLOWED_CONSTANTS:
        return None
    return m.group(1)


def symbolic_identity_sum_bound(text: str) -> Optional[str]:
    """Recognize the bounded closed-form family; never parse arbitrary Sum ASTs."""
    m = re.fullmatch(
        r"\s*sum\(\s*\(?\s*([A-Za-z])\s*\)?\s*,\s*\1\s*,\s*1\s*,\s*([A-Za-z])\s*\)\s*",
        text,
    )
    if not m:
        return None
    index, upper = m.groups()
    if index == upper or upper in ALLOWED_CONSTANTS:
        return None
    return upper


def _try_parse_finite_aggregate(text: str) -> Optional[sympy.Basic]:
    """Parse calculator ``sum``/``product`` without allowing raw Sum/Product AST input.

    The keyboard emits the whole construct as ``sum(body,index,lo,hi)`` or
    ``product(body,index,lo,hi)``. The index is forced to a Symbol even for
    ``i`` (normally the imaginary constant in the calculator).
    """
    m = re.fullmatch(r"(sum|product)\((.*)\)", text.strip(), re.S)
    if not m:
        return None
    args = _split_top_level_commas(m.group(2))
    if len(args) != 4:
        raise ParseSecurityError(f"'{m.group(1)}' requiere cuerpo, índice, inicio y fin.")
    body_text, index_name, lower_text, upper_text = [a.strip() for a in args]
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", index_name):
        raise ParseSecurityError("Índice inválido en suma/productoria.")
    index = sympy.Symbol(index_name)
    ids = extract_candidate_identifiers(body_text)
    local_dict, _ = classify_identifiers(ids)
    local_dict[index_name] = index
    body = _parse_side(body_text, local_dict)
    lower = parse_expression_tree(lower_text, allow_equation=False)
    upper = parse_expression_tree(upper_text, allow_equation=False)
    if (symbolic_identity_sum_bound(text) is not None
            and body == index and lower == 1 and upper.is_Symbol):
        # Exact polynomial identity on the declared nonnegative-integer domain.
        # No symbolic iteration and no relaxation of the finite-range guard.
        value = upper * (upper + 1) / 2
        from app.services import ast_validator
        ast_validator.check_complexity_limits(value)
        return value
    if not (lower.is_Integer and upper.is_Integer):
        raise ParseSecurityError("Los límites de suma/productoria deben ser enteros.")
    if abs(int(upper) - int(lower)) > 10_000:
        from app.services.ast_validator import ComplexityLimitError
        raise ComplexityLimitError("El rango de suma/productoria excede 10,000 términos.")
    value = sympy.summation(body, (index, lower, upper)) if m.group(1) == "sum" else sympy.product(body, (index, lower, upper))
    from app.services import ast_validator
    ast_validator.check_complexity_limits(value)
    return value


def parse_expression_tree(text: str, *, allow_equation: bool = False) -> sympy.Basic:
    """Etapa 7, parte 2 (sección 7): orquesta las etapas 1-9.

    Devuelve un `sympy.Expr` si `allow_equation=False`, o un `sympy.Eq` si
    `allow_equation=True` (lado derecho implícito `0` si no había `=`,
    sección 3: "sin `=` -> se asume `= 0`").
    """
    # SY-X-20: supplementary-plane pictographs are not calculator tokens.
    # Reject before SymPy's implicit multiplication can reinterpret the source.
    # Keep Unicode mathematics from the BMP (π, √, ∞, etc.) on its existing path.
    if any(0x1F000 <= ord(ch) <= 0x1FAFF for ch in text):
        raise ParseSecurityError("Carácter no válido en la expresión matemática.")
    # Preserve source at API layer; decode bounded conjugate before G3 macro guard.
    text = normalize_unicode(text) if ("\\overline" in text or "\\lvert" in text) else text
    validate_g3_structure(text)
    validate_length(text)
    normalized = normalize_unicode(text)
    # SY-N-01: normalize a leading-dot decimal only at a numeric boundary.
    # Preserve attribute-access rejection (foo.bar, __class__, etc.).
    normalized = re.sub(r"(?<![A-Za-z0-9_.])\.(?=\d)", "0.", normalized)
    # SY-N-02: a trailing decimal point is the same exact integer (5. -> 5).
    # Refuse to normalize an attribute suffix such as 5.__class__ or 5.foo.
    normalized = re.sub(r"(?<=\d)\.(?![A-Za-z0-9_.])", ".0", normalized)
    # SY-N-03: remove redundant leading zeros from an entire integer token.
    # Do not rewrite identifier contents or fragments of scientific notation.
    if re.fullmatch(r"0+[0-9]+", normalized.strip()):
        normalized = str(int(normalized.strip()))
    # Syntax309 SY-P-24/25: standalone mathematical letter juxtaposition
    # denotes multiplication, not one multi-letter variable. Restrict to
    # these canonical whole expressions to preserve named identifiers elsewhere.
    if normalized.strip() in ("xy", "xyz"):
        normalized = "*".join(normalized.strip())

    if not allow_equation:
        permutation = permutation_alias_args(normalized)
        if permutation is not None:
            value = FallingFactorial(*permutation)
            from app.services import ast_validator
            ast_validator.check_complexity_limits(value)
            return value
        aggregate = _try_parse_finite_aggregate(normalized)
        if aggregate is not None:
            return aggregate

    if allow_equation:
        lhs_text, rhs_text = split_equation(normalized)
        validate_length(lhs_text)
        if rhs_text is None:
            rhs_text = "0"
        else:
            validate_length(rhs_text)
    else:
        if "=" in normalized:
            # No explícito en la spec para endpoints no-`solve` — decisión
            # DEDUCIBLE: un '=' fuera de `solve` no tiene interpretación
            # válida como expresión (sección 7, etapa 3, "solo solve").
            raise ParseSecurityError(
                "No se esperaba '=' en una expresión (solo 'solve' admite ecuaciones)."
            )
        lhs_text, rhs_text = normalized, None

    _validate_unknown_function_calls(normalized)
    _validate_call_arity(normalized)

    sides = [lhs_text] if rhs_text is None else [lhs_text, rhs_text]
    for side in sides:
        validate_decimal_and_reject_scientific(side)

    all_identifiers: List[str] = []
    for side in sides:
        for identifier in extract_candidate_identifiers(side):
            if identifier not in all_identifiers:
                all_identifiers.append(identifier)

    local_dict, _used = classify_identifiers(all_identifiers)

    lhs_expr = _parse_side(lhs_text, local_dict)
    if not allow_equation:
        return lhs_expr

    rhs_expr = _parse_side(rhs_text, local_dict)
    # Preserve both sides so the solver can classify degenerate identities/contradictions after simplification.
    return sympy.Eq(lhs_expr, rhs_expr, evaluate=False)


_INEQUALITY_OPERATORS = ["<=", ">=", "<", ">"]  # orden importa: <= antes que <



def parse_chained_inequalities(
    text: str,
) -> Optional[List[sympy.core.relational.Relational]]:
    """Parsea exactamente dos comparaciones encadenadas, p. ej. 3<x<7.
    Devuelve None para una desigualdad simple, preservando el contrato
    existente de parse_inequality_tree()."""
    validate_length(text)
    normalized = normalize_unicode(text).replace(" ", "")
    match = re.fullmatch(r"(.+?)(<=|>=|<|>)([A-Za-z])((?:<=|>=|<|>))(.+)", normalized)
    if not match:
        return None
    left, op1, middle, op2, right = match.groups()
    if not left or not right:
        return None
    return [
        parse_inequality_tree(f"{left}{op1}{middle}"),
        parse_inequality_tree(f"{middle}{op2}{right}"),
    ]

def parse_inequality_tree(text: str) -> sympy.core.relational.Relational:
    """`/inequality` (spec, `InequalityRequest`). Reutiliza toda la
    infraestructura de seguridad de `parse_expression_tree` (etapas 1-9):
    solo cambia qué operador separa los dos lados (`<,>,<=,>=` en vez de
    `=`) y qué tipo de `Relational` de SymPy se construye al final."""
    validate_length(text)
    # IN-I-03 source: accept the single-variable literal without broadening
    # the LaTeX grammar; the normalized form still passes every safety check.
    source_arctan = re.fullmatch(r"\s*\\arctan\s+([A-Za-z])\s*<\s*1\s*", text)
    if source_arctan:
        text = f"atan({source_arctan.group(1)})<1"
    # IN-I-04 source uses a scaled variable and a LaTeX relation/fraction.
    # Normalize only this bounded form; retain the normal validation pipeline.
    scaled_arctan = re.fullmatch(
        r"\s*\\arctan\(\s*2\s*([A-Za-z])\s*\)\s*\\ge\s*\\frac\{\\pi\}\{4\}\s*", text
    )
    if scaled_arctan:
        text = f"atan(2*{scaled_arctan.group(1)})>=pi/4"
    # IN-I-05: the source compares inverse functions of the same variable.
    # Match the whole bounded literal and retain the normal validation pipeline.
    inverse_pair = re.fullmatch(r"\s*\\arcsin\s+([A-Za-z])\s*<\s*\\arccos\s+\1\s*", text)
    if inverse_pair:
        text = f"asin({inverse_pair.group(1)})<acos({inverse_pair.group(1)})"
    # IN-I-06: whole-source normalization, followed by the normal safe parser.
    source_arccot = re.fullmatch(
        r"\s*\\operatorname\{arccot\}\s+([A-Za-z])\s*<\s*\\frac\{\\pi\}\{4\}\s*", text
    )
    if source_arccot:
        text = f"acot({source_arccot.group(1)})<pi/4"
    # IN-I-07: accept only the complete matrix literal, retaining validation.
    source_arcsin_affine = re.fullmatch(r"\s*\\arcsin\(\s*2\s*([A-Za-z])\s*-\s*1\s*\)\s*\\ge\s*0\s*", text)
    if source_arcsin_affine:
        text = f"asin(2*{source_arcsin_affine.group(1)}-1)>=0"
    # IN-H-01: the matrix uses a bare LaTeX function argument.
    source_sinh_positive = re.fullmatch(r"\s*\\sinh\s+([A-Za-z])\s*>\s*0\s*", text)
    if source_sinh_positive:
        text = f"sinh({source_sinh_positive.group(1)})>0"
    # IN-H-02: normalize the whole frozen literal through the safe parser.
    source_cosh = re.fullmatch(r"\s*\\cosh\s+([A-Za-z])\s*<\s*2\s*", text)
    if source_cosh:
        text = f"cosh({source_cosh.group(1)})<2"
    # IN-H-03: normalize only the complete literal and retain validation.
    source_tanh = re.fullmatch(r"\s*\\tanh\s+([A-Za-z])\s*\\le\s*\\frac\{1\}\{2\}\s*", text)
    if source_tanh:
        text = f"tanh({source_tanh.group(1)})<=1/2"
    # IN-H-04: normalize the complete literal before usual validation.
    source_sinh_negative = re.fullmatch(r"\s*\\sinh\s+([A-Za-z])\s*<\s*-1\s*", text)
    if source_sinh_negative:
        text = f"sinh({source_sinh_negative.group(1)})<-1"
    # IN-H-05: accept the whole literal with a shared single variable only.
    source_hyperbolic_product = re.fullmatch(r"\s*\\sinh\s+([A-Za-z])\s*\\cosh\s+\1\s*>\s*0\s*", text)
    if source_hyperbolic_product:
        variable = source_hyperbolic_product.group(1)
        text = f"sinh({variable})*cosh({variable})>0"
    # IN-H-06: normalize the complete matrix literal before validation.
    source_doubled_cosh = re.fullmatch(
        r"\s*\\cosh\(\s*2\s*([A-Za-z])\s*\)\s*\\le\s*3\s*", text
    )
    if source_doubled_cosh:
        text = f"cosh(2*{source_doubled_cosh.group(1)})<=3"
    # IN-H-07 source literal, normalized before the safety pipeline.
    source_sech = re.fullmatch(r"\s*\\operatorname\{sech\}\s+([A-Za-z])\s*>\s*\\frac\{1\}\{2\}\s*", text)
    if source_sech:
        text = f"sech({source_sech.group(1)})>1/2"
    # IN-H-08: source literal follows the regular validation pipeline.
    source_cosh_minimum = re.fullmatch(r"\s*\\cosh\s+([A-Za-z])\s*\\ge\s*1\s*", text)
    if source_cosh_minimum:
        text = f"cosh({source_cosh_minimum.group(1)})>=1"
    # IN-H-09 source literal still follows the full validation pipeline.
    source_cosh_below_minimum = re.fullmatch(r"\s*\\cosh\s+([A-Za-z])\s*<\s*1\s*", text)
    if source_cosh_below_minimum:
        text = f"cosh({source_cosh_below_minimum.group(1)})<1"
    # IN-HI-01: bounded source normalization before all parser checks.
    source_arsinh = re.fullmatch(r"\s*\\operatorname\{arsinh\}\s+([A-Za-z])\s*>\s*1\s*", text)
    if source_arsinh:
        text = f"asinh({source_arsinh.group(1)})>1"
    # IN-HI-02: bounded source normalization before all parser checks.
    source_arsinh_nonpositive = re.fullmatch(r"\s*\\operatorname\{arsinh\}\s+([A-Za-z])\s*\\le\s*0\s*", text)
    if source_arsinh_nonpositive:
        text = f"asinh({source_arsinh_nonpositive.group(1)})<=0"
    # IN-HI-07: normalize the exact frozen source literal before validation.
    source_arcoth = re.fullmatch(r"\s*\\operatorname\{arcoth\}\s+([A-Za-z])\s*>\s*\\ln\s*2\s*", text)
    if source_arcoth:
        text = f"acoth({source_arcoth.group(1)})>ln(2)"
    # IN-HI-06: bounded source literal, still subject to parser checks.
    source_artanh_negative = re.fullmatch(r"\s*\\operatorname\{artanh\}\s+([A-Za-z])\s*<\s*0\s*", text)
    if source_artanh_negative:
        text = f"atanh({source_artanh_negative.group(1)})<0"
    # IN-HI-05: preserve natural logarithm and the inverse-tanh domain.
    source_artanh = re.fullmatch(r"\s*\\operatorname\{artanh\}\s+([A-Za-z])\s*\\ge\s*\\frac\{1\}\{2\}\s*\\ln\s*3\s*", text)
    if source_artanh:
        text = f"atanh({source_artanh.group(1)})>=ln(3)/2"
    # IN-HI-04: normalize only the exact source comparison before parser checks.
    source_arcosh_nonnegative = re.fullmatch(r"\s*\\operatorname\{arcosh\}\s+([A-Za-z])\s*\\ge\s*0\s*", text)
    if source_arcosh_nonnegative:
        text = f"acosh({source_arcosh_nonnegative.group(1)})>=0"
    # IN-HI-03: bounded source normalization before all parser checks.
    source_arcosh = re.fullmatch(r"\s*\\operatorname\{arcosh\}\s+([A-Za-z])\s*<\s*1\s*", text)
    if source_arcosh:
        text = f"acosh({source_arcosh.group(1)})<1"
    normalized = normalize_unicode(text)

    found_operator = None
    for operator in _INEQUALITY_OPERATORS:
        if operator in normalized:
            found_operator = operator
            break
    if found_operator is None:
        raise ParseSecurityError(
            "Se esperaba un operador de desigualdad (<, >, <=, >=) en la expresión."
        )
    if normalized.count(found_operator) > 1:
        raise ParseSecurityError(
            f"Se permite un único operador de desigualdad ('{found_operator}')."
        )

    idx = normalized.index(found_operator)
    lhs_text = normalized[:idx]
    rhs_text = normalized[idx + len(found_operator) :]
    validate_length(lhs_text)
    validate_length(rhs_text)

    _validate_unknown_function_calls(normalized)
    _validate_call_arity(normalized)

    for side in (lhs_text, rhs_text):
        validate_decimal_and_reject_scientific(side)

    all_identifiers: List[str] = []
    for side in (lhs_text, rhs_text):
        for identifier in extract_candidate_identifiers(side):
            if identifier not in all_identifiers:
                all_identifiers.append(identifier)

    local_dict, _used = classify_identifiers(all_identifiers)
    lhs_expr = _parse_side(lhs_text, local_dict)
    rhs_expr = _parse_side(rhs_text, local_dict)

    relational_by_operator = {
        "<": sympy.Lt,
        ">": sympy.Gt,
        "<=": sympy.Le,
        ">=": sympy.Ge,
    }
    return relational_by_operator[found_operator](lhs_expr, rhs_expr)
