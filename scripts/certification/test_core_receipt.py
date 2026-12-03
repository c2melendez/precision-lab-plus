import hashlib
import io
import json
import unittest
import zipfile
from core_receipt import verify_zip, valid_steps, retrieve, PHASES, RECEIPT_STEP, UPLOAD_STEP, NAME

class ReceiptTests(unittest.TestCase):
    def setUp(self):
        self.run={"id":42,"run_attempt":1,"status":"completed","conclusion":"success"}
        self.identity={"checkout_sha":"a"*40,"product":"lite","runner_sha256":"b"*64,
                       "package_sha256":"c"*64,"lock_sha256":"d"*64,"phases":["install","typecheck","test","build"]}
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

    def test_plus_completed_frontend_during_active_backend(self):
        expected=dict(self.identity,product="plus")
        data,a=self.archive(dict(self.receipt,identity=expected))
        active=dict(self.run,status="in_progress",conclusion=None)
        class API:
            def jobs(_,run,attempt):
                return [self.job,{"name":"backend","status":"in_progress","conclusion":None}]
            def get(_,path):
                return {"total_count":1,"artifacts":[a]}
        api=API()
        self.assertTrue(retrieve(api,active,expected,"o/r","pull_request",lambda _:data))
        self.job["steps"][2]["conclusion"]="skipped"
        self.assertFalse(retrieve(api,active,expected,"o/r","pull_request",lambda _:data))
        self.job["steps"][2]["conclusion"]="success"
        self.assertFalse(retrieve(api,dict(active,run_attempt=2),expected,"o/r","pull_request",lambda _:data))
        self.assertFalse(retrieve(api,dict(active,status="completed",conclusion="failure"),expected,"o/r","pull_request",lambda _:data))
        self.assertFalse(retrieve(api,active,expected,"o/r","pull_request",lambda _:b"invalid digest"))
