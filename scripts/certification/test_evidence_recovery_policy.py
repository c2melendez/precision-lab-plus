import unittest
from evidence_recovery_policy import classify

class RecoveryPolicyTests(unittest.TestCase):
    def setUp(self):
        self.sha="a"*40
        self.red={"run_id":1,"attempt":1,"checkout":self.sha,"status":"completed","conclusion":"failure"}
        self.green=dict(self.red,run_id=2,conclusion="success")
        self.review={"reviewer":"reviewed-local","local_authority":"existing-contract",
                     "failures":[{"run_id":1,"attempt":1,"checkout":self.sha,"cause":"RUNNER_SHUTDOWN",
                                  "logs_reviewed":True,"job_id":5,"log_sha256":"b"*64,"no_product_failure_observed":True}]}

    def decide(self,attempts,**kw):
        return classify(checkout=self.sha,criterion=kw.pop("criterion","LER"),attempts=attempts,**kw)

    def test_first_attempt_and_recovered_never_certify(self):
        for attempts,kwargs in (([self.green],{}),([self.red,self.green],{"review":self.review})):
            result=self.decide(attempts,**kwargs)
            self.assertEqual(result["decision"],"REVIEW")
            self.assertEqual(result["certification_pass_count"],0)
        self.assertEqual(self.decide([self.green,dict(self.green,attempt=2)])["decision"],"REVIEW")

    def test_infra_recovery_requires_bound_review(self):
        self.assertEqual(self.decide([self.red])["decision"],"DIAGNOSE")
        self.assertEqual(self.decide([self.red],review=self.review)["decision"],"REFRESH")
        self.review["failures"][0]["cause"]="MATH_FAILURE"
        self.assertEqual(self.decide([self.red],review=self.review)["decision"],"DIAGNOSE")

    def test_incomplete_and_cross_sha(self):
        self.assertEqual(self.decide([dict(self.red,status="in_progress")])["decision"],"WAIT")
        self.assertEqual(self.decide([dict(self.red,checkout="c"*40)])["decision"],"REVIEW")
        with self.assertRaises(ValueError): self.decide([self.red,self.red])

    def test_fresh_security_is_never_reuse(self):
        self.assertEqual(self.decide([],criterion="S25")["decision"],"REFRESH")
        self.assertEqual(self.decide([self.green],criterion="S25")["decision"],"REVIEW")

    def test_equivalence_is_review_not_pass(self):
        previous={"reviewed":True,"executed":True,"local_authority":"contract","criterion":"LER",
                  "input_fingerprint":"b"*64,"current_fingerprint":"b"*64,
                  "checkout":"c"*40,"acceptance_revision":"v1","current_acceptance_revision":"v1"}
        self.assertEqual(self.decide([],previous=previous)["decision"],"REVIEW")
        previous["current_fingerprint"]="d"*64
        self.assertEqual(self.decide([],previous=previous)["decision"],"RUN")
