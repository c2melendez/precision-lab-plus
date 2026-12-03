import unittest
from source_census import scan_text, census, ROOT, mapped_ler_ids

class SourceCensusTests(unittest.TestCase):
    def test_first_cell_only_and_recording_section(self):
        rows=scan_text("# Operations\n| LM-T-01 | expression |\n| see LM-T-02 | note |\n| LM-T-03..04 | range |\n## Plantilla de registro de resultados (copiar y completar)\n| LM-T-01 | example |\n")
        self.assertEqual([r["id"] for r in rows],["LM-T-01","LM-T-01"])
        self.assertEqual([r["recording_example"] for r in rows],[False,True])
    def test_unverified_contract_metrics_remain_unknown(self):
        result=census(ROOT)
        self.assertEqual(len(result["matrices"]),9)
        self.assertEqual(result["authority"],"DIAGNOSTIC_ONLY_NO_PASS")
        self.assertEqual(result["status"],"SOURCE_CENSUS_RECONSTRUCTED")
        self.assertEqual(result["raw_id_table_rows"],3457)
        self.assertEqual(result["candidate_case_rows"],3451)
        self.assertEqual(result["candidate_cohort_sha256"],"220241c4d87421bd373fb12b2beb33ccbedc7a4fd89b40a81bb5b43c043d6067")
        self.assertTrue(all(g["example_scope_ok"] for g in result["matrices"].values()))
        for k in ("contractual_denominator","contractual_pass_count","global_percentage","net_accepted_delta"):
            self.assertIsNone(result[k])

    def test_family_and_namespace_projection(self):
        result=census(ROOT)
        self.assertEqual(result["namespaced_unique_source_ids"],3451)
        for matrix in result["matrices"].values():
            self.assertEqual(sum(r["source_cases"] for r in matrix["source_families"].values()),
                             matrix["candidate_case_rows"])
        ler=result["matrices"]["LER"]
        self.assertEqual(ler["declared_native_witnesses"],276)
        self.assertEqual(ler["without_declared_witness"],264)
        self.assertEqual(sum(f["declared_native_witnesses"] for f in ler["source_families"].values()),276)
        self.assertTrue(all(f["contractual_accepted"] is None for f in ler["source_families"].values()))
        self.assertEqual(ler["source_families"]["LM-V"]["declared_native_witnesses"],0)
        self.assertIsNone(result["local_authority_inventory"]["contractual_scope_complete"])

    def test_manifest_shape_and_duplicate_rejection(self):
        self.assertEqual(mapped_ler_ids({"suite":["LM-M-01"]}),{"LM-M-01"})
        self.assertEqual(mapped_ler_ids({"module":{"test":["LM-M-01"]}}),{"LM-M-01"})
        with self.assertRaises(ValueError):
            mapped_ler_ids({"a":["LM-M-01"],"b":["LM-M-01"]})

if __name__=="__main__":
    unittest.main()
