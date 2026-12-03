import copy
import unittest
from historical_ler_scope import COHORT,project

class HistoricalScopeTests(unittest.TestCase):
    def setUp(self):
        self.repo="c2melendez/precision-lab-lite"
        self.ledger={"repository":self.repo,"revision":235,"global_certification":"OPEN"}
        self.ids=set()
        self.live={}
        for family,(rev,count) in COHORT.items():
            ids=[f"EV-{family}-{n:02d}" for n in range(1,count+1)]
            self.ids.update(ids)
            key=f"ev_{family.lower()}_closure_r{rev}"
            sha="a"*40
            self.ledger[key]={"scope":f"EV-{family}-01..{count:02d} example (matriz_log_exp_radicales)",
                "status":"PASS_SCOPED_BILATERAL","global_certification":"OPEN",
                "technical_sha_by_repo":{self.repo:sha},
                "runs":[{"gate":"cumulative","run_id":rev,"url":f"https://github.com/{self.repo}/actions/runs/{rev}",
                         "head_sha":sha,"head_sha_matches":True,"status":"completed","conclusion":"success"}]}
            self.live[rev]={"id":rev,"head_sha":sha,"status":"completed","conclusion":"success",
                           "run_attempt":1,"repository":{"full_name":self.repo}}
    def project(self):
        return project(self.ledger,"lite",self.ids,lambda repo,id_:self.live[id_])
    def test_exact_scope_no_current_acceptance(self):
        rows,groups=self.project()
        self.assertEqual(len(rows),67)
        self.assertTrue(all(g["metadata_verified"] for g in groups))
        self.assertTrue(all(r["status"]=="HISTORICAL_SCOPED_REFERENCE_REVIEW_CURRENT" for r in rows))
    def test_wrong_product_scope_or_sha_rejected(self):
        record=self.ledger["ev_l_closure_r229"]
        for key,value in (("scope","EV-L-01..13 example (matriz_log_exp_radicales)"),("status","PASS")):
            original=record[key]
            record[key]=value
            with self.assertRaises(ValueError):
                self.project()
            record[key]=original
        record["runs"][0]["head_sha"]="b"*40
        with self.assertRaises(ValueError):
            self.project()
    def test_provider_attempt_and_product_mismatch_not_verified(self):
        self.live[229]["run_attempt"]=2
        self.live[230]["repository"]["full_name"]="c2melendez/precision-lab-plus"
        rows,groups=self.project()
        self.assertEqual(sum(g["metadata_verified"] for g in groups),3)
        self.assertEqual(len(rows),67)
    def test_source_missing_rejected(self):
        self.ids.remove("EV-L-01")
        with self.assertRaises(ValueError):
            self.project()
