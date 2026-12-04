import hashlib
import io
import json
import unittest
import zipfile
from core_receipt import verify_zip, valid_steps, retrieve, PHASES, RECEIPT_STEP, UPLOAD_STEP, NAME, PROBE_NAME, PROBE_SCHEMA, PROBE_STEP, PROBE_UPLOAD, probe_decision, wait_budget

class ReceiptTests(unittest.TestCase):
    def setUp(self):
        self.run={"id":42,"run_attempt":1,"status":"completed","conclusion":"success"}
        self.identity={"checkout_sha":"a"*40,"product":"lite","runner_sha256":"b"*64,
                       "package_sha256":"c"*64,"lock_sha256":"d"*64,"phases":["install","typecheck","test","build"],
                       "runtime":{"node":"v22.1.0","npm":"10.8.0","os":"Linux","arch":"X64",
                                  "image_os":"ubuntu24","image_version":"20261201.1"}}
        self.receipt={"schema":"sci-frontend-core-v1","identity":self.identity,
                      "repo":"o/r","run_id":42,"attempt":1,"event":"pull_request"}
        self.job={"name":"frontend","status":"completed","conclusion":"success",
                  "steps":[{"name":n,"status":"completed","conclusion":"success"} for n in (*PHASES,RECEIPT_STEP,UPLOAD_STEP)]}

    def archive(self,receipt=None,name="sci-frontend-core-receipt.json"):
        out=io.BytesIO()
        with zipfile.ZipFile(out,"w") as z:
            z.writestr(name,json.dumps(receipt or self.receipt))
        data=out.getvalue()
        return data,{"id":1,"name":NAME,"expired":False,"size_in_bytes":len(data),
                     "digest":"sha256:"+hashlib.sha256(data).hexdigest()}

    def test_exact_receipt_and_steps(self):
        data,a=self.archive()
        self.assertTrue(verify_zip(data,a,self.run,self.identity,"o/r","pull_request"))
        self.assertTrue(valid_steps([self.job]))

    def test_wrong_checkout_lock_profile_or_attempt(self):
        for key,value in (("checkout_sha","e"*40),("lock_sha256","e"*64),("product","plus")):
            with self.subTest(key=key):
                data,a=self.archive(dict(self.receipt,identity=dict(self.identity,**{key:value})))
                self.assertFalse(verify_zip(data,a,self.run,self.identity,"o/r","pull_request"))
        for field in self.identity["runtime"]:
            with self.subTest(runtime=field):
                other=dict(self.identity["runtime"],**{field:"different"})
                data,a=self.archive(dict(self.receipt,identity=dict(self.identity,runtime=other)))
                self.assertFalse(verify_zip(data,a,self.run,self.identity,"o/r","pull_request"))
        data,a=self.archive(dict(self.receipt,attempt=2))
        self.assertFalse(verify_zip(data,a,self.run,self.identity,"o/r","pull_request"))

    def test_digest_expiry_archive_name(self):
        data,a=self.archive()
        self.assertFalse(verify_zip(data,dict(a,digest="sha256:"+"e"*64),self.run,self.identity,"o/r","pull_request"))
        self.assertFalse(verify_zip(data,dict(a,expired=True),self.run,self.identity,"o/r","pull_request"))
        data,a=self.archive(name="../escape.json")
        self.assertFalse(verify_zip(data,a,self.run,self.identity,"o/r","pull_request"))

    def test_skipped_or_duplicate_steps_rejected(self):
        self.job["steps"][1]["conclusion"]="skipped"
        self.assertFalse(valid_steps([self.job]))
        self.job["steps"][1]["conclusion"]="success"
        self.job["steps"].append(self.job["steps"][1])
        self.assertFalse(valid_steps([self.job]))

    def test_failed_or_incomplete_run_cannot_reuse(self):
        data,a=self.archive()
        class API:
            def jobs(_,run,attempt):return [self.job]
            def get(_,path):return {"total_count":1,"artifacts":[a]}
        api=API()
        self.assertTrue(retrieve(api,self.run,self.identity,"o/r","pull_request",lambda _:data))
        for changes in ({"conclusion":"failure"},{"status":"in_progress"},{"run_attempt":2}):
            self.assertFalse(retrieve(api,dict(self.run,**changes),self.identity,"o/r","pull_request",lambda _:data))


    def test_early_probe_never_is_final_receipt(self):
        def hint(probe_identity,wrong_digest=False,skip=False):
            receipt=dict(self.receipt,schema=PROBE_SCHEMA,identity=probe_identity)
            data,a=self.archive(receipt,name=PROBE_NAME+".json")
            a["name"]=PROBE_NAME
            if wrong_digest:a["digest"]="sha256:"+"f"*64
            job={"name":"frontend","status":"in_progress","steps":[
                {"name":name,"status":"completed","conclusion":"skipped" if skip else "success"}
                for name in (PROBE_STEP,PROBE_UPLOAD)]}
            class API:
                def jobs(_,run,attempt):return [job]
                def get(_,path):return {"total_count":1,"artifacts":[a]}
            run=dict(self.run,status="in_progress",conclusion=None)
            self.assertFalse(retrieve(API(),run,self.identity,"o/r","pull_request",lambda _:data))
            self.assertFalse(verify_zip(data,a,self.run,self.identity,"o/r","pull_request"))
            return probe_decision(API(),run,self.identity,"o/r","pull_request",lambda _:data)
        self.assertEqual(hint(self.identity),"MATCH")
        other=dict(self.identity,runtime=dict(self.identity["runtime"],image_version="different"))
        self.assertEqual(hint(other),"MISMATCH")
        self.assertEqual(hint(self.identity,wrong_digest=True),"UNKNOWN")
        self.assertEqual(hint(self.identity,skip=True),"UNKNOWN")

    def test_wait_budget_does_not_extend_plus_or_unknown_identity(self):
        self.assertEqual(wait_budget("lite","MATCH"),210)
        for product,hint in (("lite","UNKNOWN"),("lite","MISMATCH"),("plus","MATCH"),("plus","UNKNOWN")):
            self.assertEqual(wait_budget(product,hint),90)


class PlusShadowTests(unittest.TestCase):
    setUp=ReceiptTests.setUp
    archive=ReceiptTests.archive
    def test_shadow_receipt_never_grants_reuse(self):
        from core_receipt import shadow_observation
        self.identity["product"]="plus"
        data,a=self.archive()
        run=dict(self.run,head_sha=self.identity["checkout_sha"],event="push",created_at="2026-12-04")
        self.receipt["event"]="push";data,a=self.archive()
        class API:
            def jobs(_,run,attempt):return [self.job]
            def get(_,path):
                if "/runs?" in path:return {"total_count":1,"workflow_runs":[run]}
                return {"total_count":1,"artifacts":[a]}
        r=shadow_observation(API(),self.identity,"o/r","push",run["head_sha"],lambda _:data)
        self.assertTrue(r["receipt_match"])
        self.assertEqual(r["decision"],"RUN_CORE")
        self.assertEqual(r["authority"],"SHADOW_ONLY_NO_REUSE_NO_PASS")
        run.update(status="in_progress",conclusion=None)
        r=shadow_observation(API(),self.identity,"o/r","push",run["head_sha"],lambda _:self.fail("pending producer cannot supply receipt"))
        self.assertEqual(r["reason"],"PRODUCER_PENDING_FRONTEND_COMPLETE")
        self.assertFalse(r["receipt_match"])
        self.assertEqual(r["decision"],"RUN_CORE")
    def test_shadow_rejects_failed_newest_manual_and_missing_runtime(self):
        from core_receipt import shadow_observation
        self.identity["product"]="plus"
        run=dict(self.run,head_sha=self.identity["checkout_sha"],event="push",created_at="2026-12-04",conclusion="failure")
        class API:
            def jobs(_,run,attempt):self.fail("failed producer must not be inspected")
            def get(_,path):return {"total_count":1,"workflow_runs":[run]}
        self.assertEqual(shadow_observation(API(),self.identity,"o/r","push",run["head_sha"],lambda _:None)["reason"],"PRODUCER_NOT_SUCCESS")
        self.assertEqual(shadow_observation(API(),self.identity,"o/r","workflow_dispatch",run["head_sha"],lambda _:None)["reason"],"EXPLICIT_REVALIDATION")
        self.identity["runtime"]["node"]=""
        self.assertEqual(shadow_observation(API(),self.identity,"o/r","push",run["head_sha"],lambda _:None)["reason"],"RUNTIME_OR_PRODUCT_UNVERIFIED")
    def test_plus_workflow_keeps_all_original_phases(self):
        from pathlib import Path
        root=Path(__file__).resolve().parents[2]
        text=(root/".github/workflows/in625-cumulative-certification.yml").read_text()
        frontend=text.split("  frontend:",1)[1]
        self.assertNotIn("core_receipt.outputs.reuse",frontend)
        self.assertNotIn("core_receipt.py consume",frontend)
        for phase in ("install","typecheck","test","build"):
            self.assertEqual(frontend.count("frontend-runner.sh "+phase),1)
            self.assertLess(frontend.index("frontend-runner.sh "+phase),frontend.index("core_receipt.py observe"))
        self.assertLess(frontend.index("actions/setup-node"),frontend.index("core_receipt.py observe"))
