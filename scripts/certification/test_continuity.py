"""Meaningful invariants: no stale, incomplete, skipped or superseded green reuse."""
import copy
from datetime import datetime, timezone
import unittest
from continuity import CONTEXT, DIGESTS, scope_digest, fingerprint, manifest_tree, plan


class ContinuityTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 10, 16, 21, 0, tzinfo=timezone.utc)
        self.state = {'schema_version': 1, 'revision': 1, 'repository': 'o/r',
                      'technical_baseline_sha': 'old',
                      'canonical_branch': 'qa/cert', 'prose_only_paths': ['qa/certification/CURRENT_STATE.md'],
                      'next_action': {'id': 'SY-X-04', 'exit_criteria': 'exact sum'}, 'blockers': [],
                      'gates': {'unit': {'workflow': '.github/workflows/test.yml',
                                         'inputs': ['*'], 'acceptance_revision': 'v1'}}}
        self.base = {'src/math.ts': ['100644', 'blob', 'a'],
                     'qa/certification/cases.jsonl': ['100644', 'blob', 'b'],
                     'qa/certification/SG28_DISTRIBUTED_ACCEPTANCE.md': ['100644', 'blob', 'c'],
                     'scripts/certification/continuity.py': ['100644', 'blob', 'd'],
                     'qa/certification/CURRENT_STATE.md': ['100644', 'blob', 'e'],
                     'qa/certification/runner/12345.json': ['100644', 'blob', 'f']}
        self.trees = {'old': self.base, 'head': copy.deepcopy(self.base)}
        self.trees['head']['qa/certification/CURRENT_STATE.md'][2] = 'new prose'
        self.run = {'id': 1, 'path': '.github/workflows/test.yml', 'head_sha': 'old',
                    'created_at': '2026-10-16T20:00:00Z', 'run_attempt': 1,
                    'checkout_sha': 'old',
                    'status': 'completed', 'conclusion': 'success', 'logs_reviewed': True,
                    'evidence_executed': True,
                    'acceptance_revision': 'v1', 'jobs': [{'id': 20, 'status': 'completed', 'conclusion': 'success'}]}
        self.live = {'repository': 'o/r', 'branch': 'qa/cert', 'head_sha': 'head',
                     'fetched_at': '2026-10-16T21:00:00Z', 'runs': [self.run]}

        self.row = dict.fromkeys(DIGESTS, 'a' * 64)
        self.row.update(matrix='IN625', id='SY-X-04', criterion='parse',
                        channel='desktop', domain='real', layer='syntax')
        self.live['criterion_scopes'] = {'unit': [self.row]}
        self.run['repository'] = self.live['repository']
        self.bind_scope()

    def bind_scope(self):
        inputs = fingerprint(self.base, self.state['gates']['unit'], self.state['prose_only_paths'])
        digest = scope_digest(self.live['criterion_scopes']['unit'], 'o/r', 'qa/cert', 'unit', inputs)
        self.run['scope_receipt'] = dict(repository='o/r', canonical_branch='qa/cert',
                                         checkout=self.run['checkout_sha'], run_id=1, attempt=1,
                                         job_ids=[20], scope_sha256=digest, reviewed=True)

    def test_scope_requires_every_dependency(self):
        for key in CONTEXT + DIGESTS:
            with self.subTest(key=key):
                original = self.row[key]
                self.row[key] = 'b' * 64
                self.assertEqual(self.decision(), 'REVIEW')
                del self.row[key]
                self.assertEqual(self.decision(), 'REVIEW')
                self.row[key] = original

    def test_unbound_or_foreign_receipt(self):
        for key, value in [('repository', 'other/product'), ('run_attempt', 2),
                           ('scope_receipt', None), ('run_attempt', True)]:
            before = self.run[key]
            self.run[key] = value
            self.assertEqual(self.decision(), 'REVIEW')
            self.run[key] = before
        for key in list(self.run['scope_receipt']):
            before = self.run['scope_receipt'].pop(key)
            self.assertEqual(self.decision(), 'REVIEW')
            self.run['scope_receipt'][key] = before

    def test_no_transfer_across_layers_or_dynamic_gates(self):
        for key, value in [('layer', 'math'), ('criterion', 'S25'), ('criterion', 'S19')]:
            before = self.row[key]
            self.row[key] = value
            self.bind_scope()
            self.assertEqual(self.decision(), 'REVIEW')
            self.row[key] = before

    def test_exact_inventory_not_order(self):
        rows = self.live['criterion_scopes']['unit']
        rows.append(dict(self.row, id='SY-X-05'))
        self.assertEqual(self.decision(), 'REVIEW')
        self.bind_scope()
        rows.reverse()
        self.assertEqual(self.decision(), 'REUSE')
        rows.append(self.row)
        self.assertEqual(self.decision(), 'REVIEW')
        del self.live['criterion_scopes']
        self.assertEqual(self.decision(), 'REVIEW')

    IDENTITY = {'criterion': 'SY-P-21', 'ids': ['SY-P-21', 'SY-P-22'],
                'source': 'syntax309', 'channel': 'latex', 'domain': 'real',
                'environment': 'ubuntu-24.04', 'tool': 'algebrite-r324',
                'fixture': 'syntax309_cases.jsonl', 'oracle': 'sympy-1.13'}

    def test_reuse_identity_receipt_must_match_gate_identity(self):
        gate = self.state['gates']['unit']
        gate['reuse_identity_required'] = True
        gate['reuse_identity'] = copy.deepcopy(self.IDENTITY)
        self.bind_scope()
        self.run['reuse_identity'] = copy.deepcopy(self.IDENTITY)
        self.run['reuse_identity']['ids'].reverse()
        self.assertEqual(self.decision(), 'REUSE')
        del self.run['reuse_identity']
        self.assertEqual(self.decision(), 'REVIEW')
        self.run['reuse_identity'] = dict(self.IDENTITY, oracle='other-oracle')
        self.assertEqual(self.decision(), 'REVIEW')
        self.run['reuse_identity'] = copy.deepcopy(self.IDENTITY)
        gate['reuse_identity'] = dict(self.IDENTITY, oracle='other-oracle')
        self.assertEqual(self.decision(), 'REVIEW')

    def test_receipt_identity_is_ignored_when_gate_does_not_require_it(self):
        gate = self.state['gates']['unit']
        gate['reuse_identity'] = copy.deepcopy(self.IDENTITY)
        self.bind_scope()
        self.assertEqual(self.decision(), 'REUSE')
        self.run['reuse_identity'] = dict(self.IDENTITY, oracle='other-oracle')
        self.assertEqual(self.decision(), 'REUSE')

    def test_identity_order_does_not_invalidate_an_equivalent_receipt(self):
        gate = self.state['gates']['unit']
        gate['reuse_identity'] = copy.deepcopy(self.IDENTITY)
        stable = fingerprint(self.base, gate, self.state['prose_only_paths'])
        gate['reuse_identity']['ids'].reverse()
        self.assertEqual(fingerprint(self.base, gate, self.state['prose_only_paths']), stable)

    def test_malformed_reuse_identity_fails_closed(self):
        gate = self.state['gates']['unit']
        for identity in (dict(self.IDENTITY, oracle=''),
                         {k: v for k, v in self.IDENTITY.items() if k != 'oracle'},
                         dict(self.IDENTITY, product='lite'),
                         dict(self.IDENTITY, ids=[]),
                         dict(self.IDENTITY, ids=['SY-P-21', 'SY-P-21']),
                         dict(self.IDENTITY, tool=None)):
            with self.subTest(identity=identity):
                gate['reuse_identity'] = identity
                with self.assertRaises(ValueError):
                    self.decision()

    def test_required_identity_blocks_reuse_without_it(self):
        gate = self.state['gates']['unit']
        gate['reuse_identity_required'] = True
        self.bind_scope()
        result = plan(self.state, self.live, self.trees.__getitem__, self.now)['gates'][0]
        self.assertEqual(result['decision'], 'REVIEW')
        self.assertIn('identity', result['reason'])
        gate['reuse_identity'] = copy.deepcopy(self.IDENTITY)
        self.bind_scope()
        self.run['reuse_identity'] = copy.deepcopy(self.IDENTITY)
        self.assertEqual(self.decision(), 'REUSE')

    def test_identity_requirement_must_be_boolean(self):
        self.state['gates']['unit']['reuse_identity_required'] = 'yes'
        with self.assertRaises(ValueError):
            self.decision()
    def decision(self):
        return plan(self.state, self.live, self.trees.__getitem__, self.now)['gates'][0]['decision']

    def test_doc_only_reuses_prior_technical_sha_without_new_pass(self):
        self.assertEqual(self.decision(), 'REUSE')
        result = plan(self.state, self.live, self.trees.__getitem__, self.now)
        self.assertEqual(result['state_status'], 'CURRENT')
        self.assertEqual(result['next_action']['id'], 'SY-X-04')

    def test_unrecorded_technical_head_suppresses_stale_next_objective(self):
        self.trees['head']['src/math.ts'][2] = 'new technical commit'
        result = plan(self.state, self.live, self.trees.__getitem__, self.now)
        self.assertEqual(result['state_status'], 'RECONCILE')
        self.assertIsNone(result['next_action'])
        self.assertEqual(result['gates'][0]['decision'], 'RUN')

    def test_missing_baseline_suppresses_stale_next_objective(self):
        self.state['technical_baseline_sha'] = 'unavailable'
        result = plan(self.state, self.live, self.trees.__getitem__, self.now)
        self.assertEqual(result['state_status'], 'REFRESH')
        self.assertIsNone(result['next_action'])

    def test_reconciled_head_separate_from_accepted_baseline(self):
        self.trees['head']['src/math.ts'][2] = 'new reviewed work'
        self.state['reconciled_head_sha'] = 'head'
        result = plan(self.state, self.live, self.trees.__getitem__, self.now)
        self.assertEqual(result['state_status'], 'CURRENT')
        self.assertEqual(result['accepted_baseline_sha'], 'old')
        self.assertEqual(result['next_action']['id'], 'SY-X-04')
        self.assertEqual(result['gates'][0]['decision'], 'RUN')
        self.trees['later'] = copy.deepcopy(self.trees['head'])
        self.trees['later']['src/math.ts'][2] = 'unreviewed change'
        self.live['head_sha'] = 'later'
        self.assertIsNone(plan(self.state, self.live, self.trees.__getitem__, self.now)['next_action'])

    def test_missing_reconciled_head_fails_closed(self):
        self.state['reconciled_head_sha'] = 'missing'
        self.assertEqual(plan(self.state, self.live, self.trees.__getitem__, self.now)['state_status'], 'REFRESH')

    def test_shadow_scope_never_changes_active_decision(self):
        gate = self.state['gates']['unit']
        old = fingerprint(self.base, gate, self.state['prose_only_paths'])
        gate['shadow_inputs'] = ['src/*', '.github/workflows/test.yml']
        self.assertEqual(fingerprint(self.base, gate, self.state['prose_only_paths']), old)
        self.trees['head']['qa/certification/cases.jsonl'][2] = 'changed'
        result = plan(self.state, self.live, self.trees.__getitem__, self.now)['gates'][0]
        self.assertEqual(result['decision'], 'RUN')
        self.assertFalse(result['shadow_scope_active'])
        self.assertEqual(result['shadow_input_fingerprint'], fingerprint(self.base, dict(gate, inputs=gate['shadow_inputs']), self.state['prose_only_paths']))

    def test_shadow_compares_actual_checkout_without_promoting_reuse(self):
        gate = self.state['gates']['unit']
        gate['shadow_inputs'] = ['src/*', '.github/workflows/test.yml']
        self.trees['head']['qa/certification/cases.jsonl'][2] = 'changed'
        result = plan(self.state, self.live, self.trees.__getitem__, self.now)['gates'][0]
        self.assertEqual(result['decision'], 'RUN')
        observation = result['shadow_comparison']
        self.assertEqual(observation['status'], 'SHADOW_MATCH_ONLY')
        self.assertEqual(observation['authority'], 'OBSERVATION_ONLY_NO_REUSE')
        self.assertEqual(observation['excluded_active_changes'], ['qa/certification/cases.jsonl'])
        self.assertEqual(observation['shadow_changed_paths'], [])
        del self.trees['head']['src/math.ts']
        result = plan(self.state, self.live, self.trees.__getitem__, self.now)['gates'][0]
        self.assertEqual(result['decision'], 'RUN')
        self.assertEqual(result['shadow_comparison']['status'], 'SHADOW_DIFFERS')
        self.assertEqual(result['shadow_comparison']['shadow_changed_paths'], ['src/math.ts'])

    def test_shadow_does_not_substitute_event_or_older_checkout(self):
        self.state['gates']['unit']['shadow_inputs'] = ['src/*', '.github/workflows/test.yml']
        recent = dict(self.run, id=2, created_at='2026-10-16T20:30:00Z',
                      head_sha='head', checkout_sha=None, status='in_progress', conclusion=None)
        self.live['runs'] = [self.run, recent]
        r = plan(self.state, self.live, self.trees.__getitem__, self.now)['gates'][0]
        self.assertEqual(r['decision'], 'WAIT')
        self.assertEqual(r['shadow_comparison']['run_id'], 2)
        self.assertEqual(r['shadow_comparison']['status'], 'UNVERIFIED_CHECKOUT')
        self.assertNotIn('excluded_active_changes', r['shadow_comparison'])
        recent.update(checkout_sha='unavailable', status='completed', conclusion='failure')
        r = plan(self.state, self.live, self.trees.__getitem__, self.now)['gates'][0]
        self.assertEqual(r['decision'], 'REFRESH')
        self.assertEqual(r['shadow_comparison']['status'], 'UNVERIFIED_CHECKOUT')

    def test_external_security_evidence_not_reused(self):
        self.state['gates']['unit']['allow_reuse'] = False
        self.assertEqual(self.decision(), 'REVIEW')

    def test_expired_gate_evidence_not_reused(self):
        self.state['gates']['unit']['max_evidence_age_hours'] = 0.5
        self.assertEqual(self.decision(), 'REVIEW')

    def test_generated_runner_record_does_not_invalidate_evidence(self):
        self.trees['head'] = copy.deepcopy(self.base)
        self.trees['head']['qa/certification/runner/12345.json'][2] = 'new generated record blob'
        self.assertEqual(self.decision(), 'REUSE')
        result = plan(self.state, self.live, self.trees.__getitem__, self.now)
        self.assertEqual(result['state_status'], 'CURRENT')

    def test_each_technical_input_invalidates_evidence(self):
        paths = ['src/math.ts', 'qa/certification/cases.jsonl',
                 'qa/certification/SG28_DISTRIBUTED_ACCEPTANCE.md',
                 'scripts/certification/continuity.py', '.github/workflows/test.yml',
                 'package-lock.json', 'backend/requirements.txt', 'tests/regression.ts',
                 'qa/certification/runner/manifest.json']
        for path in paths:
            with self.subTest(path=path):
                self.trees['head'] = copy.deepcopy(self.base)
                self.trees['head'][path] = ['100644', 'blob', 'changed']
                self.assertEqual(self.decision(), 'RUN')

    def test_running_identical_inputs_wait(self):
        self.run.update(status='in_progress', conclusion=None)
        self.assertEqual(self.decision(), 'WAIT')

    def test_failure_requires_diagnosis(self):
        self.run['conclusion'] = 'failure'
        self.assertEqual(self.decision(), 'DIAGNOSE')

    def test_newer_failure_supersedes_green(self):
        bad = dict(self.run, id=2, conclusion='failure', created_at='2026-10-16T20:30:00Z')
        self.live['runs'] = [self.run, bad]
        self.assertEqual(self.decision(), 'DIAGNOSE')

    def test_retry_attempt_supersedes_green(self):
        bad = dict(self.run, run_attempt=2, conclusion='failure')
        self.live['runs'] = [self.run, bad]
        self.assertEqual(self.decision(), 'DIAGNOSE')

    def test_success_with_skipped_job_cannot_reuse(self):
        self.run['jobs'][0]['conclusion'] = 'skipped'
        self.assertEqual(self.decision(), 'REVIEW')

    def test_skip_only_green_without_executed_origin_cannot_reuse(self):
        self.run['evidence_executed'] = False
        self.assertEqual(self.decision(), 'REVIEW')
        del self.run['evidence_executed']
        self.assertEqual(self.decision(), 'REVIEW')

    def test_unreviewed_logs_or_acceptance_cannot_reuse(self):
        self.run['logs_reviewed'] = False
        self.assertEqual(self.decision(), 'REVIEW')
        self.run['logs_reviewed'] = True
        self.state['gates']['unit']['acceptance_revision'] = 'v2'
        self.assertEqual(self.decision(), 'REVIEW')

    def test_green_event_sha_without_checkout_requires_review(self):
        del self.run['checkout_sha']
        self.assertEqual(self.decision(), 'REVIEW')

    def test_pr_checkout_with_different_technical_inputs_cannot_reuse(self):
        self.run['head_sha'] = 'head'
        self.trees['merge'] = copy.deepcopy(self.base)
        self.trees['merge']['src/math.ts'][2] = 'different merge input'
        self.run['checkout_sha'] = 'merge'
        self.assertEqual(self.decision(), 'REVIEW')

    def test_pr_checkout_equivalent_uses_real_origin_not_event_sha(self):
        self.trees['merge'] = copy.deepcopy(self.base)
        self.trees['unrelated_event_head'] = {'unrelated': ['100644', 'blob', 'x']}
        self.run.update(head_sha='unrelated_event_head', checkout_sha='merge')
        self.bind_scope()
        result = plan(self.state, self.live, self.trees.__getitem__, self.now)['gates'][0]
        self.assertEqual(result['decision'], 'REUSE')
        self.assertEqual(result['evidence_sha'], 'merge')
        self.assertEqual(result['event_head_sha'], 'unrelated_event_head')

    def test_unknown_checkout_requires_refresh(self):
        self.run['checkout_sha'] = 'unavailable'
        self.assertEqual(self.decision(), 'REFRESH')

    def test_newer_unavailable_checkout_blocks_older_green(self):
        newer = dict(self.run, id=2, created_at='2026-10-16T20:30:00Z',
                     checkout_sha='unavailable')
        self.live['runs'] = [self.run, newer]
        self.assertEqual(self.decision(), 'REFRESH')

    def test_mismatched_checkout_on_equivalent_documentary_event(self):
        self.trees['merge'] = copy.deepcopy(self.base)
        self.trees['merge']['src/math.ts'][2] = 'new input'
        self.run['checkout_sha'] = 'merge'
        self.assertEqual(self.decision(), 'REVIEW')

    def test_incomplete_or_duplicate_jobs_cannot_reuse(self):
        job = copy.deepcopy(self.run['jobs'][0])
        self.run['jobs'] = [job, dict(job)]
        self.assertEqual(self.decision(), 'REVIEW')
        self.run['jobs'] = [dict(job, status='in_progress')]
        self.assertEqual(self.decision(), 'REVIEW')
        self.run['jobs'] = [dict(job, id=None)]
        self.assertEqual(self.decision(), 'REVIEW')

    def test_expired_or_future_snapshot_fails_closed(self):
        for value in ['2026-10-16T20:44:59Z', '2026-10-16T21:01:00Z']:
            self.live['fetched_at'] = value
            with self.assertRaises(ValueError):
                self.decision()

    def test_wrong_branch_fails_closed(self):
        self.live['branch'] = 'main'
        with self.assertRaises(ValueError):
            self.decision()

    def test_deleted_input_invalidates(self):
        del self.trees['head']['src/math.ts']
        self.assertEqual(self.decision(), 'RUN')

    def test_unavailable_evidence_source_refreshes(self):
        del self.trees['old']
        self.assertEqual(self.decision(), 'REFRESH')

    def test_manifest_rejects_duplicate_paths_and_ambiguous_completeness(self):
        row = {'path': 'src/math.ts', 'mode': '100644', 'type': 'blob', 'sha': 'a'*40}
        self.assertEqual(manifest_tree({'commits': {'head': {'truncated': False, 'tree': [row]}}}, 'head'),
                         {'src/math.ts': ['100644', 'blob', 'a'*40]})
        for source in ({'truncated': False, 'tree': [row, dict(row, sha='b'*40)]},
                       {'truncated': 0, 'tree': [row]},
                       {'tree': [row]}):
            with self.subTest(source=source), self.assertRaises(ValueError):
                manifest_tree({'commits': {'head': source}}, 'head')

    def test_manifest_rejects_truncated_tree(self):
        with self.assertRaises(ValueError):
            manifest_tree({'commits': {'head': {'truncated': True, 'tree': []}}}, 'head')


if __name__ == '__main__':
    unittest.main()
