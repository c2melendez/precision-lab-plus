#!/usr/bin/env python3
"""Read-only certification planner. Never dispatches, cancels or declares new PASS.

An observation file must come from a fresh GitHub API read, not the ledger.
See qa/certification/CONTINUITY.md for its schema and review requirements.
"""
import argparse
from datetime import datetime, timezone, timedelta
import fnmatch
import hashlib
import json
import re
from pathlib import Path
import subprocess


def git(root, *args):
    return subprocess.check_output(['git', '-C', str(root), *args]).decode().strip()


def tree(root, sha):
    result = {}
    for entry in git(root, 'ls-tree', '-r', '-z', sha).split('\0'):
        if entry:
            meta, path = entry.split('\t', 1)
            mode, kind, oid = meta.split()
            result[path] = [mode, kind, oid]
    return result


def selected(path, gate, prose_paths):
    # Exact, reviewed exclusions only. Generated numeric runner records are
    # audit metadata written after a run; they must not invalidate its inputs.
    if (path in prose_paths
            or path == 'qa/certification/continuity.json'
            or re.fullmatch(r'qa/certification/runner/[0-9]{1,20}\.json', path)):
        return False
    return any(fnmatch.fnmatchcase(path, pattern) for pattern in gate['inputs'])


REUSE_IDENTITY_FIELDS = ('criterion', 'ids', 'source', 'channel', 'domain',
                         'environment', 'tool', 'fixture', 'oracle')


def normalize_identity(identity):
    """Canonical reviewed identity; incomplete or unknown fields fail closed."""
    if not isinstance(identity, dict) or set(identity) != set(REUSE_IDENTITY_FIELDS):
        raise ValueError('reuse identity must declare exactly: ' + ', '.join(REUSE_IDENTITY_FIELDS))
    result = {}
    for field in REUSE_IDENTITY_FIELDS:
        value = identity[field]
        if field == 'ids':
            if (not isinstance(value, list) or not value
                    or not all(isinstance(x, str) and x.strip() for x in value)
                    or len(set(value)) != len(value)):
                raise ValueError('invalid reuse identity ids')
            result[field] = sorted(value)
        else:
            if not isinstance(value, str) or not value.strip():
                raise ValueError('invalid reuse identity ' + field)
            result[field] = value.strip()
    return result


def reuse_identity(gate):
    """Reviewed transitive identity of a receipt, never inferred from a label.

    Absent leaves the historical gate contract unchanged. Declared but
    incomplete is a contract error: fail closed instead of reusing by name.
    """
    identity = gate.get('reuse_identity')
    return None if identity is None else normalize_identity(identity)


def fingerprint(entries, gate, prose_paths):
    active_gate = {k: v for k, v in gate.items() if k not in ('shadow_inputs', 'reuse_identity')}
    payload = {'planner_version': 2, 'gate': active_gate,
               'inputs': {p: v for p, v in sorted(entries.items())
                          if selected(p, gate, prose_paths)}}
    identity = reuse_identity(gate)
    if identity is not None:
        payload['reuse_identity'] = identity
    return hashlib.sha256(json.dumps(payload, sort_keys=True,
                                    separators=(',', ':')).encode()).hexdigest()


def manifest_tree(manifest, sha):
    source = manifest['commits'][sha]
    if source.get('truncated') is not False:
        raise ValueError('recursive Git tree is truncated or completeness not recorded')
    result = {}
    seen = set()
    for item in source['tree']:
        path = item['path']
        if path in seen:
            raise ValueError('duplicate path in recursive Git tree')
        seen.add(path)
        if item['type'] != 'tree':
            result[path] = [item['mode'], item['type'], item['sha']]
    return result


def changed_input_paths(before, after, gate, prose_paths):
    """Exact additions, removals and mode/type/OID changes for observation."""
    return sorted(p for p in before.keys() | after.keys()
                  if before.get(p) != after.get(p) and selected(p, gate, prose_paths))


CONTEXT = ('matrix', 'id', 'criterion', 'channel', 'domain', 'layer')
DIGESTS = ('source', 'literal', 'parser', 'normalization', 'engine', 'branches',
           'environment', 'tool', 'fixture', 'oracle', 'dependencies', 'contract')


def scope_digest(scope, repository, branch, name, inputs):
    """Hash the independently reviewed inventory without reducing the Git gate."""
    if not isinstance(scope, list) or not scope:
        return None
    rows = {}
    for row in scope:
        if not isinstance(row, dict) or set(row) != set(CONTEXT + DIGESTS):
            return None
        if any(not isinstance(row[k], str) or not row[k].strip() for k in CONTEXT):
            return None
        if any(not isinstance(row[k], str) or not re.fullmatch('[0-9a-f]{64}', row[k])
               for k in DIGESTS):
            return None
        key = tuple(row[k] for k in CONTEXT)
        if key in rows:
            return None
        rows[key] = row
    payload = [repository, branch, name, inputs, [rows[k] for k in sorted(rows)]]
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def reviewed_scope(live, name, inputs, run, jobs):
    """Only a reviewed local syntax receipt can support operational reuse."""
    scopes = live.get('criterion_scopes')
    scope = scopes.get(name) if isinstance(scopes, dict) else None
    digest = scope_digest(scope, live['repository'], live['branch'], name, inputs)
    receipt = run.get('scope_receipt')
    if not digest or not isinstance(receipt, dict) or not jobs:
        return False
    if name.lower() in ('security', 's25', 's19'):
        return False
    if any(row['layer'] != 'syntax' or row['criterion'].strip().upper() in ('S19', 'S25', 'SECURITY')
           for row in scope):
        return False
    if (run.get('repository') != live['repository'] or type(run.get('run_attempt')) is not int
            or run['run_attempt'] != 1 or type(run['id']) is not int or run['id'] <= 0
            or type(receipt.get('run_id')) is not int or type(receipt.get('attempt')) is not int
            or not isinstance(receipt.get('job_ids'), list)
            or any(type(n) is not int for n in receipt['job_ids'])):
        return False
    return receipt == dict(repository=live['repository'], canonical_branch=live['branch'],
                           checkout=run['checkout_sha'], run_id=run['id'], attempt=1,
                           job_ids=sorted(j['id'] for j in jobs), scope_sha256=digest,
                           reviewed=True) and receipt['reviewed'] is True


def parse_time(value):
    parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if parsed.tzinfo is None:
        raise ValueError('timestamp must include timezone')
    return parsed.astimezone(timezone.utc)


def plan(state, live, tree_at, now=None):
    now = now or datetime.now(timezone.utc)
    if state.get('schema_version') != 1:
        raise ValueError('unsupported continuity schema')
    if (live['repository'], live['branch']) != (state['repository'], state['canonical_branch']):
        raise ValueError('repository/branch mismatch: rediscover canonical branch')
    age = now - parse_time(live['fetched_at'])
    if age < timedelta(seconds=-30) or age > timedelta(minutes=15):
        raise ValueError('GitHub snapshot expired or future-dated; refresh it')
    current = tree_at(live['head_sha'])
    cache = {live['head_sha']: current}
    # The next objective is valid only while the recorded technical baseline
    # still describes HEAD. Never carry a stale objective into a new session.
    guard = {'workflow': '__snapshot_guard__', 'inputs': ['*'],
             'acceptance_revision': 'snapshot-v1'}
    try:
        baseline = tree_at(state.get('reconciled_head_sha', state['technical_baseline_sha']))
        same_baseline = (fingerprint(current, guard, state['prose_only_paths']) ==
                         fingerprint(baseline, guard, state['prose_only_paths']))
        state_status = 'CURRENT' if same_baseline else 'RECONCILE'
    except (KeyError, ValueError, subprocess.CalledProcessError):
        state_status = 'REFRESH'
    results = []
    for name, gate in state['gates'].items():
        if not gate.get('acceptance_revision'):
            raise ValueError('gate acceptance_revision required')
        if 'reuse_identity_required' in gate and type(gate['reuse_identity_required']) is not bool:
            raise ValueError('reuse_identity_required must be boolean')
        identity = reuse_identity(gate)
        if not gate.get('inputs') or not selected(gate['workflow'], gate, state['prose_only_paths']):
            raise ValueError('gate inputs must include its workflow; empty scope is unsafe')
        inputs = fingerprint(current, gate, state['prose_only_paths'])
        item = {'gate': name, 'input_fingerprint': inputs,
                'head_sha': live['head_sha'], 'decision': 'RUN',
                'reason': 'no verified equivalent run in fresh observations'}
        if gate.get('shadow_inputs'):
            shadow = dict(gate, inputs=gate['shadow_inputs'])
            if not selected(gate['workflow'], shadow, state['prose_only_paths']):
                raise ValueError('shadow scope must include its workflow')
            item['shadow_input_fingerprint'] = fingerprint(current, shadow, state['prose_only_paths'])
            item['shadow_scope_active'] = False
        # Missing older observations is safe: it may cost a run, never invent PASS.
        relevant = []
        unavailable = []
        for run in live['runs']:
            if run['path'] != gate['workflow']:
                continue
            # PR head_sha can differ from the checkout of the synthetic merge.
            # Use the observed checkout when available. A matching event SHA
            # alone only establishes relevance (WAIT/REVIEW), never REUSE.
            observed = run.get('checkout_sha')
            candidate = observed or run['head_sha']
            try:
                if candidate not in cache:
                    cache[candidate] = tree_at(candidate)
                same = fingerprint(cache[candidate], gate,
                                   state['prose_only_paths']) == inputs
            except (KeyError, ValueError, subprocess.CalledProcessError):
                # An unavailable executed tree cannot be silently superseded
                # by an older green when this event may cover the same inputs.
                unavailable.append(run)
                continue
            if same:
                relevant.append((run, bool(observed)))
            elif observed:
                try:
                    event = run['head_sha']
                    if event not in cache:
                        cache[event] = tree_at(event)
                    event_same = fingerprint(cache[event], gate,
                                             state['prose_only_paths']) == inputs
                except (KeyError, ValueError, subprocess.CalledProcessError):
                    unavailable.append(run)
                    continue
                if event_same:
                    # A different executed tree cannot cover the current
                    # inputs even when the event tree is equivalent.
                    relevant.append((run, False))
        # API order is not authoritative; most recent attempt supersedes old green.
        def order(run):
            return (parse_time(run['created_at']), run.get('run_attempt', 1), run['id'])
        relevant.sort(key=lambda pair: order(pair[0]), reverse=True)
        if relevant and any(order(run) >= order(relevant[0][0]) for run in unavailable):
            item.update(decision='REFRESH', reason='newer workflow observation has unavailable source objects; do not reuse older green',
                        unavailable_run_ids=[run['id'] for run in unavailable])
        elif relevant:
            run, checkout_verified = relevant[0]
            item['run_id'] = run['id']
            item['event_head_sha'] = run['head_sha']
            if run.get('checkout_sha'):
                item['evidence_sha'] = run['checkout_sha']
            if run['status'] != 'completed':
                item.update(decision='WAIT', reason='equivalent inputs already queued/running; inspect existing run')
            elif run['conclusion'] == 'success':
                jobs = run.get('jobs', [])
                max_age = gate.get('max_evidence_age_hours')
                expired = max_age is not None and now - parse_time(run['created_at']) > timedelta(hours=max_age)
                if gate.get('allow_reuse', True) is False:
                    item.update(decision='REVIEW', reason='dynamic external evidence: review current advisories/preconditions before scheduling; prior green cannot be reused automatically')
                elif expired:
                    item.update(decision='REVIEW', reason='evidence age exceeds this gate policy; reassess current external inputs before scheduling')
                elif (checkout_verified and run.get('logs_reviewed') is True and run.get('evidence_executed') is True and jobs
                        and run.get('acceptance_revision') == gate['acceptance_revision']
                        and len({j.get('id') for j in jobs}) == len(jobs)
                        and all(type(j.get('id')) is int and j['id'] > 0 and j.get('status') == 'completed'
                                and j.get('conclusion') == 'success' for j in jobs)
                        and reviewed_scope(live, name, inputs, run, jobs)):
                    if gate.get('reuse_identity_required') is True:
                        try:
                            receipt_identity = normalize_identity(run.get('reuse_identity'))
                        except ValueError:
                            receipt_identity = None
                        if identity is None:
                            item.update(decision='REVIEW', reason='reuse requires a complete transitive identity (criterion, IDs, source, channel, domain, environment, tool, fixture, oracle); none declared')
                        elif receipt_identity != identity:
                            item.update(decision='REVIEW', reason='receipt identity is missing or differs from the reviewed gate identity; do not transfer evidence')
                        else:
                            item.update(decision='REUSE', scope_sha256=run['scope_receipt']['scope_sha256'],
                                        reason='reviewed syntax rows only; identical gate identity; no mathematical result or new PASS')
                    else:
                        item.update(decision='REUSE', scope_sha256=run['scope_receipt']['scope_sha256'],
                                    reason='reviewed syntax rows only; no mathematical result or new PASS')
                else:
                    item.update(decision='REVIEW', reason='success metadata needs a reviewed local syntax inventory bound to attempt 1, verified equivalent checkout, actual required-step execution/origin evidence, logs, complete distinct jobs and current acceptance_revision review before reuse')
            elif run['conclusion'] in ('failure', 'timed_out', 'action_required'):
                item.update(decision='DIAGNOSE', reason='same inputs already failed; classify cause and record a change or justified retry before dispatch')
            else:
                item.update(decision='REVIEW', reason='cancelled/skipped/neutral run is not PASS; establish why before rerunning')
        elif unavailable:
            item.update(decision='REFRESH', reason='workflow runs exist but source objects unavailable; fetch evidence commits before scheduling', unavailable_run_ids=[run['id'] for run in unavailable])
        if gate.get('shadow_inputs'):
            # Observe the newest run only, never substitute an older green
            # or event HEAD for an unavailable executed checkout. The shadow
            # scope is diagnostic and cannot affect the active decision.
            latest = max((r for r in live['runs'] if r['path'] == gate['workflow']),
                         key=order, default=None)
            comparison = {'authority': 'OBSERVATION_ONLY_NO_REUSE',
                          'status': 'NO_OBSERVED_RUN'}
            if latest is not None:
                checkout = latest.get('checkout_sha')
                comparison.update(run_id=latest['id'], checkout_sha=checkout,
                                  status='UNVERIFIED_CHECKOUT')
                if checkout and checkout in cache:
                    previous = cache[checkout]
                    active_diff = changed_input_paths(previous, current, gate, state['prose_only_paths'])
                    shadow_diff = changed_input_paths(previous, current, shadow, state['prose_only_paths'])
                    comparison.update(
                        status=('SHADOW_DIFFERS' if shadow_diff else
                                'SHADOW_MATCH_ONLY' if active_diff else 'IDENTICAL_ACTIVE_INPUTS'),
                        active_changed_paths=active_diff,
                        shadow_changed_paths=shadow_diff,
                        excluded_active_changes=sorted(set(active_diff) - set(shadow_diff)),
                        run_conclusion=latest.get('conclusion'))
            item['shadow_comparison'] = comparison
        results.append(item)
    return {'repository': state['repository'], 'branch': state['canonical_branch'],
            'observed_head': live['head_sha'], 'state_revision': state['revision'],
            'state_status': state_status,
            'accepted_baseline_sha': state['technical_baseline_sha'],
            'reconciled_head_sha': state.get('reconciled_head_sha', state['technical_baseline_sha']),
            'next_action': state['next_action'] if state_status == 'CURRENT' else None,
            'reconciliation_action': None if state_status == 'CURRENT' else
                'Refresh baseline objects and reconcile technical HEAD, evidence and ledger before choosing the next objective',
            'blockers': state['blockers'],
            'gates': results,
            'publication_rule': 'Refresh remote HEAD immediately before publishing; use expected_sha compare-and-swap. No persistent lock.'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo', default='.')
    parser.add_argument('--state', default='qa/certification/continuity.json')
    parser.add_argument('--observations')
    parser.add_argument('--manifest', help='JSON {commits: {commit_sha: {tree: [...], truncated: false}}}')
    parser.add_argument('--fingerprint', metavar='GATE', help='compute inputs only, without claiming evidence')
    parser.add_argument('--sha', help='exact commit for --fingerprint (default checkout HEAD)')
    args = parser.parse_args()
    root = Path(args.repo)
    try:
        state = json.loads((root / args.state).read_text())
        if args.manifest:
            manifest = json.loads(Path(args.manifest).read_text())
            tree_at = lambda sha: manifest_tree(manifest, sha)
        else:
            tree_at = lambda sha: tree(root, sha)
        if args.fingerprint:
            sha = args.sha or git(root, 'rev-parse', 'HEAD')
            print(json.dumps({'gate': args.fingerprint, 'sha': sha,
                              'input_fingerprint': fingerprint(tree_at(sha), state['gates'][args.fingerprint], state['prose_only_paths'])}))
            return
        if not args.observations:
            raise ValueError('--observations is required for planning')
        live = json.loads(Path(args.observations).read_text())
        if not args.manifest:
            if git(root, 'rev-parse', 'HEAD') != live['head_sha']:
                raise ValueError('checkout HEAD differs from freshly observed remote HEAD')
            if git(root, 'status', '--porcelain'):
                raise ValueError('checkout has unpublished changes; plan again after committing the exact candidate')
        result = plan(state, live, tree_at)
        print(json.dumps(result, indent=2, ensure_ascii=False))
    except (ValueError, KeyError, TypeError, OSError, subprocess.CalledProcessError) as error:
        parser.exit(2, f'REFRESH: {error}\n')


if __name__ == '__main__':
    main()
