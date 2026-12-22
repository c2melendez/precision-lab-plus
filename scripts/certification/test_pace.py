"""Synthetic STEM-08 pace/SAC tests. Never product acceptance or PASS."""
import hashlib
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pace  # noqa: E402
from pace import sac_action, sac_from_pace, summarize  # noqa: E402

LITE = 'c2melendez/precision-lab-lite'
PLUS = 'c2melendez/precision-lab-plus'
PACE_BLOB = 'b1f1ab0c195d565b355eccb407c5b22665915333'
IDENTITY_FIELDS = ('line', 'repository', 'scope', 'criterion', 'cohort_sha256',
                   'before_sha', 'after_sha', 'start', 'end', 'evidence_ref')


def window(day, before, after, repo=PLUS, scope='S19-P01', **extra):
    return dict(line='SCI', scope=scope, repository=repo, criterion='PASS_SCOPED',
                cohort_sha256='a' * 64, mapping_sha256='b' * 64, denominator=10,
                before_sha=f'{day:040x}', after_sha=f'{day + 1:040x}',
                source_kind='REVIEWED_LOCAL_LEDGER', evidence_ref='synthetic:fixture',
                start=f'2026-11-01T{day - 1:02d}:00:00Z',
                end=f'2026-11-01T{day:02d}:00:00Z',
                accepted_before=before, accepted_after=after, **extra)


def case(**kw):
    return dict(source_kind='REVIEWED_CAUSAL_PROJECTION', scope='member/criterion',
                material_insufficiency=True, independent_work=True, authorized=True,
                cause_state='NEW', reviewed_cause_evidence=True,
                cause_evidence_ref='synthetic:cause',
                active_equivalent_intervention=False, outcome='NOT_EXECUTED',
                alternatives_exhausted=False, **kw)


class Provenance(unittest.TestCase):
    def test_local_instrument_is_the_reviewed_coordinator_blob(self):
        data = (Path(__file__).resolve().parent / 'pace.py').read_bytes()
        digest = hashlib.sha1(b'blob %d\0' % len(data) + data).hexdigest()
        self.assertEqual(digest, PACE_BLOB)


class PaceWindows(unittest.TestCase):
    def test_measure_no_history(self):
        observed = summarize({'windows': []})
        self.assertEqual(observed['decision'], 'MEASURE')
        self.assertEqual(observed['members'], [])
        self.assertEqual(observed['sac'], [])
        result = summarize({'windows': [window(1, [], ['a'])]})
        self.assertEqual(result['members'][0]['decision'], 'MEASURE')
        self.assertEqual(result['pairs'][0]['decision'], 'MEASURE_MISSING_MEMBER')
        self.assertEqual(result['sac'][0]['action'], 'MEASURE_AND_CONTINUE')

    def test_stall_and_slowdown(self):
        a = window(1, [], ['a', 'b'])
        b = window(2, ['a', 'b'], ['a', 'b', 'c', 'd'])
        c = window(3, ['a', 'b', 'c', 'd'], ['a', 'b', 'c', 'd', 'e', 'f'])
        d = window(4, ['a', 'b', 'c', 'd', 'e', 'f'], ['a', 'b', 'c', 'd', 'e', 'f', 'g'])
        report = summarize({'windows': [a, b, c, d]})['members'][0]
        self.assertEqual(report['baseline'], 2)
        self.assertIn('BELOW_BASELINE', report['signals'])
        stalled = summarize({'windows': [window(1, [], []), window(2, [], [])]})['members'][0]
        self.assertEqual(stalled['signals'], ['STALLED'])

    def test_positive_baseline_survives_intervening_zero_window(self):
        rows = [window(1, [], ['a', 'b']),
                window(2, ['a', 'b'], ['a', 'b', 'c', 'd']),
                window(3, ['a', 'b', 'c', 'd'], ['a', 'b', 'c', 'd', 'e', 'f']),
                window(4, ['a', 'b', 'c', 'd', 'e', 'f'], ['a', 'b', 'c', 'd', 'e', 'f']),
                window(5, ['a', 'b', 'c', 'd', 'e', 'f'], ['a', 'b', 'c', 'd', 'e', 'f', 'g'])]
        report = summarize({'windows': rows})['members'][0]
        self.assertEqual(report['baseline'], 2)
        self.assertEqual(report['signals'], ['BELOW_BASELINE'])
        self.assertEqual(report['decision'], 'DIAGNOSE')
        report = summarize({'windows': rows[:3] + rows[4:]})['members'][0]
        self.assertIsNone(report['baseline'])
        self.assertEqual(report['decision'], 'MEASURE')

    def test_revocation_and_no_double_count(self):
        report = summarize({'windows': [window(1, ['a', 'b'], ['b', 'c'])]})['members'][0]
        self.assertEqual((report['added'], report['revoked'], report['net']), (1, 1, 0))
        self.assertIn('REVOCATION', report['signals'])

    def test_pair_lag_requires_shared_mapping_and_time(self):
        a = window(1, [], ['a', 'b', 'c', 'd', 'e'], repo=LITE)
        b = window(1, [], ['x'], repo=PLUS)
        pair = summarize({'windows': [a, b]})['pairs'][0]
        self.assertEqual(pair['decision'], 'PRIORITIZE_LAGGING')
        self.assertEqual(pair['lagging'], PLUS)
        self.assertEqual(pair['coverage_floor'], .1)
        b['mapping_sha256'] = 'c' * 64
        self.assertEqual(summarize({'windows': [a, b]})['pairs'][0]['decision'],
                         'REVIEW_MAPPING_OR_TIME')

    def test_same_product_windows_never_sum_coverage_across_products(self):
        lite = window(1, [], ['a', 'b'], repo=LITE)
        plus = window(1, [], ['a', 'b'], repo=PLUS)
        result = summarize({'windows': [lite, plus]})
        self.assertEqual([row['coverage'] for row in result['members']], [.2, .2])
        self.assertEqual(result['members'][0]['repository'], LITE)
        self.assertEqual(result['members'][1]['repository'], PLUS)

    def test_invalid_windows_are_rejected(self):
        for patch in ({'accepted_after': ['a', 'a']}, {'source_kind': 'CI_SUCCESS'},
                      {'denominator': 0}, {'before_sha': 'abc'}, {'active_hours': 2},
                      {'active_hours': 0},
                      {'accepted_after': [str(i) for i in range(11)]}):
            item = window(1, [], ['a'])
            item.update(patch)
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                summarize({'windows': [item]})
        item = window(1, [], ['a'])
        with self.assertRaises(ValueError):
            summarize({'windows': [item, item]})
        with self.assertRaises(ValueError):
            summarize({'windows': [item, window(2, [], ['b'])]})

    def test_missing_time_is_not_treated_as_zero(self):
        report = summarize({'windows': [window(1, [], ['a'])]})['members'][0]
        self.assertIsNone(report['rate_active'])
        self.assertEqual(report['rate_basis'], 'rate_wall')
        self.assertEqual(report['wall_hours'], 1.0)
        with self.assertRaises(ValueError):
            summarize({'windows': [window(1, [], ['a'], active_hours=0)]})
        for field in ('start', 'end'):
            missing = window(1, [], ['a'])
            del missing[field]
            with self.subTest(field=field), self.assertRaises((KeyError, ValueError)):
                summarize({'windows': [missing]})
        with self.assertRaises(ValueError):
            summarize({})

    def test_changed_cohort_resets_baseline(self):
        a = window(1, [], ['a'])
        b = window(2, [], [])
        b['cohort_sha256'] = 'c' * 64
        self.assertEqual(summarize({'windows': [a, b]})['members'][0]['decision'], 'MEASURE')

    def test_unobserved_interval_resets_stall_and_accepts_independent_snapshot(self):
        a = window(1, [], [])
        b = window(3, [], [])
        report = summarize({'windows': [a, b]})['members'][0]
        self.assertEqual(report['decision'], 'MEASURE')
        self.assertEqual(report['history_boundary'], 'UNOBSERVED_INTERVAL')
        self.assertEqual(report['comparable_windows'], 1)
        b['accepted_before'] = ['x']
        b['accepted_after'] = ['x']
        report = summarize({'windows': [a, b]})['members'][0]
        self.assertEqual((report['accepted_count'], report['remaining_in_cohort']), (1, 9))
        self.assertEqual(report['net'], 0)

    def test_gap_prevents_stale_baseline_but_retains_fresh_revocation(self):
        rows = [window(1, [], ['a', 'b']),
                window(2, ['a', 'b'], ['a', 'b', 'c', 'd']),
                window(3, ['a', 'b', 'c', 'd'], ['a', 'b', 'c', 'd', 'e', 'f'])]
        rows.append(window(5, ['a', 'b', 'c', 'd', 'e', 'f'], ['a', 'b', 'c', 'd', 'e']))
        report = summarize({'windows': rows})['members'][0]
        self.assertIsNone(report['baseline'])
        self.assertEqual(report['signals'], ['REVOCATION'])
        self.assertEqual(report['decision'], 'DIAGNOSE')

    def test_same_boundary_requires_same_checkout(self):
        a = window(1, [], ['a'])
        b = window(2, ['a'], ['a', 'b'])
        b['before_sha'] = 'f' * 40
        with self.assertRaisesRegex(ValueError, 'contradictory boundary checkout'):
            summarize({'windows': [a, b]})

    def test_completed_cohort_not_stalled(self):
        a = window(1, [], ['a'])
        a['denominator'] = 1
        b = window(2, ['a'], ['a'])
        b['denominator'] = 1
        self.assertEqual(summarize({'windows': [a, b]})['members'][0]['decision'],
                         'COMPLETE_COHORT')

    def test_fixed_cohort_rejects_inconsistent_denominator(self):
        a = window(1, [], ['a'])
        b = window(3, [], ['b'])
        b['denominator'] = 11
        with self.assertRaisesRegex(ValueError, 'contradictory fixed cohort denominator'):
            summarize({'windows': [a, b]})

    def test_fixed_cohort_rejects_excess_distinct_ids_across_windows(self):
        a = window(1, [], ['a', 'b'])
        a['denominator'] = 2
        b = window(3, [], ['c', 'd'])
        b['denominator'] = 2
        with self.assertRaisesRegex(ValueError, 'observed IDs exceed fixed cohort across windows'):
            summarize({'windows': [a, b]})
        b['cohort_sha256'] = 'c' * 64
        self.assertEqual(summarize({'windows': [a, b]})['members'][0]['decision'],
                         'COMPLETE_COHORT')

    def test_fixed_cohort_allows_revoked_and_restored_ids_across_gap(self):
        a = window(1, [], ['a', 'b'])
        a['denominator'] = 2
        b = window(3, ['a'], ['a', 'b'])
        b['denominator'] = 2
        report = summarize({'windows': [a, b]})['members'][0]
        self.assertEqual(report['decision'], 'COMPLETE_COHORT')
        self.assertEqual(report['history_boundary'], 'UNOBSERVED_INTERVAL')


class SacActions(unittest.TestCase):
    def action(self, **kw):
        item = case()
        item.update(kw)
        result = sac_action(item)
        self.assertEqual(result['authority'], 'DIAGNOSTIC_ONLY_NO_PASS_NO_REUSE_NO_DISPATCH')
        self.assertTrue(result['continue_independent'])
        return result['action']

    def test_no_diagnosis_without_evidence(self):
        self.assertEqual(self.action(reviewed_cause_evidence=False), 'INVESTIGATE')
        self.assertEqual(self.action(cause_state='UNKNOWN'), 'INVESTIGATE')

    def test_recover_not_duplicate(self):
        self.assertEqual(self.action(active_equivalent_intervention=True), 'RECOVER_EXISTING')
        self.assertEqual(self.action(cause_state='CORREGIDA_CANDIDATA'), 'VERIFY_CANDIDATE')
        self.assertEqual(self.action(cause_state='INTEGRADA'), 'VERIFY_CONSUMPTION')

    def test_recurrence(self):
        self.assertEqual(self.action(cause_state='SUPERADA'), 'REOPEN_AND_INVESTIGATE')

    def test_intervention_and_regression(self):
        self.assertEqual(self.action(), 'INTERVENE')
        self.assertEqual(self.action(outcome='REGRESSION'), 'REVERT_AND_DIAGNOSE')
        self.assertEqual(self.action(outcome='INSUFFICIENT'), 'CHANGE_METHOD')

    def test_regression_is_material_even_without_shortfall_flag(self):
        self.assertEqual(self.action(material_insufficiency=False, outcome='REGRESSION'),
                         'REVERT_AND_DIAGNOSE')
        self.assertEqual(self.action(material_insufficiency=False, outcome='REGRESSION',
                                     reviewed_cause_evidence=False), 'INVESTIGATE')
        self.assertEqual(self.action(material_insufficiency=False, outcome='REGRESSION',
                                     authorized=False), 'REVIEW_AUTHORITY')
        self.assertEqual(self.action(material_insufficiency=False, outcome='FAVORABLE'),
                         'CONTINUE')

    def test_invalid_causal_outcome_is_not_silent_continuation(self):
        for bad in ('REGRESION', 'UNKNOWN', '', None):
            with self.subTest(outcome=bad), self.assertRaisesRegex(
                    ValueError, 'invalid outcome'):
                self.action(material_insufficiency=False, outcome=bad)
            with self.subTest(recovery=bad), self.assertRaisesRegex(
                    ValueError, 'invalid outcome'):
                self.action(active_equivalent_intervention=True, outcome=bad)
        self.assertEqual(self.action(active_equivalent_intervention=True,
                                     outcome='REGRESSION'), 'RECOVER_EXISTING')
        self.assertEqual(self.action(cause_state='UNKNOWN',
                                     outcome='REGRESSION'), 'INVESTIGATE')
        self.assertEqual(self.action(active_equivalent_intervention=False,
                                     outcome='REGRESSION'), 'REVERT_AND_DIAGNOSE')
        self.assertEqual(self.action(active_equivalent_intervention=True,
                                     outcome='REGRESSION', authorized=False),
                         'REVIEW_AUTHORITY')

    def test_feedback_not_report(self):
        self.assertEqual(self.action(outcome='FAVORABLE', no_regression_verified=False),
                         'VERIFY_OUTCOME')
        self.assertEqual(self.action(outcome='FAVORABLE', no_regression_verified=True,
                                     comparison_verified=True,
                                     comparison_ref='synthetic:comparison',
                                     regression_ref='synthetic:regression',
                                     feedback_consumed=False), 'APPLY_FEEDBACK')
        self.assertEqual(self.action(outcome='FAVORABLE', no_regression_verified=True,
                                     comparison_verified=True,
                                     comparison_ref='synthetic:comparison',
                                     regression_ref='synthetic:regression',
                                     feedback_consumed=True,
                                     feedback_ref='synthetic:feedback'), 'CONTINUE')

    def test_exhaustion_requires_receipts(self):
        self.assertEqual(self.action(alternatives_exhausted=True, outcome='INSUFFICIENT'),
                         'INVESTIGATE_ALTERNATIVES')
        self.assertEqual(self.action(
            alternatives_exhausted=True, outcome='INSUFFICIENT',
            attempt_refs=['reviewed:attempt'], alternatives_reviewed=True,
            residual_verified=True, owner_decision_identified=True,
            alternatives_ref='synthetic:alternatives', residual_ref='synthetic:residual',
            owner_decision_ref='synthetic:decision'), 'ESCALATE_EXHAUSTED')

    def test_reserved_decision(self):
        self.assertEqual(self.action(authorized=False), 'REVIEW_AUTHORITY')
        self.assertEqual(self.action(authorized=False,
                                     owner_decision_ref='synthetic:decision'),
                         'ESCALATE_RESERVED_DECISION')

    def test_invalid_input(self):
        for bad in ({'source_kind': 'CI_SUCCESS'}, {'authorized': 'yes'},
                    {'cause_state': 'PASS'}):
            item = case()
            item.update(bad)
            with self.assertRaises(ValueError):
                sac_action(item)


class SacProjectionBinding(unittest.TestCase):
    def test_duplicate_measured_identity_is_rejected(self):
        report = summarize({'windows': [window(1, [], []), window(2, [], [])]})['members'][0]
        self.assertEqual(len(sac_from_pace([report], [], [])), 1)
        with self.assertRaisesRegex(ValueError, 'duplicate measured report identity'):
            sac_from_pace([report, dict(report)], [], [])
        with self.assertRaisesRegex(ValueError, 'duplicate measured report identity'):
            sac_from_pace([report, dict(report, signals=[])], [], [])

    def test_native_pace_signal_requires_causal_investigation(self):
        rows = [window(1, [], []), window(2, [], [])]
        result = summarize({'windows': rows})
        self.assertEqual(result['sac'][0]['action'], 'INVESTIGATE')
        self.assertEqual(result['sac'][0]['signals'], ['STALLED'])
        self.assertEqual(summarize({'windows': rows[:1]})['sac'][0]['action'],
                         'MEASURE_AND_CONTINUE')

    def test_projection_is_bound_and_cannot_suppress_signal(self):
        rows = [window(1, [], []), window(2, [], [])]
        projection = case()
        projection.update({key: rows[-1][key] for key in IDENTITY_FIELDS})
        projection['material_insufficiency'] = False
        self.assertEqual(summarize({'windows': rows, 'causal_projections': [projection]})
                         ['sac'][0]['action'], 'INTERVENE')
        projection['active_equivalent_intervention'] = True
        self.assertEqual(summarize({'windows': rows, 'causal_projections': [projection]})
                         ['sac'][0]['action'], 'RECOVER_EXISTING')
        with self.assertRaises(ValueError):
            summarize({'windows': rows, 'causal_projections': [projection, projection]})
        projection['after_sha'] = 'c' * 40
        with self.assertRaises(ValueError):
            summarize({'windows': rows, 'causal_projections': [projection]})

    def test_bilateral_lag_and_early_shortfall(self):
        local = window(1, [], ['a', 'b', 'c', 'd', 'e'], repo=LITE)
        peer = window(1, [], ['x'], repo=PLUS)
        result = summarize({'windows': [local, peer]})
        lag = next(row for row in result['sac'] if row['repository'] == PLUS)
        self.assertIn('BILATERAL_LAG', lag['signals'])
        self.assertEqual(lag['action'], 'INVESTIGATE')
        projection = case()
        projection.update({key: local[key] for key in IDENTITY_FIELDS})
        self.assertEqual(summarize({'windows': [local],
                                    'causal_projections': [projection]})
                         ['sac'][0]['action'], 'INTERVENE')

    def test_favorable_projection_preserves_missing_baseline_measurement(self):
        rows = [window(1, [], ['a'])]
        projection = case()
        projection.update({key: rows[-1][key] for key in IDENTITY_FIELDS})
        projection.update(material_insufficiency=False, outcome='FAVORABLE',
                          no_regression_verified=True, comparison_verified=True,
                          comparison_ref='synthetic:comparison',
                          regression_ref='synthetic:regression',
                          feedback_consumed=True, feedback_ref='synthetic:feedback')
        observed = summarize({'windows': rows, 'causal_projections': [projection]})
        self.assertEqual(observed['members'][0]['decision'], 'MEASURE')
        self.assertEqual(observed['sac'][0]['action'], 'MEASURE_AND_CONTINUE')
        self.assertEqual(observed['sac'][0]['signals'], [])
        projection['material_insufficiency'] = True
        observed = summarize({'windows': rows, 'causal_projections': [projection]})
        self.assertEqual(observed['sac'][0]['action'], 'MEASURE_AND_CONTINUE')
        projection['feedback_consumed'] = False
        self.assertEqual(summarize({'windows': rows,
                                    'causal_projections': [projection]})
                         ['sac'][0]['action'], 'APPLY_FEEDBACK')

    def test_favorable_projection_cannot_suppress_measured_stall(self):
        rows = [window(1, [], []), window(2, [], [])]
        projection = case()
        projection.update({key: rows[-1][key] for key in IDENTITY_FIELDS})
        projection.update(outcome='FAVORABLE', no_regression_verified=True,
                          comparison_verified=True,
                          comparison_ref='synthetic:comparison',
                          regression_ref='synthetic:regression',
                          feedback_consumed=True, feedback_ref='synthetic:feedback')
        row = summarize({'windows': rows, 'causal_projections': [projection]})['sac'][0]
        self.assertEqual(row['signals'], ['STALLED'])
        self.assertEqual(row['action'], 'REOPEN_AND_INVESTIGATE')

    def test_causal_projection_requires_full_window_and_checkout_identity(self):
        rows = [window(1, [], ['a'])]
        projection = case()
        projection.update({key: rows[0][key] for key in IDENTITY_FIELDS})
        self.assertEqual(summarize({'windows': rows,
                                    'causal_projections': [projection]})
                         ['sac'][0]['action'], 'INTERVENE')
        for changes in ({'start': '2026-10-31T23:00:00Z'},
                        {'before_sha': 'c' * 40}):
            with self.assertRaisesRegex(ValueError, 'stale or unmatched'):
                summarize({'windows': [dict(rows[0], **changes)],
                           'causal_projections': [projection]})
        for field in ('start', 'before_sha'):
            incomplete = dict(projection)
            del incomplete[field]
            with self.assertRaisesRegex(ValueError, 'incomplete causal projection identity'):
                summarize({'windows': rows, 'causal_projections': [incomplete]})
        self.assertEqual(summarize({'windows': rows})['sac'][0]['action'],
                         'MEASURE_AND_CONTINUE')


if __name__ == '__main__':
    unittest.main()
