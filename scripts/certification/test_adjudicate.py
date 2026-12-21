"""Fail-closed controls on real frozen LER source and reconstructed observations."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from adjudicate import adjudicate, reviewed_receipt, validate_contract, digest, strict_json, ROOT
from batch_v2 import report

class AdjudicationTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.xml=Path(self.tmp.name)/"report.xml"
        self.xml.write_text("<testsuite/>")
        self.obs=report(ROOT,self.xml,"plus","a"*40,"42","1",0,"MV153")
        self.row=self.obs["rows"][0]
        self.row["observation"]="REVIEW_TEST_OK"
        self.row["tests"]=[{"classname":"tests.example","name":"test_case[MV-A-01]","status":"TEST_OK_OBSERVED"}]
        self.receipt={"checkout_sha":"a"*40,"product":"plus","acceptance_revision":"v1",
                      "logs_reviewed":True,"evidence_executed":True,"run_attempt":1,
                      "reviewer":"local-review","run_id":42,"job_id":5,"artifact_id":9,
                      "artifact_sha256":"b"*64,"required_steps":["Test"],
                      "independent_oracle_reviewed":True,"junit_sha256":self.obs["junit_sha256"],
                      "oracle_reference":{"reference":"sympy-reference",
                        "source":"qa/certification/reference/sympy","version":"1.13.3",
                        "independent_of_engine":True,"domain":"real",
                        "channel":"native_engine_call","conditions":["a != 1"],
                        "branches":{"declared":["a == 1","a != 1"],
                                    "covered":["a == 1","a != 1"],"unseen":[]},
                        "limits":["no complex roots"],"negatives":["a == 1 has no solution"]},
                      "observed_test":{"classname":"tests.example","name":"test_case[MV-A-01]"}}
        self.live=[{"id":42,"run_attempt":1,"checkout_sha":"a"*40,"product":"plus","status":"completed",
                    "conclusion":"success","jobs":[{"id":5,"status":"completed","conclusion":"success",
                    "steps":[{"name":"Test","status":"completed","conclusion":"success"}]}],
                    "artifacts":[{"id":9,"expired":False,"digest":"b"*64,"bytes_verified":True}]}]
        # Synthetic authority fixture only; not installed in the repository.
        self.authority_root=Path(self.tmp.name)/"authority"
        path="qa/certification/test-acceptance.json"
        file=self.authority_root/path
        file.parent.mkdir(parents=True)
        spec={"schema":"scientific-acceptance-spec-v1","matrix":"MV153","product":"plus",
              "ids":[self.row["id"]],"authority":"synthetic test authority",
              "acceptance_revision":"v1","source_sha256":self.row["source_sha256"],
              "required_layers":["literal","domain","oracle","ui"],"required_gates":["cumulative"]}
        file.write_text(json.dumps(spec),encoding="utf-8")
        self.review={"id":self.row["id"],"source_sha256":self.row["source_sha256"],
                     "fixture_row_sha256":self.row["fixture_row_sha256"],"junit_sha256":self.obs["junit_sha256"],
                     "contract":dict(spec,path=path,sha256=digest(file)),
                     "layers":{k:copy.deepcopy(self.receipt) for k in ("literal","domain","oracle","ui")},
                     "gates":{"cumulative":copy.deepcopy(self.receipt)}}
        for kind,section in (("layer","layers"),("gate","gates")):
            for key,receipt in self.review[section].items():
                receipt["scope"]={"matrix":"MV153","id":self.row["id"],
                                  "source_sha256":self.row["source_sha256"],
                                  "fixture_row_sha256":self.row["fixture_row_sha256"],
                                  "contract_sha256":self.review["contract"]["sha256"],
                                  "kind":kind,"key":key}

    def propose(self,reviews):
        # Isolate the decision logic. Separate test below validates regeneration.
        with patch("adjudicate.report",return_value=self.obs):
            return adjudicate(self.authority_root,self.obs,self.xml,reviews,self.live)

    def test_no_review_no_pass(self):
        r=self.propose([])
        self.assertEqual(r["rows"][0]["proposed_status"],"REVIEW")
        self.assertEqual(r["certification_pass_count"],0)

    def test_full_is_proposal_not_certification(self):
        r=self.propose([self.review])
        self.assertEqual(r["rows"][0]["proposed_status"],"PASS_PROPOSAL")
        self.assertEqual(r["rows"][0]["certification"],"REVIEW")
        self.assertEqual(r["certification_pass_count"],0)

    def test_missing_ui_or_gate_partial(self):
        del self.review["layers"]["ui"]
        del self.review["gates"]["cumulative"]
        r=self.propose([self.review])["rows"][0]
        self.assertEqual(r["proposed_status"],"PASS_SCOPED_PROPOSAL")
        self.assertIn("layer:ui",r["missing"])
        self.assertIn("gate:cumulative",r["missing"])

    def test_unreviewed_oracle_and_skip_not_accepted(self):
        self.review["layers"]["oracle"]["independent_oracle_reviewed"]=False
        self.live[0]["jobs"][0]["steps"][0]["conclusion"]="skipped"
        self.assertEqual(self.propose([self.review])["rows"][0]["proposed_status"],"REVIEW")

    def test_retry_stale_artifact_and_wrong_sha_rejected(self):
        for key,value in (("run_attempt",2),("checkout_sha","c"*40),("artifact_sha256","c"*64),("logs_reviewed",False)):
            with self.subTest(key=key):
                self.assertFalse(reviewed_receipt(dict(self.receipt,**{key:value}),self.live,"a"*40,"plus","v1"))

    def test_actual_regeneration_rejects_tampered_observation(self):
        with self.assertRaises(ValueError):
            adjudicate(ROOT,self.obs,self.xml,[],self.live)
        actual=report(ROOT,self.xml,"plus","a"*40,"42","1",0,"MV153")
        self.assertEqual(adjudicate(ROOT,actual,self.xml,[],[])["counts"],{"REVIEW":153})

    def test_contract_and_source_drift_fail(self):
        self.review["source_sha256"]="b"*64
        with self.assertRaises(ValueError):
            self.propose([self.review])
        self.review["source_sha256"]=self.row["source_sha256"]
        self.review["contract"]["sha256"]="b"*64
        with self.assertRaises(ValueError):
            self.propose([self.review])


    def test_same_run_different_case_or_layer_does_not_authorize(self):
        for key,value in (("id","MV-A-02"),("key","engine"),("kind","gate"),
                          ("matrix","TR324"),("contract_sha256","c"*64),
                          ("fixture_row_sha256","c"*64),("source_sha256","c"*64)):
            review=copy.deepcopy(self.review)
            review["layers"]["oracle"]["scope"][key]=value
            row=self.propose([review])["rows"][0]
            self.assertEqual(row["proposed_status"],"PASS_SCOPED_PROPOSAL")
            self.assertIn("layer:oracle",row["missing"])
        review=copy.deepcopy(self.review)
        review["gates"]["cumulative"]["scope"]["key"]="other"
        self.assertIn("gate:cumulative",self.propose([review])["rows"][0]["missing"])

    def test_witness_must_be_actual_positive_case_test(self):
        for bad in ({"classname":"tests.other","name":"test_case[MV-A-01]"},
                    {"classname":"tests.example","name":"test_case[MV-A-02]"},None):
            review=copy.deepcopy(self.review)
            for receipt in review["layers"].values():
                receipt["observed_test"]=bad
            row=self.propose([review])["rows"][0]
            self.assertEqual(row["proposed_status"],"REVIEW")
            self.assertIn("reviewed origin of observation",row["missing"])

    def test_other_successful_run_without_observation_origin_stays_review(self):
        run=copy.deepcopy(self.live[0])
        run["id"]=43
        self.live.append(run)
        for receipt in self.review["layers"].values():
            receipt["run_id"]=43
        row=self.propose([self.review])["rows"][0]
        self.assertEqual(row["proposed_status"],"REVIEW")
        self.assertIn("reviewed origin of observation",row["missing"])

    def test_duplicate_or_foreign_reviews_fail(self):
        with self.assertRaises(ValueError):
            self.propose([self.review,self.review])
        with self.assertRaises(ValueError):
            self.propose([dict(self.review,id="foreign")])


    def test_contract_hash_alone_cannot_authorize_weaker_or_foreign_scope(self):
        for key,value in (("required_layers",["literal","domain","oracle"]),
                          ("required_gates",[]),("ids",[self.row["id"],"MV-A-02"]),
                          ("authority","another authority"),("acceptance_revision","v2"),
                          ("source_sha256","c"*64)):
            review=copy.deepcopy(self.review)
            review["contract"][key]=value
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.propose([review])
        path=self.authority_root/"qa/certification/ordinary.md"
        path.write_text("General guidance, not a binding case specification.")
        review=copy.deepcopy(self.review)
        review["contract"].update(path="qa/certification/ordinary.md",sha256=digest(path))
        with self.assertRaises(ValueError):
            self.propose([review])

    def test_matching_file_with_wrong_source_still_fails(self):
        path=self.authority_root/self.review["contract"]["path"]
        declared=json.loads(path.read_text())
        declared["source_sha256"]="c"*64
        path.write_text(json.dumps(declared))
        self.review["contract"].update(source_sha256="c"*64,sha256=digest(path))
        with self.assertRaises(ValueError):
            self.propose([self.review])

    def test_required_step_identity_is_unique_before_outcome_filter(self):
        good={"name":"Test","status":"completed","conclusion":"success"}
        receipt=self.receipt
        for duplicate in (dict(good,conclusion="failure"),
                          dict(good,conclusion="skipped"),
                          dict(good,status="in_progress",conclusion=None),
                          dict(good)):
            with self.subTest(duplicate=duplicate):
                live=copy.deepcopy(self.live)
                live[0]["jobs"][0]["steps"]=[good,duplicate]
                self.assertFalse(reviewed_receipt(receipt,live,"a"*40,"plus","v1"))
        self.assertTrue(reviewed_receipt(receipt,self.live,"a"*40,"plus","v1"))
        live=copy.deepcopy(self.live)
        live[0]["jobs"][0]["steps"].append(dict(good,name="Other",conclusion="failure"))
        self.assertTrue(reviewed_receipt(receipt,live,"a"*40,"plus","v1"))

    def test_provider_identity_fields_reject_noncanonical_types(self):
        baseline = self.live[0]
        variants = [
            ("receipt attempt boolean", {"run_attempt": True}, {}),
            ("receipt attempt decimal", {"run_attempt": 1.0}, {}),
            ("provider attempt boolean", {}, {"run_attempt": True}),
            ("provider attempt decimal", {}, {"run_attempt": 1.0}),
            ("receipt run decimal", {"run_id": 42.0}, {}),
            ("provider run decimal", {}, {"id": 42.0}),
            ("receipt job decimal", {"job_id": 5.0}, {}),
            ("provider job decimal", {}, {"jobs": [dict(baseline["jobs"][0], id=5.0)]}),
            ("receipt artifact decimal", {"artifact_id": 9.0}, {}),
            ("provider artifact decimal", {}, {"artifacts": [dict(baseline["artifacts"][0], id=9.0)]}),
        ]
        for label, receipt_patch, run_patch in variants:
            with self.subTest(label=label):
                self.assertFalse(reviewed_receipt(
                    dict(self.receipt, **receipt_patch), [dict(baseline, **run_patch)],
                    "a"*40, "plus", "v1"))
        self.assertTrue(reviewed_receipt(self.receipt,self.live,"a"*40,"plus","v1"))

    def test_unnamed_reviewer_or_required_step_does_not_count(self):
        for reviewer in (" ", {"name": "reviewer"}, True):
            with self.subTest(reviewer=reviewer):
                self.assertFalse(reviewed_receipt(
                    dict(self.receipt, reviewer=reviewer),self.live,"a"*40,"plus","v1"))
        for name in (None, "", "  "):
            with self.subTest(step=name):
                live=copy.deepcopy(self.live)
                live[0]["jobs"][0]["steps"]=[{"name":name,"status":"completed","conclusion":"success"}]
                self.assertFalse(reviewed_receipt(
                    dict(self.receipt,required_steps=[name]),live,"a"*40,"plus","v1"))

    def test_noncanonical_receipt_cannot_propose_acceptance(self):
        for receipt in (*self.review["layers"].values(), *self.review["gates"].values()):
            receipt["run_attempt"]=True
        result=self.propose([self.review])
        self.assertEqual(result["rows"][0]["proposed_status"],"REVIEW")
        self.assertEqual(result["certification_pass_count"],0)

    def test_duplicate_required_step_never_proposes_acceptance(self):
        self.live[0]["jobs"][0]["steps"].append(
            {"name":"Test","status":"completed","conclusion":"failure"})
        result=self.propose([self.review])
        row=result["rows"][0]
        self.assertEqual(row["proposed_status"],"REVIEW")
        self.assertEqual(row["verified_layers"],[])
        self.assertEqual(row["verified_gates"],[])
        self.assertEqual(result["certification_pass_count"],0)

    def test_duplicate_authority_fields_are_rejected_even_with_matching_digest(self):
        path=self.authority_root/self.review["contract"]["path"]
        original=path.read_text(encoding="utf-8")
        for duplicate in ('"required_gates": [], ', '"required_layers": [], ',
                          '"product": "lite", ', '"authority": "ambiguous", '):
            with self.subTest(duplicate=duplicate):
                path.write_text("{"+duplicate+original[1:],encoding="utf-8")
                review=copy.deepcopy(self.review)
                review["contract"]["sha256"]=digest(path)
                # A fresh hash and exact parsed values cannot authorize ambiguous bytes.
                for section in ("layers","gates"):
                    for receipt in review[section].values():
                        receipt["scope"]["contract_sha256"]=review["contract"]["sha256"]
                with self.assertRaisesRegex(ValueError,"Duplicate JSON key"):
                    self.propose([review])
        path.write_text(original,encoding="utf-8")
        self.assertEqual(self.propose([self.review])["rows"][0]["proposed_status"],
                         "PASS_PROPOSAL")

    def test_strict_json_rejects_nested_receipt_ambiguity_and_nonstandard_constants(self):
        for raw in ('{"run_attempt": 2, "run_attempt": 1}',
                    '[{"scope":{"id":"wrong","id":"MV-A-01"}}]',
                    '{"artifact":{"bytes_verified":false,"bytes_verified":true}}',
                    '{"a":NaN}', '{"a":Infinity}', '{"a":-Infinity}'):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                strict_json(raw)
        self.assertEqual(strict_json('{"a":{"id":1},"b":{"id":2}}'),
                         {"a":{"id":1},"b":{"id":2}})

    def test_oracle_reference_requires_independent_complete_evidence(self):
        def mutate(change):
            review=copy.deepcopy(self.review)
            change(review["layers"]["oracle"])
            row=self.propose([review])["rows"][0]
            self.assertIn("layer:oracle",row["missing"])
            self.assertEqual(row["proposed_status"],"PASS_SCOPED_PROPOSAL")
        ref=lambda receipt: receipt["oracle_reference"]
        mutate(lambda r: (r.update(workflow_path=".github/workflows/contract.yml"),
                          ref(r).update(reference=".github/workflows/contract.yml")))
        mutate(lambda r: ref(r).update(independent_of_engine=False))
        mutate(lambda r: r.update(independent_oracle_reviewed=False))
        mutate(lambda r: ref(r).update(reference=" "))
        mutate(lambda r: ref(r).pop("source"))
        mutate(lambda r: ref(r).update(conditions=[]))
        mutate(lambda r: ref(r).update(limits=[]))
        mutate(lambda r: ref(r).update(negatives=[]))
        mutate(lambda r: ref(r)["branches"].update(declared=[]))
        mutate(lambda r: ref(r)["branches"].update(covered=["a == 1"]))
        mutate(lambda r: ref(r)["branches"].update(covered=["a == 1","a == 1"]))
        mutate(lambda r: ref(r)["branches"].update(covered=["foreign"]))
        mutate(lambda r: ref(r)["branches"].update(unseen=[{"branch":"a != 1"}]))
        mutate(lambda r: ref(r)["branches"].update(unseen=[{"branch":"a == 1","reason":"x"}]))
        self.assertEqual(self.propose([self.review])["rows"][0]["proposed_status"],"PASS_PROPOSAL")

    def test_scoped_oracle_reference_binds_channel_and_producer(self):
        original=self.scoped_review_fixture()
        for change in (lambda r: r.update(reference=".github/workflows/contract.yml"),
                       lambda r: r.update(channel="raw_latex_http"),
                       lambda r: r["branches"].update(covered=[]),
                       lambda r: r.update(negatives=[])):
            review=copy.deepcopy(original)
            change(review["scoped_evidence"]["oracle"]["oracle_reference"])
            row=self.propose([review])["rows"][0]
            self.assertIn("obligation:oracle",row["missing"])
            self.assertEqual(row["proposed_status"],"PASS_SCOPED_PROPOSAL")


    def scoped_review_fixture(self):
        import hashlib
        revision="v2"
        # Independent synthetic witness for each declared layer; never a product receipt.
        obligations={}
        for key in ("literal","domain","oracle","engine"):
            obligations[key]={"kind":"layer","key":key,"channel":"native_engine_call",
                              "domain":"real","workflow":".github/workflows/contract.yml",
                              "job":"native","steps":["Test"],"receipt_type":"artifact"}
        obligations["cumulative"]={"kind":"gate","key":"cumulative","channel":"gate-execution",
                                   "domain":"real","workflow":".github/workflows/contract.yml",
                                   "job":"native","steps":["Test"],"receipt_type":"native_job_log"}
        path=self.review["contract"]["path"]
        file=self.authority_root/path
        spec={"schema":"scientific-acceptance-spec-v2","matrix":self.obs["matrix"],
              "product":self.obs["product"],"authority":"synthetic test authority",
              "acceptance_revision":revision,"source_sha256":self.row["source_sha256"],
              "cases":{self.row["id"]:{"fixture_row_sha256":self.row["fixture_row_sha256"],
                                      "obligations":obligations}}}
        file.write_text(json.dumps(spec),encoding="utf-8")
        contract=dict(spec,path=path,sha256=digest(file))
        review={k:v for k,v in self.review.items() if k not in ("layers","gates","contract")}
        review["contract"]=contract
        review["scoped_evidence"]={}
        self.row["tests"]=[]
        run=self.live[0]
        run["workflow_path"]=".github/workflows/contract.yml"
        job=run["jobs"][0]
        job["name"]="native"
        raw="stamp git log -1 --format=%H\nstamp "+self.obs["sha"]+"\nstamp Test completed\n"
        job.update(native_log=raw,log_sha256=hashlib.sha256(raw.encode()).hexdigest(),
                   log_bytes_verified=True,log_execution_verified=True)
        run["artifacts"][0]["source_job_id"]=job["id"]
        for oid,req in obligations.items():
            rec=copy.deepcopy(self.receipt)
            rec.update(acceptance_revision=revision,workflow_path=req["workflow"],job_name=req["job"],
                       required_steps=req["steps"],receipt_type=req["receipt_type"])
            rec["scope"]={"matrix":self.obs["matrix"],"id":self.row["id"],
                          "source_sha256":self.row["source_sha256"],
                          "fixture_row_sha256":self.row["fixture_row_sha256"],
                          "contract_sha256":contract["sha256"],"obligation_id":oid,
                          **{k:req[k] for k in ("kind","key","channel","domain")}}
            if req["kind"]=="layer":
                witness={"classname":"tests.example","name":"test_"+oid}
                rec["observed_test"]=witness
                self.row["tests"].append(dict(witness,status="TEST_OK_OBSERVED",
                                               channel=req["channel"],layer=req["key"]))
            else:
                rec.pop("artifact_id"); rec.pop("artifact_sha256")
                rec["log_sha256"]=job["log_sha256"]
            review["scoped_evidence"][oid]=rec
        return review

    def test_scoped_reader_full_is_proposal_only(self):
        review=self.scoped_review_fixture()
        result=self.propose([review])
        row=result["rows"][0]
        self.assertEqual(row["proposed_status"],"PASS_PROPOSAL")
        self.assertEqual(len(row["verified_obligations"]),5)
        self.assertEqual(row["certification"],"REVIEW")
        self.assertEqual(result["certification_pass_count"],0)

    def test_scoped_channel_domain_and_job_are_not_interchangeable(self):
        original=self.scoped_review_fixture()
        for field,value in (("channel","raw_latex_http"),("domain","complex"),("obligation_id","engine")):
            review=copy.deepcopy(original)
            review["scoped_evidence"]["oracle"]["scope"][field]=value
            row=self.propose([review])["rows"][0]
            self.assertIn("obligation:oracle",row["missing"])
            self.assertEqual(row["proposed_status"],"PASS_SCOPED_PROPOSAL")
        review=copy.deepcopy(original)
        review["scoped_evidence"]["engine"]["job_name"]="other"
        self.assertIn("obligation:engine",self.propose([review])["rows"][0]["missing"])

    def test_scoped_native_log_cannot_replace_required_artifact(self):
        review=self.scoped_review_fixture()
        review["scoped_evidence"]["oracle"]["receipt_type"]="native_job_log"
        row=self.propose([review])["rows"][0]
        self.assertIn("obligation:oracle",row["missing"])
        self.assertEqual(row["proposed_status"],"PASS_SCOPED_PROPOSAL")

    def test_scoped_log_requires_bytes_execution_and_fresh_checkout(self):
        import hashlib
        review=self.scoped_review_fixture()
        job=self.live[0]["jobs"][0]
        original=copy.deepcopy(job)
        for changes in ({"log_bytes_verified":False},{"log_execution_verified":False},
                        {"log_sha256":"c"*64},{"native_log":job["native_log"]+"altered"},
                        {"steps":[{"name":"Test","status":"completed","conclusion":"skipped"}]}):
            job.clear(); job.update(copy.deepcopy(original),**changes)
            row=self.propose([review])["rows"][0]
            self.assertIn("obligation:cumulative",row["missing"])
        job.clear(); job.update(original)
        # Even a new matching digest cannot authorize a wrong checkout.
        job["native_log"]=job["native_log"].replace(self.obs["sha"],"c"*40)
        job["log_sha256"]=hashlib.sha256(job["native_log"].encode()).hexdigest()
        review["scoped_evidence"]["cumulative"]["log_sha256"]=job["log_sha256"]
        self.assertIn("obligation:cumulative",self.propose([review])["rows"][0]["missing"])

    def test_scoped_invalid_authority_is_review_not_global_failure(self):
        review=self.scoped_review_fixture()
        del review["contract"]["cases"][self.row["id"]]["obligations"]["domain"]
        result=self.propose([review])
        self.assertEqual(result["rows"][0]["proposed_status"],"REVIEW")
        self.assertEqual(len(result["rows"]),len(self.obs["rows"]))
        self.assertEqual(result["certification_pass_count"],0)

    def test_scoped_unattributed_artifact_and_unknown_channel_fail_closed(self):
        review=self.scoped_review_fixture()
        self.live[0]["artifacts"][0].pop("source_job_id")
        self.assertEqual(self.propose([review])["rows"][0]["proposed_status"],"REVIEW")
        self.live[0]["artifacts"][0]["source_job_id"]=5
        for witness in self.row["tests"]:
            witness.pop("channel")
        self.assertEqual(self.propose([review])["rows"][0]["proposed_status"],"REVIEW")


    def test_scoped_drift_does_not_erase_other_rows(self):
        review=self.scoped_review_fixture()
        review["fixture_row_sha256"]="c"*64
        result=self.propose([review])
        self.assertEqual(result["rows"][0]["proposed_status"],"REVIEW")
        self.assertIn("Review/source drift",result["rows"][0]["missing"][0])
        self.assertEqual(len(result["rows"]),len(self.obs["rows"]))

    def test_scoped_guard_reuse_is_not_fresh_log_evidence(self):
        import hashlib
        review=self.scoped_review_fixture()
        job=self.live[0]["jobs"][0]
        raw=job["native_log"]+'stamp {"checkout_sha":"'+self.obs["sha"]+'","skip":"true","evidence_run_id":"42"}\n'
        job.update(native_log=raw,log_sha256=hashlib.sha256(raw.encode()).hexdigest())
        review["scoped_evidence"]["cumulative"]["log_sha256"]=job["log_sha256"]
        row=self.propose([review])["rows"][0]
        self.assertIn("obligation:cumulative",row["missing"])
        self.assertEqual(row["proposed_status"],"PASS_SCOPED_PROPOSAL")

    def test_scoped_unknown_case_does_not_get_authority_from_family(self):
        review=self.scoped_review_fixture()
        review["contract"]["cases"]["foreign-case"]=copy.deepcopy(review["contract"]["cases"][self.row["id"]])
        file=self.authority_root/review["contract"]["path"]
        spec={k:v for k,v in review["contract"].items() if k not in ("path","sha256")}
        file.write_text(json.dumps(spec),encoding="utf-8")
        review["contract"]["sha256"]=digest(file)
        row=self.propose([review])["rows"][0]
        self.assertEqual(row["proposed_status"],"REVIEW")
        self.assertIn("outside frozen observation",row["missing"][0])
