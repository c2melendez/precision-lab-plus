"""No duplicate completed gates, no implicit acceptance, no static cross-gate lock."""
import unittest
from runner_policy import resolve_gate, decide_exact_runs


class RunnerDecisionTests(unittest.TestCase):
    def setUp(self):
        self.state = {"repository": "o/precision-lab-plus", "gates": {
            "security": {"workflow": "combined.yml", "dispatch_policy":
                         {"status": "BLOCKED", "reason": "S19 open"}},
            "s25": {"workflow": "s25-security.yml", "allow_reuse": False}}}
        self.run = {"headSha": "head", "event": "push", "status": "completed",
                    "conclusion": "success", "databaseId": 1, "createdAt": "2026-12-01"}

    def test_security_block_does_not_prevent_fresh_s25(self):
        with self.assertRaises(ValueError):
            resolve_gate(self.state, "security")
        self.assertEqual(resolve_gate(self.state, "s25"), "s25-security.yml")
        self.state["gates"]["security"].pop("dispatch_policy")
        with self.assertRaises(ValueError):
            resolve_gate(self.state, "security")

    def test_combined_requires_explicit_authority(self):
        self.state["gates"]["security"]["dispatch_policy"] = {"status": "ALLOWED"}
        with self.assertRaises(ValueError):
            resolve_gate(self.state, "security")
        self.state["gates"]["security"]["dispatch_policy"]["authority"] = "reviewed-local-decision"
        self.assertEqual(resolve_gate(self.state, "security"), "combined.yml")

    def test_completed_green_is_review_not_dispatch(self):
        self.assertEqual(decide_exact_runs([self.run], "head"), ("REVIEW", 1))
        self.assertEqual(decide_exact_runs([self.run], "head", "fresh S25 requested"), ("RUN", None))

    def test_failed_requires_diagnosis_and_active_never_duplicates(self):
        bad = dict(self.run, conclusion="failure", databaseId=2)
        self.assertEqual(decide_exact_runs([self.run, bad], "head"), ("DIAGNOSE", 2))
        active = dict(bad, status="in_progress", conclusion=None)
        self.assertEqual(decide_exact_runs([self.run, active], "head", "reason"), ("WAIT_EXISTING", 2))

    def test_other_revision_or_pr_is_not_equivalent(self):
        self.assertEqual(decide_exact_runs([self.run], "other"), ("RUN", None))
        self.assertEqual(decide_exact_runs([dict(self.run, event="pull_request")], "head"), ("RUN", None))

    def test_blank_or_nontext_authority_fails_closed(self):
        for authority in (" ", True, None, {"approved": True}):
            self.state["gates"]["security"]["dispatch_policy"] = {"status":"ALLOWED","authority":authority}
            with self.assertRaises(ValueError):
                resolve_gate(self.state, "security")
