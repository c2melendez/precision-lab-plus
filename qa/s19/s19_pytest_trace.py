"""Persist pytest phase checkpoints during a bounded S19 diagnostic."""

from contextlib import contextmanager
from datetime import datetime, timezone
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

    checkpoint("start")
    try:
        yield
    finally:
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


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(config, items):
    nodeid = os.environ.get("S19_CASE_NODEID")
    expected_mutant = os.environ.get("S19_EXPECTED_MUTANT")
    if not nodeid or os.environ.get("MUTANT_UNDER_TEST") != expected_mutant:
        return
    selected = [item for item in items if item.nodeid == nodeid]
    if len(selected) != 1:
        raise pytest.UsageError(f"S19 expected one natively selected item for {nodeid}")
    deselected = [item for item in items if item.nodeid != nodeid]
    config.hook.pytest_deselected(items=deselected)
    items[:] = selected
