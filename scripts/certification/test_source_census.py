import unittest
from source_census import scan_text, census, ROOT

class SourceCensusTests(unittest.TestCase):
    def test_first_cell_only_and_recording_section(self):
        rows=scan_text("# Operations\n| LM-T-01 | expression |\n| see LM-T-02 | note |\n| LM-T-03..04 | range |\n## Registro de resultados\n| LM-T-01 | example |\n")
        self.assertEqual([r["id"] for r in rows],["LM-T-01","LM-T-01"])
        self.assertEqual([r["recording_example"] for r in rows],[False,True])
    def test_unverified_contract_metrics_remain_unknown(self):
        result=census(ROOT)
        self.assertEqual(len(result["matrices"]),9)
        self.assertEqual(result["authority"],"DIAGNOSTIC_ONLY_NO_PASS")
        for k in ("contractual_denominator","contractual_pass_count","global_percentage","net_accepted_delta"):
            self.assertIsNone(result[k])

if __name__=="__main__":
    unittest.main()
