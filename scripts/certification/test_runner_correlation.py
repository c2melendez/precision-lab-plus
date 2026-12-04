"""SCI-DEP-10: provider correlation is not certification."""
import unittest
from runner_policy import correlate_dispatch

SHA = "a" * 40
TOKEN = "SCI-runner-123-1-cumulative"

def row(rid=12, title=TOKEN, sha=SHA, event="workflow_dispatch"):
    return dict(databaseId=rid, displayTitle=title, headSha=sha, event=event)

class DispatchCorrelationTests(unittest.TestCase):
    def test_other_same_sha_run_cannot_be_attributed(self):
        self.assertIsNone(correlate_dispatch([row(title="another request")], SHA, TOKEN))
    def test_exact_token_wins_over_concurrent_run(self):
        self.assertEqual(correlate_dispatch([row(1, "another request"), row(2)], SHA, TOKEN), 2)
    def test_ambiguous_token_rejected(self):
        with self.assertRaises(ValueError):
            correlate_dispatch([row(1), row(2)], SHA, TOKEN)
    def test_wrong_sha_rejected(self):
        with self.assertRaises(ValueError):
            correlate_dispatch([row(sha="b"*40)], SHA, TOKEN)
    def test_wrong_event_rejected(self):
        with self.assertRaises(ValueError):
            correlate_dispatch([row(event="push")], SHA, TOKEN)
    def test_invalid_id_rejected(self):
        for invalid in (None, 0, True, "12"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                correlate_dispatch([row(rid=invalid)], SHA, TOKEN)
    def test_no_observation(self):
        self.assertIsNone(correlate_dispatch([], SHA, TOKEN))
    def test_invalid_observations(self):
        with self.assertRaises(ValueError):
            correlate_dispatch({}, SHA, TOKEN)

if __name__ == "__main__":
    unittest.main()
