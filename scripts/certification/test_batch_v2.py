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

    def test_ler_manifest_source_and_strict_attribution(self):
        from batch_v2 import ler_fixture, LER_MANIFEST
        rows, digest = ler_fixture(ROOT)
        self.assertEqual(len(rows),540)
        self.assertEqual(digest,"bb7030e28f11b2bfb61b6c7d64e3d4e1c758702cc15d2d0cffc0304433fd4912")
        self.assertIn("LM-R-15", LER_MANIFEST["test_ler_ec_e_native"]["test_ler_lm_le_r_http"])
        xml = """<testsuite>
        <testcase classname="tests.test_ler_ec_l_native" name="test_exact[EC-L-01]"/>
        <testcase classname="tests.test_ler_ec_l_native" name="test_ec_l_10_restricted_identity"/>
        <testcase classname="tests.test_ler_ec_e_native" name="test_native_real_root_contract[EC-E-01]"><failure/></testcase>
        <testcase classname="tests.test_ler_ec_e_native" name="test_mixed_exact_real_roots[EC-M-01]"><skipped/></testcase>
        <testcase classname="tests.test_ler_ec_e_native" name="test_radical_native_exact_roots[EC-R-01]"/>
        <testcase classname="tests.test_ler_ec_e_native" name="test_radical_native_exact_roots[EC-R-01]"/>
        <testcase classname="tests.test_ler_ec_l_native" name="test_exact[EC-E-02]"/>
        <testcase classname="tests.test_trigonometry" name="test_exact[EC-L-02]"/>
        <testcase classname="tests.test_ler_ec_l_native" name="test_exact[EC-L-02..09]"/>
        <testcase classname="tests.test_ler_ec_l_native" name="test_source_row[EC-L-02]"/>
        <testcase classname="tests.test_ler_ec_l_native" name="test_exact"/>
        <testcase classname="other.tests.test_ler_ec_l_native" name="test_exact[EC-L-03]"/>
        </testsuite>"""
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/"report.xml"
            path.write_text(xml)
            mapped,other=observations(path,[r["id"] for r in rows],"LER")
        self.assertEqual(row_state(mapped["EC-L-01"]),"REVIEW_TEST_OK")
        self.assertEqual(row_state(mapped["EC-L-10"]),"REVIEW_TEST_OK")
        self.assertEqual(row_state(mapped["EC-E-01"]),"FAIL_OBSERVED")
        self.assertEqual(row_state(mapped["EC-M-01"]),"REVIEW_SKIPPED")
        self.assertEqual(row_state(mapped["EC-R-01"]),"REVIEW_DUPLICATE")
        self.assertEqual(row_state(mapped["EC-L-02"]),"REVIEW_NO_MAPPED_TEST")
        self.assertEqual(row_state(mapped["EC-L-03"]),"REVIEW_NO_MAPPED_TEST")
        self.assertEqual(row_state(mapped["EC-E-02"]),"REVIEW_NO_MAPPED_TEST")
        self.assertEqual(mapped["EC-L-01"][0]["channel"],"HTTP")
        self.assertEqual(len(other),6)

    def test_ler_ev_id_attribution_preserves_domain_and_matrix_namespace(self):
        xml = """<testsuite>
        <testcase classname="tests.test_log_matrix_ev_l01_l14" name="test_ev_case[EV-L-12]"/>
        <testcase classname="tests.test_log_exp_matrix_ev_e01_l14" name="test_ev_case[EV-E-01]"/>
        <testcase classname="tests.test_log_exp_matrix_ev_t01_l12" name="test_ev_case[EV-L-12]"/>
        <testcase classname="tests.test_radical_matrix_ev_r01_l14" name="test_ev_case[EV-R-13]"><failure/></testcase>
        <testcase classname="tests.test_log_exp_matrix_ev_m01_l13" name="test_ev_case[EV-M-01]"><skipped/></testcase>
        <testcase classname="tests.test_log_matrix_ev_l01_l14" name="test_ev_case"/>
        </testsuite>"""
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/"report.xml"
            path.write_text(xml)
            mapped,other=observations(path,["EV-L-12","EV-E-01","EV-R-13","EV-M-01"],"LER")
        self.assertEqual(row_state(mapped["EV-L-12"]),"REVIEW_TEST_OK")
        self.assertEqual(mapped["EV-L-12"][0]["evidence_role"],"contract_negative")
        self.assertEqual(row_state(mapped["EV-E-01"]),"REVIEW_TEST_OK")
        self.assertEqual(row_state(mapped["EV-R-13"]),"FAIL_OBSERVED")
        self.assertEqual(row_state(mapped["EV-M-01"]),"REVIEW_SKIPPED")
        self.assertEqual(len(other),2)


    def test_ler_recovered_native_families_are_strictly_scoped(self):
        xml="""<testsuite>
        <testcase classname="tests.test_ler_ec_e_native" name="test_ec_t_06_cos_fixed_point"/>
        <testcase classname="tests.test_ler_ec_e_native" name="test_ler_in_le_http[IN-E-10]"/>
        <testcase classname="tests.test_ler_ec_e_native" name="test_ler_in_rmt_http[IN-R-09]"/>
        <testcase classname="tests.test_ler_ec_e_native" name="test_ler_lm_le_r_http[LM-R-15]"/>
        <testcase classname="tests.test_ler_ec_e_native" name="test_ler_lm_le_r_http[LM-E-02]"/>
        <testcase classname="tests.test_ler_ec_e_native" name="test_ler_in_le_http[IN-R-01]"/>
        <testcase classname="tests.test_ler_ec_e_native" name="test_ler_lm_direction_controls[LM-R-01]"/>
        </testsuite>"""
        ids=["EC-T-06","IN-E-10","IN-R-09","LM-R-15","LM-E-02","IN-R-01","LM-R-01"]
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/"report.xml"
            path.write_text(xml)
            mapped,other=observations(path,ids,"LER")
        for i in ids[:4]:
            self.assertEqual(row_state(mapped[i]),"REVIEW_TEST_OK")
        for i in ids[4:]:
            self.assertEqual(row_state(mapped[i]),"REVIEW_NO_MAPPED_TEST")
        self.assertEqual(mapped["LM-R-15"][0]["evidence_role"],"contract_negative")
        self.assertEqual(len(other),3)

    def test_ler_report_never_certifies(self):
        from batch_v2 import report
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/"report.xml"
            path.write_text('<testsuite><testcase classname="tests.test_ler_ec_l_native" name="test_exact[EC-L-01]"/></testsuite>')
            result=report(ROOT,path,"plus","example","1","1",0,"LER")
        self.assertEqual(result["certification_pass_count"],0)
        self.assertEqual(result["counts"],{"REVIEW_TEST_OK":1,"REVIEW_NO_MAPPED_TEST":539})
        self.assertTrue(all(r["certification"]=="REVIEW" for r in result["rows"]))
        self.assertEqual(len(result["mapping_sha256"]),64)

    def test_mv153_reviewed_native_groups(self):
        ids = ["MV-D-14", "MV-D-15", "MV-D-16", "MV-D-17", "MV-G-03", "MV-G-04"]
        xml = """<testsuite>
        <testcase classname="tests.test_matrices_mv_d01_l17" name="test_mv_d_rref_rows_are_exact"/>
        <testcase classname="tests.test_matrices_mv_d01_l17" name="test_mv_d_lu_is_verified_without_pivoting"/>
        <testcase classname="tests.test_matrices_mv_d01_l17" name="test_mv_d_gram_schmidt_is_orthogonal_without_normalizing"><failure/></testcase>
        <testcase classname="tests.test_matrices_mv_g01_l22" name="test_mv_g_03_04_cross[MV-G-03-expected_cells0]"/>
        <testcase classname="tests.test_matrices_mv_g01_l22" name="test_mv_g_03_04_cross[MV-G-04-expected_cells1]"/>
        <testcase classname="tests.test_matrices_mv_g01_l22" name="test_mv_g_03_04_cross[MV-G-04-expected_cells0]"/>
        <testcase classname="foreign.test_matrices_mv_g01_l22" name="test_mv_g_03_04_cross[MV-G-04-expected_cells1]"/>
        <testcase classname="tests.test_matrices_mv_d01_l17" name="test_mv_d_lu_reports_zero_pivot_instead_of_pivoting"/>
        </testsuite>"""
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/"mv153.xml"
            path.write_text(xml)
            mapped, other = observations(path, ids, "MV153")
        for case in ("MV-D-14", "MV-D-15", "MV-D-16", "MV-G-03", "MV-G-04"):
            self.assertEqual(row_state(mapped[case]), "REVIEW_TEST_OK")
            self.assertEqual(len(mapped[case]), 1)
        self.assertEqual(row_state(mapped["MV-D-17"]), "FAIL_OBSERVED")
        self.assertEqual(len(other), 3)
        self.assertEqual([r["mapping_basis"] for r in other[:2]], ["unverified_native_group"]*2)

    def test_mv153_group_fails_closed_on_partial_scope_and_duplicate(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/"mv153.xml"
            path.write_text('<testsuite><testcase classname="tests.test_matrices_mv_d01_l17" name="test_mv_d_rref_rows_are_exact"/><testcase classname="tests.test_matrices_mv_d01_l17" name="test_mv_d_rref_rows_are_exact"/></testsuite>')
            partial, other = observations(path, ["MV-D-14"], "MV153")
            self.assertEqual(row_state(partial["MV-D-14"]), "REVIEW_NO_MAPPED_TEST")
            self.assertEqual(len(other), 2)
            mapped, other = observations(path, ["MV-D-14", "MV-D-15"], "MV153")
            self.assertEqual(row_state(mapped["MV-D-14"]), "REVIEW_DUPLICATE")
            self.assertEqual(row_state(mapped["MV-D-15"]), "REVIEW_DUPLICATE")
            self.assertFalse(other)

if __name__=="__main__":
    unittest.main()
