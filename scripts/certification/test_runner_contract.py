"""Static contract regressions for the Bridge -> Certification Runner boundary.

These tests do not dispatch workflows or contact GitHub. They verify that the
canonical workflow accepts the exact inputs sent by Bridge and that dry-run
and push events cannot dispatch a mathematical gate.
"""
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import textwrap
import unittest

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "certification-runner.yml"
REPO_KIND = ROOT.name.rsplit("-", 1)[-1]


class RunnerBridgeContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.workflow = WORKFLOW.read_text(encoding="utf-8")

    def test_bridge_target_repo_values_are_accepted(self):
        self.assertIn(REPO_KIND, {"lite", "plus"})
        block = re.search(
            r"(?ms)^      target_repo:\n(?P<body>.*?)(?=^      gate:)",
            self.workflow,
        )
        self.assertIsNotNone(block, "workflow_dispatch must declare target_repo")
        self.assertRegex(
            block.group("body"),
            rf"(?m)^        options: \[{REPO_KIND},\s*both\]\s*$",
        )
        self.assertIn("inputs.target_repo == 'both'", self.workflow)

    def test_bridge_input_contract_is_explicit(self):
        self.assertRegex(self.workflow, r"(?m)^  workflow_dispatch:\s*$")
        for field in ("target_repo", "gate", "dry_run"):
            with self.subTest(field=field):
                self.assertRegex(self.workflow, rf"(?m)^      {field}:\s*$")
        dry_run = re.search(
            r"(?ms)^      dry_run:\n(?P<body>.*?)(?=^  push:)",
            self.workflow,
        )
        self.assertIsNotNone(dry_run)
        self.assertIn("type: boolean", dry_run.group("body"))

    def test_dry_run_never_dispatches_a_gate(self):
        summary = re.search(
            r"(?ms)^      - name: Dry-run summary\n(?P<body>.*?)(?=^      - name:|\Z)",
            self.workflow,
        )
        dispatch = re.search(
            r"(?ms)^      - name: Dispatch gate workflow and wait for its result\n(?P<body>.*?)(?=^      - name:|\Z)",
            self.workflow,
        )
        self.assertIsNotNone(summary)
        self.assertIsNotNone(dispatch)
        self.assertIn("inputs.dry_run == true", summary.group("body"))
        self.assertIn("No se despachó ningún workflow", summary.group("body"))
        self.assertIn("inputs.dry_run != true", dispatch.group("body"))
        self.assertIn("gh workflow run", dispatch.group("body"))

    def test_push_event_cannot_dispatch_a_gate(self):
        dispatch = re.search(
            r"(?ms)^      - name: Dispatch gate workflow and wait for its result\n(?P<body>.*?)(?=^      - name:|\Z)",
            self.workflow,
        )
        self.assertIsNotNone(dispatch)
        self.assertIn("github.event_name == 'workflow_dispatch'", dispatch.group("body"))
        push_summary = re.search(
            r"(?ms)^      - name: Push summary\n(?P<body>.*?)(?=^      - name:|\Z)",
            self.workflow,
        )
        self.assertIsNotNone(push_summary)
        self.assertNotIn("gh workflow run", push_summary.group("body"))

    def test_canonical_branch_is_resolved_from_certification_readme(self):
        self.assertIn("qa/certification/README.md", self.workflow)
        self.assertIn("CANONICAL_BRANCH=$CANONICAL", self.workflow)
        self.assertIn("ref: ${{ env.CANONICAL_BRANCH }}", self.workflow)

    def test_gate_policy_and_completed_run_guard_are_used(self):
        self.assertIn("runner_policy.py resolve", self.workflow)
        self.assertIn("runner_policy.py decide", self.workflow)
        self.assertIn("revalidation_reason:", self.workflow)
        if REPO_KIND == "plus":
            self.assertIn("options: [cumulative, h1d, security, s25]", self.workflow)


    def test_stem06_preflight_is_consumed_before_dispatch(self):
        self.assertIn("work_queues.py preflight", self.workflow)
        self.assertLess(self.workflow.index("work_queues.py preflight"),
                        self.workflow.index("gh workflow run"))
        step = self.workflow.split("- name: STEM-06 preflight before dispatch", 1)[1]
        section = step.split("- name:", 1)[0]
        guard = section.splitlines()[1]
        self.assertIn("inputs.dry_run != true", guard)
        self.assertIn("env.DECISION == 'RUN'", guard)
        self.assertNotIn("gh workflow run", section)
        for token in ("WAIT|RECOVER", "DISPATCH_ALLOWED", "RECONCILE_CANDIDATE"):
            self.assertIn(token, section)
        # Recovery reuses the attempt's correlation instead of minting a new one.
        self.assertIn('TOKEN="${CORRELATION_TOKEN:-', self.workflow)

    def test_stem08_pacing_is_consumed_before_dispatch(self):
        self.assertTrue((ROOT / "scripts" / "certification" / "pace.py").exists())
        self.assertIn('--pace "$RUNNER_TEMP/stem08-observations.json"', self.workflow)
        step = self.workflow.split("- name: STEM-06 preflight before dispatch", 1)[1]
        section = step.split("- name:", 1)[0]
        self.assertLess(section.index("stem08-observations.json"),
                        section.index("work_queues.py preflight"))
        self.assertIn("stem08_sci_observations", section)
        self.assertIn("stem08_latest", section)
        self.assertIn('latest.get("windows") == 0', section)
        self.assertIn("SAC_HOLD)", section)
        self.assertIn("DECISION=SAC_HOLD", section)
        self.assertNotIn("gh workflow run", section)
        self.assertLess(self.workflow.index("work_queues.py preflight"),
                        self.workflow.index("gh workflow run"))
        self.assertIn('"stem08_pacing_action"', self.workflow)

    def test_stem06_preflight_fields_survive_bash_read_when_optional_values_are_absent(self):
        step = self.workflow.split("- name: STEM-06 preflight before dispatch", 1)[1]
        section = step.split("- name:", 1)[0]
        match = re.search(
            r"(?ms)^          import json, sys\n          plan = json\.load\(open\(sys\.argv\[1\]\)\)\n.*?^          PY$",
            section)
        self.assertIsNotNone(match, "preflight extractor must stay inspectable")
        snippet = textwrap.dedent(match.group(0).rsplit("\n", 1)[0])
        self.assertNotIn("or ''", snippet)
        cases = [
            ({"decision": "PRODUCE", "pacing": {"action": "MEASURE_AND_CONTINUE", "applicable": True}},
             ["PRODUCE", "-", "-", "MEASURE_AND_CONTINUE", "yes"]),
            ({"decision": "WAIT", "run_id": "123", "pacing": {"action": "HOLD", "applicable": True}},
             ["WAIT", "123", "-", "HOLD", "yes"]),
            ({"decision": "DISPATCH_ALLOWED", "correlation": "SCI-runner-1-1-security",
              "pacing": {"applicable": False}},
             ["DISPATCH_ALLOWED", "-", "SCI-runner-1-1-security", "-", "no"]),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            for index, (payload, expected) in enumerate(cases):
                path = Path(tmp) / ("preflight-%d.json" % index)
                path.write_text(json.dumps(payload), encoding="utf-8")
                raw = subprocess.check_output(
                    [sys.executable, "-c", snippet, str(path)], text=True)
                fields = raw.split()
                self.assertEqual(fields, expected)
                self.assertTrue(all(fields), "bash read would collapse an empty field")
        for name in ("STEM06_RUN_ID", "STEM06_CORRELATION", "STEM08_ACTION"):
            self.assertIn('if [ "$%s" = "-" ]; then %s=""; fi' % (name, name), section)


if __name__ == "__main__":
    unittest.main()


class PlusDispatchCorrelationContractTests(unittest.TestCase):
    def test_gate_inputs_and_run_name_preserve_native_scope(self):
        for name in ("in625-cumulative-certification.yml","in625-h1d-reentry.yml",
                     "s25-security.yml","certification-dependency-gates.yml"):
            text=(ROOT/".github/workflows"/name).read_text()
            self.assertIn("run-name: ${{ inputs.correlation ||",text)
            self.assertRegex(text,r"(?m)^      correlation:\s*$")
            self.assertRegex(text,r"(?m)^      reason:\s*$")
        import json
        from runner_policy import resolve_gate
        state=json.loads((ROOT/"qa/certification/continuity.json").read_text())
        self.assertEqual(resolve_gate(state,"s25"),".github/workflows/s25-security.yml")
        self.assertFalse(state["gates"]["s25"]["allow_reuse"])
        with self.assertRaises(ValueError):resolve_gate(state,"security")
    def test_dispatch_checks_head_token_and_preserves_receipt_before_publish(self):
        text=WORKFLOW.read_text()
        dispatch=text.split("- name: Dispatch gate workflow and wait for its result",1)[1]
        self.assertIn("env.DECISION == 'RUN'",dispatch)
        self.assertLess(dispatch.index("git ls-remote"),dispatch.index("gh workflow run"))
        self.assertIn("DISPATCH_REQUEST_UNCONFIRMED",dispatch)
        self.assertIn('correlation="$TOKEN"',dispatch)
        self.assertIn("runner_policy.py correlate",dispatch)
        self.assertLess(text.index("Preserve runner observation before canonical publication"),
                        text.index("Persist execution observation in continuity records"))
        self.assertLess(text.index("git fetch origin"),text.index("git push origin"))
