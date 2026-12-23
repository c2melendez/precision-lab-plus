"""Receipt persistence invariants: attempt, artifacts, identity. No provider contact."""
import json
import unittest
from unittest import mock

from record_runner_execution import classify, gh_gate_artifacts, gh_run_metadata, render_latest

GREEN = {"dispatched_run_id": "42", "dispatched_status": "completed",
         "dispatched_conclusion": "success"}
JOBS = [{"name": "job", "conclusion": "success"}]


class ClassifyTests(unittest.TestCase):
    def test_unconfirmed_dispatch_is_review(self):
        self.assertEqual(classify({}, []), "DISPATCH_NOT_CONFIRMED_REVIEW_REQUIRED")

    def test_incomplete_and_failed_runs_are_not_acceptance(self):
        self.assertEqual(classify(dict(GREEN, dispatched_status="in_progress"), []),
                         "RUN_INCOMPLETE_REVIEW_REQUIRED")
        self.assertEqual(classify(dict(GREEN, dispatched_conclusion="failure"), []),
                         "GATE_RUN_FAILED_DIAGNOSIS_REQUIRED")

    def test_repeated_or_unverified_attempt_blocks_acceptance(self):
        for attempt in (2, None):
            with self.subTest(attempt=attempt):
                metadata = {} if attempt is None else {"attempt": attempt}
                self.assertEqual(classify(GREEN, JOBS, metadata),
                                 "GATE_RUN_ATTEMPT_UNVERIFIED_OR_REPEATED_REVIEW_REQUIRED")

    def test_incomplete_artifact_inventory_is_review(self):
        self.assertEqual(classify(GREEN, JOBS, {"attempt": 1}, [], False),
                         "GATE_ARTIFACT_INVENTORY_INCOMPLETE_REVIEW_REQUIRED")

    def test_expired_or_undigested_artifact_is_not_evidence(self):
        for artifact in ({"id": 1, "name": "a", "digest": "sha256:" + "a" * 64, "expired": True},
                         {"id": 1, "name": "a", "digest": "", "expired": False}):
            with self.subTest(artifact=artifact):
                self.assertEqual(classify(GREEN, JOBS, {"attempt": 1}, [artifact], True),
                                 "GATE_ARTIFACT_EVIDENCE_GAP_REVIEW_REQUIRED")

    def test_complete_green_remains_acceptance_review(self):
        artifact = {"id": 1, "name": "a", "digest": "sha256:" + "a" * 64, "expired": False}
        self.assertEqual(classify(GREEN, JOBS, {"attempt": 1}, [artifact], True),
                         "GATE_WORKFLOW_SUCCESS_LOG_AND_ACCEPTANCE_REVIEW_REQUIRED")
        self.assertEqual(classify(GREEN, JOBS, {"attempt": 1}),
                         "GATE_WORKFLOW_SUCCESS_LOG_AND_ACCEPTANCE_REVIEW_REQUIRED")
        self.assertEqual(classify(GREEN, [{"conclusion": "skipped"}], {"attempt": 1}),
                         "GATE_RUN_SUCCESS_WITH_JOB_EVIDENCE_GAP_REVIEW_REQUIRED")


class RenderLatestTests(unittest.TestCase):
    def test_stem08_pacing_is_visible_in_the_observation_summary(self):
        text = render_latest({"repo": "o/r", "gate": "cumulative",
                              "stem08_pacing_action": "MEASURE_AND_CONTINUE",
                              "stem08_pacing_applicable": "yes"}, "X")
        self.assertIn("MEASURE_AND_CONTINUE", text)
        self.assertIn("aplicable: `yes`", text)


class ProviderReadTests(unittest.TestCase):
    def read(self, function, payload, *args):
        done = mock.Mock(return_value=mock.Mock(stdout=json.dumps(payload)))
        with mock.patch("record_runner_execution.subprocess.run", done):
            return function("o/r", "42", *args)

    def test_metadata_requires_a_provider_attempt(self):
        self.assertEqual(self.read(gh_run_metadata, {"attempt": 1, "headSha": "a" * 40,
                                                     "event": "push", "workflowName": "CI"}),
                         ({"attempt": 1, "head_sha": "a" * 40, "event": "push", "workflow": "CI"}, None))
        for payload in ({"attempt": 0}, {"attempt": "1"}, {}):
            with self.subTest(payload=payload):
                rows, error = self.read(gh_run_metadata, payload)
                self.assertEqual(rows, {})
                self.assertTrue(error)

    def test_artifact_inventory_flags_pagination_and_keeps_digest(self):
        row = {"id": 7, "name": "report", "size_in_bytes": 10,
               "digest": "sha256:" + "b" * 64, "expired": False}
        rows, complete, error = self.read(gh_gate_artifacts, {"total_count": 1, "artifacts": [row]})
        self.assertEqual((rows, complete, error), ([row], True, None))
        rows, complete, error = self.read(gh_gate_artifacts, {"total_count": 2, "artifacts": [row]})
        self.assertFalse(complete)


if __name__ == "__main__":
    unittest.main()
