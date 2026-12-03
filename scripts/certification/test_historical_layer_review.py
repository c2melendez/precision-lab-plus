import json
import unittest
from historical_layer_review import inspect_log

class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.sha="a"*40
        self.prefix=("stamp git log -1 --format=%H\nstamp "+self.sha+"\nstamp "+
                     json.dumps({"checkout_sha":self.sha,"skip":"false","evidence_run_id":""})+"\n")
    def test_lite_exact_suite(self):
        data=(self.prefix+"stamp  ✓ tests/example.ts (6 tests) 42ms\n").encode()
        self.assertEqual(inspect_log(data,self.sha,"tests/example.ts",6,"lite")["historical_suite_test_count"],6)
    def test_wrong_sha_skip_and_wrong_count(self):
        for prefix in (self.prefix.replace(self.sha,"b"*40,1),self.prefix.replace('"false"','"true"'),self.prefix):
            with self.assertRaises(ValueError):
                inspect_log((prefix+"stamp  ✓ tests/example.ts (5 tests) 42ms").encode(),self.sha,"tests/example.ts",6,"lite")
    def test_plus_exact_test_names_and_negative(self):
        data=(self.prefix+"stamp tests/example.py::test_one PASSED [ 1%]\nstamp tests/example.py::test_two PASSED [ 2%]\n")
        self.assertEqual(inspect_log(data.encode(),self.sha,"tests/example.py",2,"plus")["historical_suite_test_names"],["test_one","test_two"])
        for altered in (data.replace("test_two","test_one"),data+"stamp tests/example.py::test_three SKIPPED [ 3%]\n",data.replace("PASSED","XFAIL")):
            with self.assertRaises(ValueError):
                inspect_log(altered.encode(),self.sha,"tests/example.py",2,"plus")
    def test_guard_wrong_origin_is_not_fresh(self):
        data=(self.prefix.replace('"evidence_run_id": ""','"evidence_run_id": "42"')+"stamp  ✓ tests/example.ts (6 tests) 42ms").encode()
        with self.assertRaises(ValueError):
            inspect_log(data,self.sha,"tests/example.ts",6,"lite")
