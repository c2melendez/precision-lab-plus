import copy
import unittest
from macro_inventory import inventory, source_rows, pace_input, ci_pair, canonical, sha, EXPECTED

class MacroTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.census=inventory()

    def test_all_frozen_sources_and_examples(self):
        c=self.census
        self.assertEqual(c["source_case_count"],3451)
        self.assertEqual(c["source_id_table_rows"],3457)
        self.assertEqual(c["template_rows"],6)
        self.assertEqual({k:len(v["rows"]) for k,v in c["matrices"].items()},EXPECTED)
        self.assertIsNone(c["contractual_denominator"])
        self.assertIsNone(c["contractual_pass_count"])
        self.assertIsNone(c["global_percentage"])

    def test_real_duplicate_is_not_deduplicated(self):
        with self.assertRaisesRegex(ValueError,"Duplicate"):
            source_rows("AS229",b"| AS-A-01 | original |\n| AS-A-01 | other |")

    def test_no_fabricated_zero_window(self):
        self.assertEqual(pace_input(self.census,[]),{"windows":[]})
        with self.assertRaises(ValueError):
            pace_input(self.census,[{"source_kind":"JUNIT","reviewed":True}])

    def test_scope_and_foreign_ids(self):
        matrix=self.census["matrices"]["MV153"]
        w={"source_kind":"REVIEWED_LOCAL_LEDGER","reviewed":True,"scope":"MV153",
           "denominator":153,"cohort_sha256":sha(canonical(matrix)),"accepted_before":[],
           "accepted_after":[matrix["rows"][0]["id"]],"criterion":"PASS_SCOPED","contractual_scope_reviewed":True}
        self.assertEqual(len(pace_input(self.census,[w])["windows"]),1)
        with self.assertRaises(ValueError): pace_input(self.census,[dict(w,accepted_after=["foreign"])])
        with self.assertRaises(ValueError): pace_input(self.census,[dict(w,scope="macro")])
        with self.assertRaises(ValueError): pace_input(self.census,[dict(w,denominator=540)])

    def test_operational_measurement_and_skip_guard(self):
        def step(name,status="success"):
            return {"name":name,"conclusion":status,"started_at":"2026-12-03T07:00:00Z",
                    "completed_at":"2026-12-03T07:00:02Z"}
        p={"id":1,"conclusion":"success","steps":[step(n) for n in
           ("Install dependencies","Typecheck","Unit and parity tests","Production build")]}
        c={"id":2,"conclusion":"success","steps":[step("Check exact CI frontend core receipt")]+
           [step(n,"skipped") for n in ("Install dependencies","Typecheck","Unit and parity regression","Production build")]}
        with self.assertRaises(ValueError): ci_pair(p,c,10,11,"x")
        v=ci_pair(p,c,10,11,"x",10)
        self.assertEqual(v["phases_omitted_with_receipt"],4)
        self.assertIsNone(v["causal_savings_seconds"])
        for s in c["steps"]: s["conclusion"]="success"
        self.assertEqual(ci_pair(p,c,10,11,"x")["duplicate_phases_executed"],4)
