"""Observe native pytest calls from outside Mutmut and persist diagnostic memory cutoffs."""

import argparse
import json
import os
from pathlib import Path
import signal
import time

from native_receipt import NATIVE_38

CGROUP = "0::/system.slice/s19-native-diagnostic.service"
BUDGET_KIB = 512 * 1024
INTERVAL = 0.2


def active_call(path, mutant):
    lines = path.read_text().splitlines()
    if not lines:
        return None
    try:
        row = json.loads(lines[-1])
    except json.JSONDecodeError:
        # A checkpoint can be observed while its writer is finishing the line.
        return None
    if (row["mutant"], row["event"], row["phase"]) != (mutant, "start", "call"):
        return None
    return row


def rss_kib(status):
    for line in status.splitlines():
        if line.startswith("VmRSS:"):
            return int(line.split()[1])
    return 0


def append(path, row):
    with path.open("a", encoding="utf-8") as output:
        output.write(json.dumps(row) + "\n")
        output.flush()


def observe(evidence, mutant, runner_pid):
    directory = evidence / "trace"
    previous = None
    while Path(f"/proc/{runner_pid}").exists():
        for path in directory.glob("pytest-*.jsonl"):
            call = active_call(path, mutant)
            if call is None:
                continue
            pid = call["pid"]
            proc = Path(f"/proc/{pid}")
            try:
                fd = os.pidfd_open(pid)
            except ProcessLookupError:
                continue
            try:
                if CGROUP not in (proc / "cgroup").read_text().splitlines():
                    continue
                rss = rss_kib((proc / "status").read_text())
                sample = {**call, "sampled_at_ns": time.time_ns(), "rss_kib": rss}
                append(evidence / "case-progress.jsonl", sample)
                key = (pid, call["nodeid"], call["time"])
                # A transient value or a stale checkpoint cannot trigger a cutoff.
                over = rss >= BUDGET_KIB
                if over and previous == key and active_call(path, mutant) == call:
                    signal.pidfd_send_signal(fd, signal.SIGKILL)
                    append(evidence / "case-cutoff.jsonl",
                           {**sample, "limit_kib": BUDGET_KIB, "signal": "SIGKILL"})
                    return
                previous = key if over else None
            except (FileNotFoundError, ProcessLookupError):
                continue
            finally:
                os.close(fd)
        time.sleep(INTERVAL)


def classify(code, cutoff, kernel_oom):
    if cutoff and kernel_oom:
        return "conflicting_resource_evidence"
    if cutoff:
        return "diagnostic_rss_cutoff" if code == -9 else "cutoff_without_matching_native_exit"
    if kernel_oom:
        return "kernel_oom"
    return NATIVE_38.get(code, "unobserved")


def summarize(evidence):
    native = json.loads((evidence / "target-after.json").read_text())
    cutoff_file = evidence / "case-cutoff.jsonl"
    records = cutoff_file.read_text().splitlines() if cutoff_file.exists() else []
    cutoff = json.loads(records[0]) if records else None
    progress = evidence / "case-progress.jsonl"
    traces = [json.loads(row) for row in progress.read_text().splitlines()] if progress.exists() else []
    checkpoints = [row for path in (evidence / "trace").glob("pytest-*.jsonl")
                   for line in path.read_text().splitlines()
                   if (row := json.loads(line))["mutant"] == native["id"]]
    if not checkpoints or any(row["mutant"] != native["id"] for row in traces):
        raise ValueError("missing or foreign per-case trace")
    matching = [row for row in traces if cutoff and
                (row["pid"], row["nodeid"], row["time"]) ==
                (cutoff["pid"], cutoff["nodeid"], cutoff["time"])]
    if cutoff and (len(records) != 1 or len(matching) < 2 or
                   any(row["rss_kib"] < BUDGET_KIB for row in matching[-2:]) or
                   cutoff["mutant"] != native["id"] or cutoff["phase"] != "call"):
        raise ValueError("cutoff lacks two matching over-budget call samples")
    kernel_oom = "Memory cgroup out of memory: Killed process" in (
        evidence / "oom-journal.txt"
    ).read_text()
    summary = {
        "mutant": native["id"], "native_exit_code": native["raw_exit_code"],
        "diagnostic_disposition": classify(native["raw_exit_code"], bool(cutoff), kernel_oom),
        "sample_count": len(traces), "checkpoint_count": len(checkpoints),
        "rss_peak_kib": max((row["rss_kib"] for row in traces), default=None),
        "cutoff": cutoff, "kernel_oom": kernel_oom, "campaign_acceptance": "NOT_ADJUDICATED",
    }
    (evidence / "case-budget-report.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("--mutant")
    parser.add_argument("--runner-pid", type=int)
    args = parser.parse_args()
    if args.mutant:
        observe(args.evidence, args.mutant, args.runner_pid)
    else:
        summarize(args.evidence)
