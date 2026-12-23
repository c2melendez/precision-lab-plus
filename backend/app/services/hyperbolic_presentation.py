import sympy


def _exact_real_hyperbolic_display(expr):
    """Normalize exact scalar hyperbolic forms without changing evaluation.

    Only a bare function with an exact, bounded rational argument (or ln of
    one) is eligible. Leave symbols, decimals, complex branches, poles and
    expensive radicals to the existing presentation path.
    """
    f = expr.func
    if len(expr.args) != 1:
        return expr
    arg = expr.args[0]
    direct = (sympy.sinh, sympy.cosh, sympy.tanh, sympy.csch, sympy.sech, sympy.coth)
    inverse = (sympy.asinh, sympy.acosh, sympy.atanh, sympy.acsch, sympy.asech, sympy.acoth)
    log_sign = -1 if arg.could_extract_minus_sign() else 1
    log_arg = -arg if log_sign == -1 else arg
    if f in direct and log_arg.func == sympy.log and len(log_arg.args) == 1:
        q = log_arg.args[0]
        if not isinstance(q, sympy.Rational) or q <= 0:
            return expr
        if max(abs(int(q.p)).bit_length(), int(q.q).bit_length()) > 64:
            return expr
        if log_sign == -1:
            q = 1/q
        sh, ch = (q - 1/q)/2, (q + 1/q)/2
        if f in (sympy.csch, sympy.coth) and sh == 0:
            return expr
        return {sympy.sinh: lambda: sh, sympy.cosh: lambda: ch,
                sympy.tanh: lambda: sh/ch, sympy.csch: lambda: 1/sh,
                sympy.sech: lambda: 1/ch, sympy.coth: lambda: ch/sh}[f]()
    if f not in inverse or not isinstance(arg, sympy.Rational):
        return expr
    q = arg
    # Bound only this optional display rewrite; no input is rejected here.
    if max(abs(int(q.p)).bit_length(), int(q.q).bit_length()) > 16:
        return expr
    if f == sympy.acsch:
        if q == 0:
            return expr
        f, q = sympy.asinh, 1/q
    elif f == sympy.asech:
        if not 0 < q <= 1:
            return expr
        f, q = sympy.acosh, 1/q
    elif f == sympy.acoth:
        if abs(q) <= 1:
            return expr
        f, q = sympy.atanh, 1/q
    if f == sympy.asinh:
        a = abs(q)
        return sympy.sign(q)*sympy.log(a + sympy.sqrt(a*a + 1))
    if f == sympy.acosh and q >= 1:
        return sympy.log(q + sympy.sqrt(q*q - 1))
    if f == sympy.atanh and abs(q) < 1:
        return sympy.log((1+q)/(1-q))/2
    return expr
