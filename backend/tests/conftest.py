"""Opt-in cursor progress oracle for the native S19 candidate gate."""

import ast
import inspect
import os
import sys
import textwrap
from functools import lru_cache
from threading import local

import pytest


@lru_cache(maxsize=None)
def _outer_loop_line(body):
    lines, start = inspect.getsourcelines(body)
    definition = ast.parse(textwrap.dedent("".join(lines))).body[0]
    return next(
        (start + loop.body[0].lineno - 1 for loop in definition.body
         if isinstance(loop, ast.While)),
        None,
    )


@pytest.fixture(autouse=True)
def _s19_sqrt_cursor_progress():
    if os.environ.get("S19_SQRT_CURSOR_ORACLE") != "1":
        yield
        return

    from app.services import parsing

    monitoring = sys.monitoring
    events = monitoring.events
    tool = next((i for i in (3, 4) if monitoring.get_tool(i) is None), None)
    assert tool is not None, "No free Python monitoring tool ID for the S19 oracle"
    outer_lines = {}
    cursors = local()

    def start(code, _offset):
        name = code.co_name
        if name != "_expand_sqrt_tokens" and not name.startswith("x__expand_sqrt_tokens__mutmut_"):
            return
        frame = sys._getframe(1)
        if frame.f_globals is not vars(parsing):
            return
        body = frame.f_globals.get(name)
        if body is None or body.__code__ is not code:
            body = inspect.unwrap(parsing._expand_sqrt_tokens)
        if body.__code__ is not code:
            return
        if code not in outer_lines:
            outer_lines[code] = _outer_loop_line(body)
        if outer_lines[code] is not None:
            cursors.previous = None
            monitoring.set_local_events(tool, code, events.LINE)

    def line(code, number):
        if number == outer_lines[code]:
            cursor = sys._getframe(1).f_locals["i"]
            previous = cursors.previous
            assert previous is None or cursor > previous, (
                f"Square-root scanner cursor did not advance: {previous} -> {cursor}"
            )
            cursors.previous = cursor

    monitoring.use_tool_id(tool, "s19-sqrt-progress")
    try:
        monitoring.register_callback(tool, events.PY_START, start)
        monitoring.register_callback(tool, events.LINE, line)
        monitoring.set_events(tool, events.PY_START)
        yield
    finally:
        monitoring.set_events(tool, 0)
        for code, line_number in outer_lines.items():
            if line_number is not None:
                monitoring.set_local_events(tool, code, 0)
        monitoring.register_callback(tool, events.LINE, None)
        monitoring.register_callback(tool, events.PY_START, None)
        monitoring.free_tool_id(tool)
