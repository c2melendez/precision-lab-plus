"""Archive integrity regression: provider provenance and independent reconstruction."""
import copy
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
import zipfile
from ler_archive_verify import CONFIG, archive_members, reconstruct, verify_provider
from batch_v2 import ROOT, report
from adjudicate import adjudicate

def pack(members):
    stream=io.BytesIO()
    with zipfile.ZipFile(stream,"w") as z:
        for name,raw in members.items():
            z.writestr(name,raw)
    raw=stream.getvalue()
    return raw,"sha256:"+hashlib.sha256(raw).hexdigest()

class ArchiveTests(unittest.TestCase):
    def setUp(self):
        self.product="lite" if (ROOT/"src").exists() else "plus"
        self.cfg=CONFIG[self.product]
        self.spec={"run":42,"job":5,"artifact":9,"head":"a"*40,"checkout":"b"*40,
                   "event":"pull_request","branch":"fixture","digest":"c"*64}
        self.repo="c2melendez/precision-lab-"+self.product
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.xml=Path(self.temp.name)/"ler.xml"
        self.xml.write_text("<testsuite/>")
        obs=report(ROOT,self.xml,self.product,self.spec["checkout"],"42","1",0,"LER")
        review=adjudicate(ROOT,obs,self.xml,[],[])
        self.members=dict(zip(self.cfg["members"],(self.xml.read_bytes(),json.dumps(obs).encode(),json.dumps(review).encode())))
        self.raw,self.digest=pack(self.members)
        self.spec["digest"]=self.digest.removeprefix("sha256:")

    def test_archive_and_reconstruction(self):
        data=archive_members(self.raw,self.digest,self.cfg["members"])
        result=reconstruct(ROOT,self.spec,self.product,data,report,adjudicate)
        self.assertEqual(result["counts"],{"REVIEW_NO_MAPPED_TEST":540})
        self.assertEqual(result["review_counts"],{"REVIEW":540})

    def test_bad_zip_digest_extra_member_and_missing_member(self):
        with self.assertRaises(ValueError):
            archive_members(self.raw,"sha256:"+"d"*64,self.cfg["members"])
        for members in (dict(self.members,extra=b"junk"),{k:v for k,v in self.members.items() if k!=self.cfg["members"][0]}):
            raw,digest=pack(members)
            with self.assertRaises(ValueError):
                archive_members(raw,digest,self.cfg["members"])

    def test_tampered_observation_or_review_rejected_even_with_new_zip_digest(self):
        for name,mutation in ((self.cfg["members"][1],{"counts":{"REVIEW_TEST_OK":540}}),
                              (self.cfg["members"][2],{"counts":{"PASS_PROPOSAL":540}})):
            changed=dict(self.members)
            data=json.loads(changed[name]);data.update(mutation);changed[name]=json.dumps(data).encode()
            raw,digest=pack(changed)
            with self.assertRaises(ValueError):
                reconstruct(ROOT,self.spec,self.product,archive_members(raw,digest,self.cfg["members"]),report,adjudicate)

    def provider(self):
        cfg=self.cfg;s=self.spec
        run={"id":42,"head_sha":s["head"],"event":s["event"],"head_branch":s["branch"],
             "path":cfg["workflow"],"run_attempt":1,"status":"completed","conclusion":"success",
             "repository":{"id":123,"full_name":self.repo}}
        job={"id":5,"name":cfg["job"],"status":"completed","conclusion":"success",
             "steps":[{"name":name,"status":"completed","conclusion":"success"} for name in cfg["steps"]]}
        art={"id":9,"name":cfg["artifact"],"expired":False,"digest":self.digest,
             "workflow_run":{"id":42,"head_sha":s["head"],"repository_id":123}}
        return {"actions/runs/42":run,"actions/runs/42/attempts/1/jobs?per_page=100":{"total_count":1,"jobs":[job]},
                "actions/runs/42/artifacts?per_page=100":{"total_count":1,"artifacts":[art]},
                "actions/jobs/5/logs":("stamp git log -1 --format=%H\nstamp "+s["checkout"]+
                    "\nstamp SHA256 digest of uploaded artifact zip is "+s["digest"]+"\nstamp Artifact ID 9").encode(),
                "actions/artifacts/9/zip":self.raw}

    def check_provider(self,data):
        return verify_provider(self.repo,self.spec,lambda repo,path: data[path] if isinstance(data[path],bytes) else json.dumps(data[path]).encode())

    def test_provider_identity_and_failure_controls(self):
        data=self.provider()
        self.assertEqual(self.check_provider(data)[0],self.members)
        for field,value in (("head_sha","d"*40),("run_attempt",2),("conclusion","failure")):
            changed=copy.deepcopy(data);changed["actions/runs/42"][field]=value
            with self.assertRaises(ValueError):
                self.check_provider(changed)
        changed=copy.deepcopy(data)
        changed["actions/runs/42/attempts/1/jobs?per_page=100"]["jobs"][0]["steps"][0]["conclusion"]="skipped"
        with self.assertRaises(ValueError):
            self.check_provider(changed)
        changed=copy.deepcopy(data);changed["actions/jobs/5/logs"]=b"wrong checkout"
        with self.assertRaises(ValueError):
            self.check_provider(changed)
        changed=copy.deepcopy(data);changed["actions/runs/42/artifacts?per_page=100"]["artifacts"][0]["workflow_run"]["id"]=43
        with self.assertRaises(ValueError):
            self.check_provider(changed)

if __name__=="__main__":
    unittest.main()
