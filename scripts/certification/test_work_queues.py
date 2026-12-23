import copy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import work_queues as wq  # noqa: E402

NOW = datetime(2026, 12, 21, 4, 0, tzinfo=timezone.utc)
A = 'a' * 40
B = 'b' * 40


def base(repo='c2melendez/precision-lab-plus'):
    return {'schema_version': 1, 'revision': 10, 'repository': repo,
            'canonical_branch': 'qa/syntax-audit-in625-a1', 'gates': {}, 'updated_utc': '2026-12-20T00:00:00Z'}


def scope(member='plus', ids=('S19-P01',), files=(), contract=None):
    return {'member': member, 'ids': list(ids), 'files': list(files), 'contract': contract}


def receipt(repo='c2melendez/precision-lab-plus', checkout=A, conclusion='success', run_id=500):
    return {'repository': repo, 'workflow': '.github/workflows/s19-mutation.yml', 'run_id': run_id,
            'run_attempt': 1, 'job_ids': [9, 7], 'checkout_sha': checkout, 'conclusion': conclusion}


def leased(state=None, holder='writer-1', sc=None):
    return wq.acquire_lease(state or base(), holder, sc or scope(), NOW)


def queued(**kw):
    s = leased()
    return wq.enqueue_execution(s, 'writer-1', 'att-001', scope(), A, NOW, **kw)


class Schema(unittest.TestCase):
    def test_historical_state_without_property_is_valid(self):
        self.assertIsNone(wq.validate(base()))
        self.assertEqual(wq.summary(base())['stem06_queues'], 'ABSENT')

    def test_unknown_repository_is_rejected(self):
        with self.assertRaises(wq.QueueError):
            wq.empty(base('c2melendez/other'))

    def test_attempt_in_two_queues_is_rejected(self):
        s = queued()
        dup = copy.deepcopy(s['stem06_queues']['execution'][0])
        dup['queue'] = 'adjudication'
        dup['receipt'] = receipt()
        s['stem06_queues']['adjudication'].append(dup)
        with self.assertRaises(wq.QueueError):
            wq.validate(s)

    def test_leaving_execution_without_receipt_is_rejected(self):
        s = queued()
        e = s['stem06_queues']['execution'].pop()
        e['queue'] = 'adjudication'
        s['stem06_queues']['adjudication'].append(e)
        with self.assertRaises(wq.QueueError):
            wq.validate(s)

    def test_lease_longer_than_maximum_is_rejected(self):
        with self.assertRaises(wq.QueueError):
            wq.acquire_lease(base(), 'writer-1', scope(), NOW, ttl=timedelta(hours=5))


class ExclusiveWriter(unittest.TestCase):
    def test_other_holder_cannot_take_overlapping_scope(self):
        s = leased()
        with self.assertRaises(wq.QueueError):
            wq.acquire_lease(s, 'writer-2', scope(ids=('S19-P01', 'S19-P02')), NOW)

    def test_disjoint_scope_can_be_leased_in_parallel(self):
        s = wq.acquire_lease(leased(), 'writer-2', scope(ids=('S19-P02',)), NOW)
        self.assertEqual(len(wq.active_leases(s['stem06_queues'], NOW)), 2)

    def test_expired_lease_does_not_block_next_session(self):
        s = leased()
        later = NOW + timedelta(hours=2)
        s = wq.acquire_lease(s, 'writer-2', scope(), later)
        self.assertEqual([l['holder'] for l in wq.active_leases(s['stem06_queues'], later)], ['writer-2'])

    def test_write_without_lease_is_rejected(self):
        with self.assertRaises(wq.QueueError):
            wq.enqueue_execution(base(), 'writer-1', 'att-001', scope(), A, NOW)

    def test_lease_must_cover_whole_scope(self):
        s = leased()
        with self.assertRaises(wq.QueueError):
            wq.enqueue_execution(s, 'writer-1', 'att-001', scope(ids=('S19-P01', 'S19-P09')), A, NOW)

    def test_other_member_scope_cannot_be_written(self):
        with self.assertRaises(wq.QueueError):
            wq.acquire_lease(base(), 'writer-1', scope(member='lite'), NOW)


class SeparateQueues(unittest.TestCase):
    def test_full_lifecycle_keeps_attempt_and_grants_no_pass(self):
        s = queued()
        s = wq.record_receipt(s, 'writer-1', 'att-001', receipt(), NOW)
        self.assertEqual(wq.summary(s, NOW)['adjudication'], ['att-001'])
        s = wq.adjudicate(s, 'writer-1', 'att-001', 'ACCEPT_FOR_INTEGRATION', 'S19', NOW, 'logs reviewed')
        self.assertEqual(wq.summary(s, NOW)['integration'], ['att-001'])
        s = wq.record_integration(s, 'writer-1', 'att-001', {'branch': 'qa/syntax-audit-in625-a1',
                                  'commit_sha': B, 'tree_sha': A, 'pr': 12}, NOW)
        closed = s['stem06_queues']['closed'][0]
        self.assertEqual((closed['attempt_id'], closed['outcome']), ('att-001', 'INTEGRATED'))
        self.assertFalse(closed['adjudication']['grants_pass'])
        self.assertEqual(closed['receipt']['job_ids'], [7, 9])

    def test_no_queue_skipping(self):
        s = queued()
        with self.assertRaises(wq.QueueError):
            wq.adjudicate(s, 'writer-1', 'att-001', 'ACCEPT_FOR_INTEGRATION', 'S19', NOW, 'x')
        with self.assertRaises(wq.QueueError):
            wq.record_integration(s, 'writer-1', 'att-001', {'branch': 'qa/syntax-audit-in625-a1',
                                  'commit_sha': B, 'tree_sha': A, 'pr': None}, NOW)

    def test_failed_receipt_cannot_be_accepted(self):
        s = wq.record_receipt(queued(), 'writer-1', 'att-001', receipt(conclusion='failure'), NOW)
        with self.assertRaises(wq.QueueError):
            wq.adjudicate(s, 'writer-1', 'att-001', 'ACCEPT_FOR_INTEGRATION', 'S19', NOW, 'x')
        s = wq.adjudicate(s, 'writer-1', 'att-001', 'REJECT', 'S19', NOW, 'failure classified')
        self.assertEqual(s['stem06_queues']['closed'][0]['outcome'], 'REJECTED')

    def test_review_stays_in_adjudication(self):
        s = wq.record_receipt(queued(), 'writer-1', 'att-001', receipt(), NOW)
        s = wq.adjudicate(s, 'writer-1', 'att-001', 'REVIEW', 'S19', NOW, 'logs pending')
        self.assertEqual(wq.summary(s, NOW)['adjudication'], ['att-001'])

    def test_integration_on_other_branch_is_rejected(self):
        s = wq.record_receipt(queued(), 'writer-1', 'att-001', receipt(), NOW)
        s = wq.adjudicate(s, 'writer-1', 'att-001', 'ACCEPT_FOR_INTEGRATION', 'S19', NOW, 'ok')
        with self.assertRaises(wq.QueueError):
            wq.record_integration(s, 'writer-1', 'att-001', {'branch': 'main', 'commit_sha': B,
                                  'tree_sha': A, 'pr': 1}, NOW)


class ReconcileAndRecover(unittest.TestCase):
    def test_open_attempt_blocks_duplicate_production(self):
        s = queued()
        self.assertEqual(wq.reconcile(s, scope())['decision'], 'WAIT_EXISTING')
        s = wq.acquire_lease(s, 'writer-1', scope(ids=('S19-P01', 'S19-P02')), NOW)
        with self.assertRaises(wq.QueueError):
            wq.enqueue_execution(s, 'writer-1', 'att-002', scope(ids=('S19-P01', 'S19-P02')), A, NOW)

    def test_open_candidate_must_be_reconciled_first(self):
        s = leased()
        cand = [{'ref': 'PR#106', 'scope': scope(ids=('S19-P01',))}]
        self.assertEqual(wq.reconcile(s, scope(), cand)['decision'], 'RECONCILE_CANDIDATE')
        with self.assertRaises(wq.QueueError):
            wq.enqueue_execution(s, 'writer-1', 'att-001', scope(), A, NOW, candidates=cand)

    def test_reused_attempt_id_is_rejected(self):
        s = wq.adjudicate(wq.record_receipt(queued(), 'writer-1', 'att-001', receipt(), NOW),
                          'writer-1', 'att-001', 'REJECT', 'S19', NOW, 'x')
        with self.assertRaises(wq.QueueError):
            wq.enqueue_execution(s, 'writer-1', 'att-001', scope(), A, NOW)

    def test_inexact_checkout_is_rejected(self):
        with self.assertRaises(wq.QueueError):
            wq.enqueue_execution(leased(), 'writer-1', 'att-001', scope(), 'HEAD', NOW)

    def test_recovery_plans_never_restart(self):
        s = queued()
        self.assertEqual(wq.recover_receipts(s, [])[0]['decision'], 'DISPATCH_ALLOWED')
        active = [{'id': 1, 'correlation': 'att-001', 'status': 'in_progress'}]
        self.assertEqual(wq.recover_receipts(s, active)[0]['decision'], 'WAIT')
        done = active + [{'id': 2, 'run_attempt': 2, 'correlation': 'att-001', 'status': 'completed'}]
        plan = wq.recover_receipts(s, done)[0]
        self.assertEqual((plan['decision'], plan['run_id'], plan['attempt_id']), ('RECOVER', 2, 'att-001'))

    def test_same_receipt_is_idempotent_different_is_rejected(self):
        s = wq.record_receipt(queued(), 'writer-1', 'att-001', receipt(), NOW)
        self.assertEqual(wq.record_receipt(s, 'writer-1', 'att-001', receipt(), NOW), s)
        with self.assertRaises(wq.QueueError):
            wq.record_receipt(s, 'writer-1', 'att-001', receipt(run_id=501), NOW)

    def test_receipt_with_other_checkout_or_repo_is_rejected(self):
        with self.assertRaises(wq.QueueError):
            wq.record_receipt(queued(), 'writer-1', 'att-001', receipt(checkout=B), NOW)
        with self.assertRaises(wq.QueueError):
            wq.record_receipt(queued(), 'writer-1', 'att-001', receipt(repo='c2melendez/precision-lab-lite'), NOW)


class Bilateral(unittest.TestCase):
    def _closed(self, repo, member, attempt):
        s = wq.acquire_lease(base(repo), 'wr-bi', scope(member=member), NOW)
        s = wq.enqueue_execution(s, 'wr-bi', attempt, scope(member=member), A, NOW, bilateral=True)
        s = wq.record_receipt(s, 'wr-bi', attempt, receipt(repo=repo), NOW)
        s = wq.adjudicate(s, 'wr-bi', attempt, 'ACCEPT_FOR_INTEGRATION', 'STEM-06', NOW, 'ok')
        return wq.record_integration(s, 'wr-bi', attempt, {'branch': 'qa/syntax-audit-in625-a1',
                                     'commit_sha': B, 'tree_sha': A, 'pr': 3}, NOW)

    def test_one_member_cannot_close_bilateral(self):
        plus = self._closed('c2melendez/precision-lab-plus', 'plus', 'p-1')
        self.assertEqual(plus['stem06_queues']['closed'][0]['outcome'], 'BILATERAL_PENDING')
        lite_open = wq.acquire_lease(base('c2melendez/precision-lab-lite'), 'wr-bi', scope(member='lite'), NOW)
        self.assertEqual(wq.bilateral_status(plus, lite_open, 'p-1', 'l-1'), 'BILATERAL_PENDING')
        self.assertEqual(wq.bilateral_status(plus, base('c2melendez/precision-lab-lite'), 'p-1', 'l-1'),
                         'BILATERAL_PENDING')

    def test_both_members_integrated_still_no_pass(self):
        plus = self._closed('c2melendez/precision-lab-plus', 'plus', 'p-1')
        lite = self._closed('c2melendez/precision-lab-lite', 'lite', 'l-1')
        self.assertEqual(wq.bilateral_status(plus, lite, 'p-1', 'l-1'), 'BOTH_INTEGRATED_NO_PASS')
        with self.assertRaises(wq.QueueError):
            wq.bilateral_status(plus, plus, 'p-1', 'p-1')


class Preflight(unittest.TestCase):
    def test_no_queues_allows_production(self):
        self.assertEqual(wq.preflight(base(), scope())['decision'], 'PRODUCE')

    def test_open_attempt_with_active_run_waits(self):
        s = queued()
        runs = wq.provider_runs([{'databaseId': 7, 'status': 'in_progress', 'displayTitle': 'att-001'}])
        plan = wq.preflight(s, scope(), (), runs)
        self.assertEqual((plan['decision'], plan['run_id'], plan['attempt_id']), ('WAIT', 7, 'att-001'))

    def test_completed_run_is_recovered_not_restarted(self):
        s = queued()
        runs = wq.provider_runs([{'databaseId': 8, 'status': 'completed', 'displayTitle': 'att-001'}])
        plan = wq.preflight(s, scope(), (), runs)
        self.assertEqual((plan['decision'], plan['run_id'], plan['attempt_id']), ('RECOVER', 8, 'att-001'))

    def test_attempt_without_run_dispatches_under_same_identity(self):
        s = queued()
        plan = wq.preflight(s, scope())
        self.assertEqual((plan['decision'], plan['attempt_id'], plan['correlation']),
                         ('DISPATCH_ALLOWED', 'att-001', 'att-001'))

    def test_candidate_must_be_reconciled_before_producing(self):
        plan = wq.preflight(base(), scope(), [{'ref': 'PR#190', 'scope': scope()}])
        self.assertEqual((plan['decision'], plan['candidate']), ('RECONCILE_CANDIDATE', 'PR#190'))

    def test_other_scope_does_not_block(self):
        self.assertEqual(wq.preflight(queued(), scope(ids=('S19-P02',)))['decision'], 'PRODUCE')

    def test_preflight_never_mutates_state(self):
        s = queued()
        before = copy.deepcopy(s)
        runs = wq.provider_runs([{'databaseId': 8, 'status': 'completed', 'displayTitle': 'att-001'}])
        wq.preflight(s, scope(), (), runs)
        self.assertEqual(s, before)

    def test_run_observations_are_normalized_and_validated(self):
        rows = wq.provider_runs([{'databaseId': 7, 'status': 'completed', 'displayTitle': 't'}])
        self.assertEqual(rows, [{'id': 7, 'status': 'completed', 'run_attempt': 1, 'correlation': 't'}])
        for bad in ([{'databaseId': 0, 'status': 'queued'}],
                    [{'databaseId': 7}],
                    [{'databaseId': 7, 'status': 'queued', 'run_attempt': 0}],
                    'not-a-list'):
            with self.assertRaises(wq.QueueError):
                wq.provider_runs(bad)


class CompareAndSwap(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / 'continuity.json'
        self.path.write_text(json.dumps(base(), indent=2) + '\n')

    def tearDown(self):
        self.dir.cleanup()

    def test_cas_increments_revision_and_returns_blob(self):
        blob = wq.blob_sha(self.path.read_bytes())
        new_blob, rev = wq.cas_write(self.path, 10, blob, lambda s: leased(s), NOW)
        self.assertEqual(rev, 11)
        self.assertEqual(new_blob, wq.blob_sha(self.path.read_bytes()))
        self.assertEqual(json.loads(self.path.read_text())['revision'], 11)

    def test_concurrent_writer_is_rejected(self):
        blob = wq.blob_sha(self.path.read_bytes())
        wq.cas_write(self.path, 10, blob, lambda s: leased(s), NOW)
        with self.assertRaises(wq.QueueError):  # stale blob from before the other write
            wq.cas_write(self.path, 10, blob, lambda s: leased(s, 'writer-2', scope(ids=('X',))), NOW)
        with self.assertRaises(wq.QueueError):  # fresh blob, stale revision
            wq.cas_write(self.path, 10, wq.blob_sha(self.path.read_bytes()), lambda s: s, NOW)

    def test_mutation_outside_queues_is_rejected_and_file_untouched(self):
        before = self.path.read_bytes()
        def bad(s):
            s['gates'] = {'x': 1}
            return s
        with self.assertRaises(wq.QueueError):
            wq.cas_write(self.path, 10, wq.blob_sha(before), bad, NOW)
        self.assertEqual(self.path.read_bytes(), before)

    def test_mutation_cannot_set_revision(self):
        def bad(s):
            s['revision'] = 99
            return s
        with self.assertRaises(wq.QueueError):
            wq.cas_write(self.path, 10, wq.blob_sha(self.path.read_bytes()), bad, NOW)

    def test_blob_matches_git(self):
        out = subprocess.run(['git', 'hash-object', str(self.path)], capture_output=True, text=True)
        if out.returncode == 0:
            self.assertEqual(wq.blob_sha(self.path.read_bytes()), out.stdout.strip())


class Checkout(unittest.TestCase):
    def test_exact_clean_head_required(self):
        with tempfile.TemporaryDirectory() as d:
            run = lambda *a: subprocess.run(['git', '-C', d, *a], check=True, capture_output=True)
            run('init', '-q')
            Path(d, 'f').write_text('1')
            run('add', 'f')
            run('-c', 'user.email=t@t', '-c', 'user.name=t', 'commit', '-qm', 'x')
            head = subprocess.check_output(['git', '-C', d, 'rev-parse', 'HEAD']).decode().strip()
            self.assertEqual(wq.verify_checkout(d, head), head)
            with self.assertRaises(wq.QueueError):
                wq.verify_checkout(d, 'c' * 40)
            Path(d, 'f').write_text('2')
            with self.assertRaises(wq.QueueError):
                wq.verify_checkout(d, head)


LITE_REPO = 'c2melendez/precision-lab-lite'
PLUS_REPO = 'c2melendez/precision-lab-plus'


def pace_window(day, before, after, repo=PLUS_REPO, scope_id='S19-P01', **extra):
    row = dict(line='SCI', scope=scope_id, repository=repo, criterion='PASS_SCOPED',
               cohort_sha256='a' * 64, mapping_sha256='b' * 64, denominator=10,
               before_sha=f'{day:040x}', after_sha=f'{day + 1:040x}',
               source_kind='REVIEWED_LOCAL_LEDGER', evidence_ref='synthetic:fixture',
               start=f'2026-12-01T{day - 1:02d}:00:00Z',
               end=f'2026-12-01T{day:02d}:00:00Z',
               accepted_before=before, accepted_after=after)
    row.update(extra)
    return row


def pace_projection(window, **extra):
    fields = ('line', 'repository', 'scope', 'criterion', 'cohort_sha256',
              'before_sha', 'after_sha', 'start', 'end', 'evidence_ref')
    row = {field: window[field] for field in fields}
    row.update(source_kind='REVIEWED_CAUSAL_PROJECTION',
               material_insufficiency=True, independent_work=True,
               authorized=True, cause_state='NEW',
               reviewed_cause_evidence=True,
               cause_evidence_ref='synthetic:cause',
               active_equivalent_intervention=False, outcome='NOT_EXECUTED',
               alternatives_exhausted=False)
    row.update(extra)
    return row


class PacingPreflight(unittest.TestCase):
    def test_baseline_observations_keep_dispatch_and_report_measure(self):
        plan = wq.preflight(base(), scope(), (), (), {'windows': []})
        self.assertEqual(plan['decision'], 'PRODUCE')
        pacing = plan['pacing']
        self.assertEqual(pacing['action'], 'MEASURE_AND_CONTINUE')
        self.assertTrue(pacing['baseline_only'])
        self.assertTrue(pacing['applicable'])
        self.assertFalse(pacing['grants_pass'])
        self.assertFalse(pacing['grants_dispatch'])
        self.assertEqual(pacing['authority'],
                         'DIAGNOSTIC_ONLY_NO_PASS_NO_REUSE_NO_DISPATCH')

    def test_measured_signal_changes_dispatch_to_sac_hold(self):
        rows = [pace_window(1, [], []), pace_window(2, [], [])]
        plan = wq.preflight(base(), scope(), (), (), {'windows': rows})
        self.assertEqual(plan['decision'], 'SAC_HOLD')
        self.assertEqual(plan['base_decision'], 'PRODUCE')
        self.assertEqual(plan['sac_action'], 'INVESTIGATE')
        self.assertEqual(plan['signals'], ['STALLED'])
        self.assertEqual(plan['pacing']['rows'][0]['repository'], PLUS_REPO)
        self.assertFalse(plan['pacing']['grants_pass'])
        self.assertIn('INVESTIGATE', plan['reason'])

    def test_measured_signal_holds_recoverable_attempt_without_dispatch(self):
        rows = [pace_window(1, [], []), pace_window(2, [], [])]
        plan = wq.preflight(queued(), scope(), (), (), {'windows': rows})
        self.assertEqual(plan['decision'], 'SAC_HOLD')
        self.assertEqual(plan['base_decision'], 'DISPATCH_ALLOWED')
        self.assertNotIn('correlation', plan)

    def test_continuing_signal_preserves_dispatch(self):
        rows = [pace_window(1, [], ['a']), pace_window(2, ['a'], ['a', 'b']),
                pace_window(3, ['a', 'b'], ['a', 'b', 'c']),
                pace_window(4, ['a', 'b', 'c'], ['a', 'b', 'c', 'd'])]
        plan = wq.preflight(base(), scope(), (), (), {'windows': rows})
        self.assertEqual(plan['decision'], 'PRODUCE')
        self.assertEqual(plan['pacing']['action'], 'CONTINUE')
        self.assertEqual(plan['pacing']['signals'], [])

    def test_active_campaign_wait_has_precedence_over_pacing_signal(self):
        rows = [pace_window(1, [], []), pace_window(2, [], [])]
        runs = wq.provider_runs([{'databaseId': 7, 'status': 'in_progress',
                                  'displayTitle': 'att-001'}])
        plan = wq.preflight(queued(), scope(), (), runs, {'windows': rows})
        self.assertEqual((plan['decision'], plan['run_id'], plan['attempt_id']),
                         ('WAIT', 7, 'att-001'))
        self.assertNotIn('sac_action', plan)
        self.assertEqual(plan['pacing']['action'], 'INVESTIGATE')

    def test_candidate_reconciliation_has_precedence_over_pacing_signal(self):
        rows = [pace_window(1, [], []), pace_window(2, [], [])]
        plan = wq.preflight(base(), scope(),
                            [{'ref': 'PR#190', 'scope': scope()}], (),
                            {'windows': rows})
        self.assertEqual((plan['decision'], plan['candidate']),
                         ('RECONCILE_CANDIDATE', 'PR#190'))
        self.assertEqual(plan['pacing']['action'], 'INVESTIGATE')

    def test_unrelated_scope_signal_does_not_block_independent_work(self):
        rows = [pace_window(1, [], [], scope_id='OTHER'),
                pace_window(2, [], [], scope_id='OTHER')]
        plan = wq.preflight(base(), scope(), (), (), {'windows': rows})
        self.assertEqual(plan['decision'], 'PRODUCE')
        self.assertFalse(plan['pacing']['applicable'])
        self.assertIsNone(plan['pacing']['action'])
        self.assertEqual(plan['pacing']['local_scopes'], ['OTHER'])

    def test_pace_scope_binding_can_select_reviewed_scope(self):
        rows = [pace_window(1, [], [], scope_id='SL-08'),
                pace_window(2, [], [], scope_id='SL-08')]
        plan = wq.preflight(base(), scope(), (), (), {'windows': rows},
                            pace_scope='SL-08')
        self.assertEqual(plan['decision'], 'SAC_HOLD')
        self.assertEqual(plan['sac_action'], 'INVESTIGATE')

    def test_reviewed_causal_projection_changes_dispatch_action(self):
        row = pace_window(1, [], ['a'])
        baseline = wq.preflight(base(), scope(), (), (), {'windows': [row]})
        self.assertEqual(baseline['decision'], 'PRODUCE')
        self.assertEqual(baseline['pacing']['action'], 'MEASURE_AND_CONTINUE')
        observed = {'windows': [row], 'causal_projections': [pace_projection(row)]}
        held = wq.preflight(base(), scope(), (), (), observed)
        self.assertEqual(held['decision'], 'SAC_HOLD')
        self.assertEqual(held['base_decision'], 'PRODUCE')
        self.assertEqual(held['sac_action'], 'INTERVENE')
        self.assertTrue(held['pacing']['continue_independent'])
        self.assertNotIn('correlation', held)

    def test_equivalent_active_intervention_holds_or_waits_without_dispatch(self):
        row = pace_window(1, [], [])
        projection = pace_projection(row, active_equivalent_intervention=True)
        observed = {'windows': [row], 'causal_projections': [projection]}
        held = wq.preflight(base(), scope(), (), (), observed)
        self.assertEqual(held['decision'], 'SAC_HOLD')
        self.assertEqual(held['sac_action'], 'RECOVER_EXISTING')
        self.assertNotIn('correlation', held)
        runs = wq.provider_runs([{'databaseId': 8, 'status': 'in_progress',
                                  'displayTitle': 'att-001'}])
        waiting = wq.preflight(queued(), scope(), (), runs, observed)
        self.assertEqual((waiting['decision'], waiting['run_id'], waiting['attempt_id']),
                         ('WAIT', 8, 'att-001'))
        self.assertEqual(waiting['pacing']['action'], 'RECOVER_EXISTING')
        self.assertNotIn('sac_action', waiting)

    def test_continue_independent_requires_all_reviewed_rows_to_allow_it(self):
        first = pace_window(1, [], ['a'], scope_id='S19-P01')
        second = pace_window(1, [], ['b'], scope_id='S19-P02')
        observed = {'windows': [first, second],
                    'causal_projections': [
                        pace_projection(first, independent_work=True),
                        pace_projection(second, independent_work=False)]}
        plan = wq.preflight(base(), scope(ids=('S19-P01', 'S19-P02')), (), (), observed)
        self.assertEqual(plan['decision'], 'SAC_HOLD')
        self.assertEqual(plan['pacing']['actions'], ['INTERVENE'])
        self.assertFalse(plan['pacing']['continue_independent'])

    def test_peer_only_observations_do_not_block_local_dispatch(self):
        rows = [pace_window(1, [], [], repo=LITE_REPO, scope_id='S19-P01'),
                pace_window(2, [], [], repo=LITE_REPO, scope_id='S19-P01')]
        plan = wq.preflight(base(), scope(), (), (), {'windows': rows})
        self.assertEqual(plan['decision'], 'PRODUCE')
        self.assertTrue(plan['pacing']['baseline_only'])
        self.assertEqual(plan['pacing']['decision'], 'MEASURE')
        self.assertEqual(plan['pacing']['action'], 'MEASURE_AND_CONTINUE')
        self.assertEqual(plan['pacing']['rows'], [])

    def test_products_are_isolated_and_not_double_counted(self):
        lite = [pace_window(1, [], ['a'], repo=LITE_REPO, scope_id='X'),
                pace_window(2, ['a'], ['a', 'b'], repo=LITE_REPO, scope_id='X'),
                pace_window(3, ['a', 'b'], ['a', 'b', 'c'], repo=LITE_REPO, scope_id='X'),
                pace_window(4, ['a', 'b', 'c'], ['a', 'b', 'c', 'd'],
                            repo=LITE_REPO, scope_id='X')]
        plus = [pace_window(1, [], [], scope_id='X', mapping_sha256='c' * 64,
                            before_sha='1' * 40, after_sha='2' * 40),
                pace_window(2, [], [], scope_id='X', mapping_sha256='c' * 64,
                            before_sha='2' * 40, after_sha='3' * 40)]
        observed = {'windows': lite + plus}
        lite_plan = wq.preflight(base(LITE_REPO), scope('lite', ('X',)), (), (), observed)
        self.assertEqual(lite_plan['decision'], 'PRODUCE')
        self.assertEqual(lite_plan['pacing']['action'], 'CONTINUE')
        self.assertEqual([row['repository'] for row in lite_plan['pacing']['rows']],
                         [LITE_REPO])
        plus_plan = wq.preflight(base(PLUS_REPO), scope('plus', ('X',)), (), (), observed)
        self.assertEqual(plus_plan['decision'], 'SAC_HOLD')
        self.assertEqual(plus_plan['pacing']['action'], 'INVESTIGATE')
        self.assertEqual([row['repository'] for row in plus_plan['pacing']['rows']],
                         [PLUS_REPO])

    def test_identical_window_in_both_products_is_rejected_as_double_counting(self):
        rows = [pace_window(1, [], ['a'], repo=LITE_REPO),
                pace_window(1, [], ['a'], repo=PLUS_REPO)]
        with self.assertRaisesRegex(wq.QueueError, 'double counting between products'):
            wq.preflight(base(), scope(), (), (), {'windows': rows})

    def test_invalid_pacing_fails_closed(self):
        item = pace_window(1, [], [])
        projection = dict(line='SCI', repository=PLUS_REPO, scope='S19-P01',
                          criterion='PASS_SCOPED', cohort_sha256='a' * 64,
                          before_sha=item['before_sha'], after_sha=item['after_sha'],
                          start=item['start'], end=item['end'],
                          evidence_ref='synthetic:fixture', source_kind='REVIEWED_CAUSAL_PROJECTION',
                          material_insufficiency=True, independent_work=True,
                          authorized=True, cause_state='NEW',
                          reviewed_cause_evidence=True, cause_evidence_ref='synthetic:cause',
                          active_equivalent_intervention=False, outcome='NOT_EXECUTED',
                          alternatives_exhausted=False)
        stale = dict(projection, after_sha='f' * 40)
        missing = pace_window(1, [], [])
        del missing['start']
        bad_observations = [
            {'windows': 'not-a-list'},
            {'windows': [dict(item, line='ADM')]},
            {'windows': [item, item]},
            {'windows': [item, pace_window(2, ['x'], ['x'])]},
            {'windows': [item, pace_window(1, ['a'], ['b'])]},
            {'windows': [item, pace_window(2, [], [], before_sha='9' * 40,
                                           after_sha='a' * 40)]},
            {'windows': [missing]},
            {'windows': [item], 'causal_projections': [stale]},
            {'windows': [item], 'causal_projections': [projection, projection]},
        ]
        for observations in bad_observations:
            with self.subTest(observations=observations), self.assertRaises(wq.QueueError):
                wq.preflight(base(), scope(), (), (), observations)

    def test_cli_consumes_pace_file(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            state = root / 'continuity.json'
            state.write_text(json.dumps(base()), encoding='utf-8')
            pace_file = root / 'pace.json'
            pace_file.write_text(json.dumps({'windows': [pace_window(1, [], []),
                                                         pace_window(2, [], [])]}),
                                 encoding='utf-8')
            result = subprocess.run(
                [sys.executable, str(Path(wq.__file__)), 'preflight', '--state', str(state),
                 '--gate', 'S19-P01', '--pace', str(pace_file)],
                capture_output=True, text=True, encoding='utf-8')
            self.assertEqual(result.returncode, 0, result.stderr)
            plan = json.loads(result.stdout)
            self.assertEqual(plan['decision'], 'SAC_HOLD')
            self.assertEqual(plan['sac_action'], 'INVESTIGATE')


if __name__ == '__main__':
    unittest.main()
