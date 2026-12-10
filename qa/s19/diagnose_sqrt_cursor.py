"""Measure cursor progress in the pinned Mutmut 15 body without completing it."""

import ast
import difflib
import json
from pathlib import Path
import sys


class ProbeStop(Exception):
    """Stop the diagnostic before repeating a non-progressing loop."""


def function(path, name):
    tree = ast.parse(path.read_text(), filename=str(path))
    return next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == name)


def case_rows(path):
    test = function(path, "test_s19_sqrt_literal_token_oracles")
    params = next(d for d in test.decorator_list if isinstance(d, ast.Call)
                  and isinstance(d.func, ast.Attribute) and d.func.attr == "parametrize")
    values = ast.literal_eval(params.args[1])
    labels = ast.literal_eval(next(k.value for k in params.keywords if k.arg == "ids"))
    return dict(zip(labels, values, strict=True))


def run_probe(node, filename, namespace, source):
    outer, = [statement for statement in node.body if isinstance(statement, ast.While)]
    inner = [n for n in ast.walk(outer) if isinstance(n, ast.While) and n is not outer]
    cursors = {outer.body[0].lineno: ("outer", "i")}
    cursors.update({loop.body[0].lineno: ("inner", "j") for loop in inner})
    tree = ast.Module(body=[node], type_ignores=[])
    namespace = dict(namespace)
    exec(compile(tree, filename, "exec"), namespace)
    call = namespace[node.name]
    previous = {}
    passes = []
    stopped = None
    ticks = 0

    def trace(frame, event, arg):
        nonlocal ticks, stopped
        if frame.f_code is not call.__code__:
            return None
        if event != "line":
            return trace
        ticks += 1
        if ticks > 50 + 100 * len(source):
            stopped = {"reason": "line_budget", "line": frame.f_lineno}
            raise ProbeStop
        if frame.f_lineno not in cursors:
            return trace
        loop, cursor = cursors[frame.f_lineno]
        state = frame.f_locals
        current = state[cursor]
        key = (frame.f_lineno, len(passes)) if loop == "inner" else (frame.f_lineno, 0)
        point = {"loop": loop, "cursor": cursor, "line": frame.f_lineno,
                 "value": current, "result_items": len(state["result"])}
        if key in previous and current <= previous[key]["value"]:
            stopped = {"reason": "cursor_not_advancing", "previous": previous[key], "current": point}
            raise ProbeStop
        previous[key] = point
        if loop == "outer":
            passes.append(point)
        return trace

    original_trace = sys.gettrace()
    sys.settrace(trace)
    try:
        output = call(source)
    except ProbeStop:
        output = None
    finally:
        sys.settrace(original_trace)
    return {"completed": stopped is None, "output": output, "outer_entries": passes,
            "stop": stopped, "line_events": ticks}


def main():
    from app.services import parsing

    root, destination = map(Path, sys.argv[1:])
    clean_path = root / "app/services/parsing.py"
    generated_path = root / "mutants/app/services/parsing.py"
    clean = function(clean_path, "_expand_sqrt_tokens")
    variant = function(generated_path, "x__expand_sqrt_tokens__mutmut_15")
    diff = list(difflib.unified_diff(
        [ast.unparse(n) + "\n" for n in clean.body],
        [ast.unparse(n) + "\n" for n in variant.body],
        fromfile="clean", tofile="mutant-15",
    ))
    if not diff:
        raise ValueError("Generated mutant body matches the clean implementation")
    cases = case_rows(root / "tests/test_parsing.py")
    results = {}
    for case in ("multiletter", "decimal-zero", "fractional", "ordinary"):
        source, expected = cases[case]
        control = run_probe(clean, str(clean_path), vars(parsing), source)
        observed = run_probe(variant, str(generated_path), vars(parsing), source)
        if control["output"] != expected or not control["completed"]:
            raise ValueError(f"Clean control differs from the pinned oracle: {case}")
        if (case == "ordinary") != observed["completed"]:
            raise ValueError(f"Unexpected mutant termination: {case}")
        if case == "ordinary" and observed["output"] != expected:
            raise ValueError("Ordinary contrast changed the oracle output")
        if case != "ordinary" and observed["stop"]["reason"] != "cursor_not_advancing":
            raise ValueError(f"Line budget reached before identifying a cursor defect: {case}")
        control.pop("output")
        observed.pop("output")
        results[case] = {"clean": control, "mutant": observed}
    result = {"authority": "DIAGNOSTIC_ONLY", "body_diff": "".join(diff), "cases": results}
    destination.write_text(json.dumps(result, indent=2) + "\n")
    for case, pair in results.items():
        print(case, pair["mutant"]["stop"] or "completed")


if __name__ == "__main__":
    main()
