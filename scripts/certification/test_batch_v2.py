import tempfile
import unittest
from pathlib import Path
from batch_v2 import observations,row_state,sources,fixture,ROOT,trig_fixture,trig_matches

class BatchV2Tests(unittest.TestCase):
    def test_real_sources_and_fixture(self):
        self.assertEqual(len(sources(ROOT)),9)
        self.assertEqual(len(fixture(ROOT)[0]),153)

    def test_trig_source_and_mapping(self):
        rows,digest=trig_fixture(ROOT)
        self.assertEqual(len(rows),324)
        ids={r["id"] for r in rows}
        self.assertEqual(trig_matches("test_it_hi_01_numeric",ids),{"IT-HI-01"})
        self.assertEqual(trig_matches("EV-D-01 and EV-D-02",ids),{"EV-D-01","EV-D-02"})
        self.assertEqual(trig_matches("IT-HI-99",ids),set())
        xml='<testsuite><testcase name="matrix contains IT-HI-01"/><testcase name="test_numeric[IT-HI-02-expression]"><skipped/></testcase><testcase name="IT-HI-03"><failure/></testcase></testsuite>'
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/"report.xml"
            path.write_text(xml)
            mapped,other=observations(path,ids,"TR324")
        self.assertEqual(row_state(mapped["IT-HI-01"]),"REVIEW_NO_MAPPED_TEST")
        self.assertEqual(row_state(mapped["IT-HI-02"]),"REVIEW_SKIPPED")
        self.assertEqual(row_state(mapped["IT-HI-03"]),"FAIL_OBSERVED")
        self.assertEqual(len(other),1)

    def test_trig_context_is_not_acceptance(self):
        ids=["EC-D-01","EC-D-02","LM-HI-01"]
        xml="""<testsuite>
        <testcase classname="tests/trigonometryEcD01.audit.test.ts" name="EC-D-01 &gt; solves both roots"/>
        <testcase classname="tests.test_trigonometry_lm_hi01" name="test_service"/>
        <testcase classname="tests/trigonometryEcD02.audit.test.ts" name="EC-D-02 &gt; anchors the equation in the frozen matrix"/>
        <testcase classname="tests/test_trigonometry_ec_d01_d02" name="test_service"/>
        </testsuite>"""
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/"report.xml"
            path.write_text(xml)
            mapped,other=observations(path,ids,"TR324")
        self.assertEqual(row_state(mapped["EC-D-01"]),"REVIEW_CONTEXT_ONLY")
        self.assertEqual(row_state(mapped["LM-HI-01"]),"REVIEW_CONTEXT_ONLY")
        self.assertEqual(row_state(mapped["EC-D-02"]),"REVIEW_NO_MAPPED_TEST")
        self.assertEqual(len(other),2)

    def test_range_anchor_and_capability_are_not_positive_witnesses(self):
        ids=["IT-HI-01","IT-HI-02","EV-H-01","EV-H-02","EV-H-03","EV-HI-11"]
        xml="""<testsuite>
        <testcase name="test_ev_h_01_to_03_values"/>
        <testcase name="test_inverse_hyperbolic_source_anchor[IT-HI-01-expected0]"/>
        <testcase name="test_it_hi_02_capability_unsupported"/>
        <testcase name="test_numeric[EV-H-02]"/>
        <testcase name="test_ev_hi_11_domain_error"/>
        </testsuite>"""
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/"report.xml"
            path.write_text(xml)
            mapped,other=observations(path,ids,"TR324")
        self.assertEqual(row_state(mapped["EV-H-01"]),"REVIEW_NO_MAPPED_TEST")
        self.assertEqual(row_state(mapped["IT-HI-01"]),"REVIEW_NO_MAPPED_TEST")
        self.assertEqual(row_state(mapped["IT-HI-02"]),"REVIEW_CAPABILITY_NEGATIVE")
        self.assertEqual(row_state(mapped["EV-H-02"]),"REVIEW_TEST_OK")
        self.assertEqual(row_state(mapped["EV-HI-11"]),"REVIEW_TEST_OK")
        self.assertEqual(mapped["EV-HI-11"][0]["evidence_role"],"contract_negative")
        self.assertEqual(len(other),2)

    def test_conservative_mapping(self):
        xml = """<testsuites><testsuite>
        <testcase classname="tests/matricesMvA01to25.audit.test.ts" name="Group MV-A-01..25 &gt; MV-A-04 evaluates"/>
        <testcase name="MV-A-01 evaluates"/>
        <testcase name="test_mv_a_02_result"><failure/></testcase>
        <testcase name="test_mv_a_03_result"><skipped/></testcase>
        <testcase name="MV-A-01 retry"><error/></testcase>
        <testcase name="MV-A-02 and MV-A-03 summary"/>
        <testcase name="source integrity"/>
        </testsuite></testsuites>"""
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/"report.xml"
            path.write_text(xml)
            rows,other=observations(path,["MV-A-01","MV-A-02","MV-A-03","MV-A-04","MV-A-05"])
        self.assertEqual(row_state(rows["MV-A-01"]),"FAIL_OBSERVED")
        self.assertEqual(row_state(rows["MV-A-02"]),"FAIL_OBSERVED")
        self.assertEqual(row_state(rows["MV-A-03"]),"REVIEW_SKIPPED")
        self.assertEqual(row_state(rows["MV-A-04"]),"REVIEW_TEST_OK")
        self.assertEqual(row_state(rows["MV-A-05"]),"REVIEW_NO_MAPPED_TEST")
        self.assertEqual(len(other),2)
        self.assertEqual(row_state([{"status":"TEST_OK_OBSERVED"}]),"REVIEW_TEST_OK")

    def test_tr324_rejects_conflicting_single_case_identity(self):
        xml="""<testsuite>
        <testcase classname="tests.test_trigonometry_ev_d01" name="test_numeric[EV-D-02]"/>
        <testcase classname="tests.test_trigonometry_ev_d03" name="test_numeric[EV-D-03]"/>
        <testcase classname="tests/trigonometryEvD04.audit.test.ts" name="EV-D-04 &gt; EV-D-05: value"/>
        <testcase classname="tests.test_trigonometry_ev_d_batch" name="test_numeric[EV-D-06]"/>
        </testsuite>"""
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"junit.xml"; path.write_text(xml)
            mapped,other=observations(path,[f"EV-D-{n:02d}" for n in range(1,7)],"TR324")
        for n in (1,2,4,5):
            self.assertEqual(row_state(mapped[f"EV-D-{n:02d}"]),"REVIEW_NO_MAPPED_TEST")
        for n in (3,6):
            self.assertEqual(row_state(mapped[f"EV-D-{n:02d}"]),"REVIEW_TEST_OK")
        self.assertEqual([x["mapping_basis"] for x in other],["conflicting_case_identity"]*2)

    def test_duplicate_identity_cannot_promote_or_mask_failure(self):
        for matrix,prefix in (("TR324","EV-D"),("MV153","MV-A")):
            with self.subTest(matrix=matrix), tempfile.TemporaryDirectory() as tmp:
                path=Path(tmp)/"junit.xml"
                path.write_text(f"""<testsuite>
                <testcase classname="native" name="{prefix}-01 result"/>
                <testcase classname="native" name="{prefix}-01 result"/>
                <testcase classname="native" name="{prefix}-02 result"/>
                <testcase classname="native" name="{prefix}-02 result"><failure/></testcase>
                <testcase classname="native" name="{prefix}-03 result"/>
                <testcase classname="independent" name="{prefix}-03 result"/>
                </testsuite>""")
                mapped,_=observations(path,[f"{prefix}-{n:02d}" for n in (1,2,3)],matrix)
                self.assertEqual(row_state(mapped[f"{prefix}-01"]),"REVIEW_DUPLICATE")
                self.assertEqual(row_state(mapped[f"{prefix}-02"]),"FAIL_OBSERVED")
                self.assertEqual(row_state(mapped[f"{prefix}-03"]),"REVIEW_TEST_OK")

if __name__=="__main__":
    unittest.main()
