import unittest

from redundancy import RedundancyError, measure

A = 'a' * 40
B = 'b' * 40


def unit(**overrides):
    row = {'unit_id': 'u-1', 'obligation': 'S19-BATCH-01', 'checkout': A,
           'environment': {'os': 'linux', 'python': '3.14'},
           'commands': ['pytest -q tests/math'], 'inputs': ['src/math.py'],
           'results': ['12 passed'], 'effects': ['junit.xml']}
    row.update(overrides)
    return row


class MaterialIdentity(unittest.TestCase):
    def test_duplicate_requires_same_obligation_and_outcome(self):
        report = measure([unit(), unit(unit_id='u-2')])
        self.assertEqual(report['material_duplicates'], [['u-1', 'u-2']])
        self.assertEqual(report['shared_evidence'], [])
        self.assertEqual(report['conflicting_repeats'], [])

    def test_same_execution_for_other_obligation_is_shared_not_duplicate(self):
        report = measure([unit(), unit(unit_id='u-2', obligation='S19-BATCH-02')])
        self.assertEqual(report['material_duplicates'], [])
        self.assertEqual(report['shared_evidence'], [['u-1', 'u-2']])

    def test_same_material_with_other_outcome_is_conflict_signal(self):
        report = measure([unit(), unit(unit_id='u-2', results=['13 passed'])])
        self.assertEqual(report['conflicting_repeats'], [['u-1', 'u-2']])
        self.assertEqual(report['material_duplicates'], [])
        report = measure([unit(), unit(unit_id='u-2', effects=['other.xml'])])
        self.assertEqual(report['conflicting_repeats'], [['u-1', 'u-2']])

    def test_each_material_dimension_breaks_identity(self):
        for change in ({'checkout': B}, {'environment': {'os': 'windows'}},
                       {'commands': ['pytest -q tests/other']},
                       {'inputs': ['src/other.py']}):
            with self.subTest(change=change):
                report = measure([unit(), unit(unit_id='u-2', **change)])
                self.assertEqual(report['material_groups'], [])
                self.assertEqual(report['material_duplicates'], [])

    def test_result_and_effect_do_not_define_material_identity(self):
        report = measure([unit(), unit(unit_id='u-2', results=['12 passed'],
                                       effects=['junit.xml'])])
        self.assertEqual(len(report['material_groups']), 1)
        report = measure([unit(), unit(unit_id='u-2', results=['other'],
                                       effects=['other.xml'])])
        self.assertEqual(report['material_groups'], [['u-1', 'u-2']])

    def test_environment_key_order_is_canonical(self):
        report = measure([unit(), unit(unit_id='u-2',
                                       environment={'python': '3.14', 'os': 'linux'})])
        self.assertEqual(report['material_duplicates'], [['u-1', 'u-2']])

    def test_dimension_overlap_counts_pairs(self):
        report = measure([unit(), unit(unit_id='u-2'),
                          unit(unit_id='u-3', checkout=B, commands=['other'])])
        self.assertEqual(report['dimension_overlap']['checkout'], 1)
        self.assertEqual(report['dimension_overlap']['commands'], 1)
        self.assertEqual(report['dimension_overlap']['results'], 3)

    def test_narrow_execution_subsumed_by_wider_is_a_signal(self):
        wider = unit(unit_id='u-wide', commands=['pytest -q tests/math', 'npm test'],
                     inputs=['src/math.py', 'src/ui.ts'])
        narrow = unit(unit_id='u-narrow')
        report = measure([narrow, wider])
        self.assertEqual(report['subsumed_by_wider'],
                         [{'narrow': 'u-narrow', 'wider': 'u-wide',
                           'reason': 'narrow commands are a strict subset of a wider execution on the same checkout/environment'}])

    def test_signal_never_grants_pass_or_reuse(self):
        report = measure([unit(), unit(unit_id='u-2')])
        self.assertEqual(report['adjudication'], 'NONE_SIGNAL_ONLY')
        self.assertFalse(report['grants_pass'])
        self.assertFalse(report['reuses_evidence'])
        self.assertNotIn('pass', ' '.join(report).lower().replace('grants_pass', ''))


class Validation(unittest.TestCase):
    def test_malformed_units_are_rejected(self):
        bad = [unit(unit_id=''), unit(checkout='HEAD'), unit(checkout=A.upper()),
               unit(commands=['a', 'a']), unit(commands='pytest'),
               unit(environment={}), unit(obligation=' '), unit(results=[1]),
               dict(unit(), extra='x'), {'unit_id': 'x'}]
        for row in bad:
            with self.subTest(row=row), self.assertRaises(RedundancyError):
                measure([row])
        with self.assertRaises(RedundancyError):
            measure([])
        with self.assertRaises(RedundancyError):
            measure('not-a-list')
        with self.assertRaises(RedundancyError):
            measure([unit(), unit()])


if __name__ == '__main__':
    unittest.main()
