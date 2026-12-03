import tempfile
from pathlib import Path
import unittest
from adjudication_intake import triage,historical_refs

class IntakeTests(unittest.TestCase):
    def test_no_authority_from_prose(self):
        r=triage([{"id":"DV-M-03","observation":"REVIEW_TEST_OK"}],[],
                 {"DV-M-03":[{"path":"ACCEPTANCE.md"}]})[0]
        self.assertEqual(r["status"],"STRUCTURED_AUTHORITY_REQUIRED")
        self.assertEqual(r["certification"],"REVIEW")

    def test_structured_scope_and_overlap(self):
        rows=[{"id":"DV-M-03","observation":"REVIEW_TEST_OK"}]
        spec={"matrix":"LER","ids":["DV-M-03"],"status":"STRUCTURED_SCOPE_VALID_NOT_ACCEPTED"}
        self.assertEqual(triage(rows,[spec],{})[0]["status"],"REVIEW_CONTRACT_AND_LAYER_RECEIPTS")
        self.assertEqual(triage(rows,[spec,spec],{})[0]["status"],"RECONCILE_OVERLAPPING_AUTHORITY")
        self.assertEqual(triage(rows,[dict(spec,matrix="TR324")],{})[0]["status"],"STRUCTURED_AUTHORITY_REQUIRED")
        with self.assertRaises(ValueError):
            triage(rows+rows,[],{})

    def test_failure_and_missing_witness_take_precedence(self):
        rows=[{"id":"DV-M-03","observation":"FAIL_OBSERVED"},{"id":"DV-M-04","observation":"REVIEW_NO_MAPPED_TEST"}]
        self.assertEqual([r["status"] for r in triage(rows,[],{})],["DIAGNOSE_PRODUCT","NATIVE_WITNESS_REQUIRED"])

    def test_exact_mentions_not_substrings_or_expanded_ranges(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            path=root/"qa/certification/TEST_ACCEPTANCE.md"
            path.parent.mkdir(parents=True)
            path.write_text("DV-M-03..05\nDV-M-031\nDV-M-03-extra\nDV-M-04\n")
            refs,skipped=historical_refs(root,{"DV-M-03","DV-M-04","DV-M-05"})
            self.assertEqual(set(refs),{"DV-M-03","DV-M-04"})
            self.assertEqual(refs["DV-M-03"][0]["lines"],[1])
            self.assertEqual(refs["DV-M-04"][0]["authority"],"REFERENCE_ONLY_NOT_ACCEPTANCE")
            self.assertFalse(skipped)
