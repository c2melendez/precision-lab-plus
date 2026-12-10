"""Persist pytest phase checkpoints and Python stacks during a bounded S19 diagnostic."""

from contextlib import contextmanager
from datetime import datetime, timezone
import faulthandler
import json
import os
from pathlib import Path
import resource

import pytest


@contextmanager
def phase_trace(item, phase):
    directory = Path(os.environ["S19_TRACE_DIR"])
    pid = os.getpid()
    mutant = os.environ.get("MUTANT_UNDER_TEST")
    events = directory / f"pytest-{pid}.jsonl"
    stacks = directory / f"stacks-{pid}.txt"

    def checkpoint(event):
        row = {
            "event": event,
            "time": datetime.now(timezone.utc).isoformat(),
            "rss_peak_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            "nodeid": item.nodeid,
            "phase": phase,
            "pid": pid,
            "mutant": mutant,
        }
        with events.open("a", encoding="utf-8") as output:
            output.write(json.dumps(row) + "\n")

    with stacks.open("a", encoding="utf-8") as output:
        checkpoint("start")
        output.write(f"{phase} {item.nodeid}\n")
        output.flush()
        faulthandler.dump_traceback_later(2.0, repeat=True, file=output)
        try:
            yield
        finally:
            faulthandler.cancel_dump_traceback_later()
            checkpoint("end")


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_setup(item):
    with phase_trace(item, "setup"):
        yield


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_call(item):
    with phase_trace(item, "call"):
        yield


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_teardown(item):
    with phase_trace(item, "teardown"):
        yield
