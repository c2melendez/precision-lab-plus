#!/usr/bin/env python3
"""STEM-06 · colas separadas y escritor exclusivo sobre la continuidad nativa.

Extiende ``qa/certification/continuity.json`` con la propiedad opcional
``stem06_queues`` (versión ``STEM06_QUEUES_1``). No crea un ledger paralelo,
no despacha workflows, no publica y no concede PASS, REUSE ni vigencia.

Tres colas por miembro y alcance, nunca mezcladas:

* ``execution``    intento lógico con checkout exacto, esperando su recibo;
* ``adjudication`` recibo nativo recuperado, esperando decisión local;
* ``integration``  candidato aceptado localmente, esperando árbol integrado.

Un intento conserva su ``attempt_id`` en las tres colas; recuperar un recibo
lo mueve, nunca lo reinicia. Antes de producir un intento nuevo se reconcilian
las entradas y los candidatos abiertos del mismo alcance.

Escritor exclusivo: cada mutación exige un lease vigente del titular que cubra
el alcance (IDs, archivos o contrato) y un CAS sobre ``revision`` y el blob Git
del índice. El lease caduca: una sesión interrumpida no bloquea a la siguiente
y el lease no reserva ejecución en GitHub, que sigue siendo autoridad de las
corridas. La publicación conserva la regla existente: releer HEAD y actualizar
la referencia sin force con ``expected_sha``.

Las entradas bilaterales (Lite y Plus) no se cierran con la adjudicación de un
solo miembro: quedan ``BILATERAL_PENDING`` hasta tener ambas adjudicaciones.
"""
import argparse
import copy
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re
import subprocess

import pace

VERSION = 'STEM06_QUEUES_1'
QUEUES = ('execution', 'adjudication', 'integration')
MEMBERS = {'c2melendez/precision-lab-lite': 'lite',
           'c2melendez/precision-lab-plus': 'plus'}
PEER = {'lite': 'plus', 'plus': 'lite'}
SHA = re.compile(r'[0-9a-f]{40}')
DIGEST = re.compile(r'[0-9a-f]{64}')
ATTEMPT = re.compile(r'[A-Za-z0-9][A-Za-z0-9._:-]{2,127}')
MAX_LEASE = timedelta(hours=4)
ADJUDICATIONS = ('ACCEPT_FOR_INTEGRATION', 'REJECT', 'REVIEW')
TERMINAL = ('INTEGRATED', 'REJECTED', 'SUPERSEDED')
PACING_CONTINUE = ('CONTINUE', 'MEASURE_AND_CONTINUE')
PACING_HOLD_ORDER = (
    'REVERT_AND_DIAGNOSE', 'REOPEN_AND_INVESTIGATE', 'INVESTIGATE',
    'RECOVER_EXISTING', 'ESCALATE_EXHAUSTED', 'ESCALATE_RESERVED_DECISION',
    'REVIEW_AUTHORITY', 'INVESTIGATE_ALTERNATIVES', 'INTERVENE',
    'CHANGE_METHOD', 'VERIFY_CANDIDATE', 'VERIFY_CONSUMPTION',
    'VERIFY_OUTCOME', 'APPLY_FEEDBACK',
)


class QueueError(ValueError):
    """Contract violation: the caller must refresh and reconcile, never force."""


def utc(value):
    parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if parsed.tzinfo is None:
        raise QueueError('timestamp must include timezone')
    return parsed.astimezone(timezone.utc)


def stamp(moment):
    return moment.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def member_of(state):
    member = MEMBERS.get(state.get('repository'))
    if member is None:
        raise QueueError('repository is not a STEM-06 member')
    return member


def empty(state):
    return {'version': VERSION, 'member': member_of(state),
            'execution': [], 'adjudication': [], 'integration': [],
            'closed': [], 'leases': []}


def normalize_scope(scope, member):
    if not isinstance(scope, dict) or set(scope) - {'member', 'ids', 'files', 'contract'}:
        raise QueueError('scope declares only member, ids, files and contract')
    if scope.get('member') != member:
        raise QueueError('scope belongs to another member; do not write its queues')
    result = {'member': member}
    for field in ('ids', 'files'):
        values = scope.get(field, [])
        if (not isinstance(values, list)
                or not all(isinstance(v, str) and v.strip() == v and v for v in values)
                or len(set(values)) != len(values)):
            raise QueueError('invalid scope ' + field)
        result[field] = sorted(values)
    contract = scope.get('contract')
    if contract is not None and (not isinstance(contract, str) or not contract.strip()):
        raise QueueError('invalid scope contract')
    result['contract'] = contract
    if not result['ids'] and not result['files'] and contract is None:
        raise QueueError('empty scope cannot be exclusive')
    return result


def overlaps(a, b):
    return (a['member'] == b['member'] and
            (bool(set(a['ids']) & set(b['ids'])) or bool(set(a['files']) & set(b['files']))
             or (a['contract'] is not None and a['contract'] == b['contract'])))


def covers(lease_scope, scope):
    """A lease covers a scope only when every declared element is inside it."""
    return (lease_scope['member'] == scope['member']
            and set(scope['ids']) <= set(lease_scope['ids'])
            and set(scope['files']) <= set(lease_scope['files'])
            and (scope['contract'] is None or scope['contract'] == lease_scope['contract']))


def validate(state):
    """Schema and invariants. Absent property is valid (historical state)."""
    queues = state.get('stem06_queues')
    if queues is None:
        return None
    member = member_of(state)
    if not isinstance(queues, dict) or queues.get('version') != VERSION:
        raise QueueError('unsupported stem06_queues version')
    if queues.get('member') != member:
        raise QueueError('stem06_queues member differs from repository')
    expected = set(QUEUES) | {'version', 'member', 'closed', 'leases'}
    if set(queues) != expected:
        raise QueueError('stem06_queues keys must be exactly: ' + ', '.join(sorted(expected)))
    seen = {}
    for name in QUEUES + ('closed',):
        if not isinstance(queues[name], list):
            raise QueueError(name + ' must be a list')
        for entry in queues[name]:
            attempt = entry.get('attempt_id')
            if not isinstance(attempt, str) or not ATTEMPT.fullmatch(attempt):
                raise QueueError('invalid attempt_id')
            if attempt in seen:
                raise QueueError('attempt %s appears in %s and %s' % (attempt, seen[attempt], name))
            seen[attempt] = name
            if entry.get('queue') != name:
                raise QueueError('attempt %s queue field differs from its list' % attempt)
            if normalize_scope(entry.get('scope'), member) != entry['scope']:
                raise QueueError('attempt %s scope is not canonical' % attempt)
            if not SHA.fullmatch(str(entry.get('checkout_sha'))):
                raise QueueError('attempt %s needs an exact 40-hex checkout' % attempt)
            if name != 'execution' and not isinstance(entry.get('receipt'), dict):
                raise QueueError('attempt %s left execution without a receipt' % attempt)
            if name in ('integration', 'closed') and not isinstance(entry.get('adjudication'), dict):
                raise QueueError('attempt %s left adjudication without a decision' % attempt)
    open_entries = [e for n in QUEUES for e in queues[n]]
    for i, a in enumerate(open_entries):
        for b in open_entries[i + 1:]:
            if overlaps(a['scope'], b['scope']):
                raise QueueError('open attempts %s and %s overlap' % (a['attempt_id'], b['attempt_id']))
    if not isinstance(queues['leases'], list):
        raise QueueError('leases must be a list')
    for lease in queues['leases']:
        if set(lease) != {'holder', 'scope', 'acquired_utc', 'expires_utc'}:
            raise QueueError('invalid lease fields')
        if normalize_scope(lease['scope'], member) != lease['scope']:
            raise QueueError('lease scope is not canonical')
        if not (timedelta(0) < utc(lease['expires_utc']) - utc(lease['acquired_utc']) <= MAX_LEASE):
            raise QueueError('lease duration outside (0, %s]' % MAX_LEASE)
    return queues


def active_leases(queues, now):
    return [l for l in queues['leases'] if utc(l['expires_utc']) > now]


def acquire_lease(state, holder, scope, now, ttl=timedelta(hours=1)):
    """Return a new state with the holder's lease; expired leases are dropped."""
    if not isinstance(holder, str) or not ATTEMPT.fullmatch(holder):
        raise QueueError('invalid lease holder')
    if not timedelta(0) < ttl <= MAX_LEASE:
        raise QueueError('lease ttl outside (0, %s]' % MAX_LEASE)
    new = copy.deepcopy(state)
    queues = validate(new) or empty(new)
    scope = normalize_scope(scope, queues['member'])
    leases = active_leases(queues, now)
    for lease in leases:
        if lease['holder'] != holder and overlaps(lease['scope'], scope):
            raise QueueError('scope held by %s until %s' % (lease['holder'], lease['expires_utc']))
    leases = [l for l in leases if not (l['holder'] == holder and l['scope'] == scope)]
    leases.append({'holder': holder, 'scope': scope,
                   'acquired_utc': stamp(now), 'expires_utc': stamp(now + ttl)})
    queues['leases'] = sorted(leases, key=lambda l: (l['holder'], json.dumps(l['scope'], sort_keys=True)))
    new['stem06_queues'] = queues
    return new


def release_lease(state, holder, now):
    new = copy.deepcopy(state)
    queues = validate(new)
    if queues is None:
        return new
    queues['leases'] = [l for l in active_leases(queues, now) if l['holder'] != holder]
    return new


def require_lease(queues, holder, scope, now):
    if not any(l['holder'] == holder and covers(l['scope'], scope) for l in active_leases(queues, now)):
        raise QueueError('writer %s holds no active lease covering this scope' % holder)


def find(queues, attempt_id):
    for name in QUEUES + ('closed',):
        for index, entry in enumerate(queues[name]):
            if entry['attempt_id'] == attempt_id:
                return name, index, entry
    raise QueueError('unknown attempt ' + attempt_id)


def reconcile(state, scope, candidates=()):
    """Decide whether a new attempt may be produced for this scope.

    ``candidates`` are fresh provider observations of open work (PRs, queued
    runs) with their own canonical scopes. Anything overlapping means the
    existing work must be reconciled first; nothing is cancelled or replaced.
    """
    queues = validate(state) or empty(state)
    scope = normalize_scope(scope, queues['member'])
    for name in QUEUES:
        for entry in queues[name]:
            if overlaps(entry['scope'], scope):
                return {'decision': 'WAIT_EXISTING', 'attempt_id': entry['attempt_id'], 'queue': name,
                        'reason': 'open attempt covers this scope; recover or finish it, do not restart'}
    for candidate in candidates:
        other = normalize_scope(candidate.get('scope'), queues['member'])
        if overlaps(other, scope):
            return {'decision': 'RECONCILE_CANDIDATE', 'candidate': candidate.get('ref'),
                    'reason': 'open candidate covers this scope; classify it before producing'}
    return {'decision': 'PRODUCE', 'reason': 'no open attempt or candidate overlaps this scope'}


def enqueue_execution(state, holder, attempt_id, scope, checkout_sha, now,
                      candidates=(), bilateral=False, correlation=None):
    new = copy.deepcopy(state)
    queues = validate(new) or empty(new)
    new['stem06_queues'] = queues
    scope = normalize_scope(scope, queues['member'])
    require_lease(queues, holder, scope, now)
    if not isinstance(attempt_id, str) or not ATTEMPT.fullmatch(attempt_id):
        raise QueueError('invalid attempt_id')
    if any(e['attempt_id'] == attempt_id for n in QUEUES + ('closed',) for e in queues[n]):
        raise QueueError('attempt_id already used; recover it instead of restarting')
    if not isinstance(checkout_sha, str) or not SHA.fullmatch(checkout_sha):
        raise QueueError('exact 40-hex checkout required')
    decision = reconcile(new, scope, candidates)
    if decision['decision'] != 'PRODUCE':
        raise QueueError('%s: %s' % (decision['decision'], decision['reason']))
    entry = {'attempt_id': attempt_id, 'queue': 'execution', 'scope': scope,
             'checkout_sha': checkout_sha, 'created_utc': stamp(now), 'writer': holder,
             'correlation': correlation or attempt_id,
             'bilateral': ({'peer': PEER[queues['member']]} if bilateral else None)}
    queues['execution'].append(entry)
    validate(new)
    return new


def normalize_receipt(receipt, repository):
    required = {'repository', 'workflow', 'run_id', 'run_attempt', 'job_ids', 'checkout_sha', 'conclusion'}
    optional = {'artifact_id', 'artifact_sha256', 'correlation'}
    if not isinstance(receipt, dict) or not required <= set(receipt) or set(receipt) - required - optional:
        raise QueueError('receipt needs repository, workflow, run_id, run_attempt, job_ids, checkout_sha, conclusion')
    if receipt['repository'] != repository:
        raise QueueError('receipt from another repository')
    for field in ('run_id', 'run_attempt'):
        if type(receipt[field]) is not int or receipt[field] <= 0:
            raise QueueError('invalid receipt ' + field)
    jobs = receipt['job_ids']
    if (not isinstance(jobs, list) or not jobs or len(set(jobs)) != len(jobs)
            or any(type(j) is not int or j <= 0 for j in jobs)):
        raise QueueError('receipt needs complete distinct positive job ids')
    if not SHA.fullmatch(str(receipt['checkout_sha'])):
        raise QueueError('receipt checkout must be an exact SHA from the job logs')
    if 'artifact_sha256' in receipt and not DIGEST.fullmatch(str(receipt['artifact_sha256'])):
        raise QueueError('invalid artifact digest')
    result = dict(receipt)
    result['job_ids'] = sorted(jobs)
    return result


def recover_receipts(state, runs):
    """Match open execution attempts to fresh provider runs by correlation.

    Returns RECOVER (move the existing attempt), WAIT (run still active) or
    DISPATCH_ALLOWED (no run found for that attempt). Never a new attempt.
    """
    queues = validate(state) or empty(state)
    plans = []
    for entry in queues['execution']:
        matches = [r for r in runs if r.get('correlation') == entry['correlation']]
        if not matches:
            plans.append({'attempt_id': entry['attempt_id'], 'decision': 'DISPATCH_ALLOWED',
                          'reason': 'no provider run carries this correlation; reuse the same attempt_id'})
            continue
        latest = max(matches, key=lambda r: (r.get('run_attempt', 1), r.get('id', 0)))
        if latest.get('status') != 'completed':
            plans.append({'attempt_id': entry['attempt_id'], 'decision': 'WAIT', 'run_id': latest.get('id'),
                          'reason': 'run active for this attempt; do not dispatch again'})
        else:
            plans.append({'attempt_id': entry['attempt_id'], 'decision': 'RECOVER', 'run_id': latest.get('id'),
                          'reason': 'completed run found; record its receipt on the same attempt'})
    return plans


def provider_runs(rows):
    """Normalize ``gh run list`` observations for receipt recovery matching."""
    if not isinstance(rows, list):
        raise QueueError('run observations must be a list')
    result = []
    for row in rows:
        if not isinstance(row, dict):
            raise QueueError('invalid run observation')
        run_id = row.get('databaseId', row.get('id'))
        if type(run_id) is not int or run_id <= 0:
            raise QueueError('run observation needs a positive id')
        status = row.get('status')
        if not isinstance(status, str) or not status:
            raise QueueError('run observation needs a status')
        attempt = row.get('run_attempt', 1)
        if type(attempt) is not int or attempt < 1:
            raise QueueError('invalid run attempt')
        result.append({'id': run_id, 'status': status, 'run_attempt': attempt,
                       'correlation': row.get('displayTitle')})
    return result


def _pacing_identity(window):
    fields = ('scope', 'criterion', 'cohort_sha256', 'before_sha', 'after_sha',
              'start', 'end', 'evidence_ref')
    if not isinstance(window, dict) or any(not isinstance(window.get(f), str) for f in fields):
        return None
    return tuple(window[f] for f in fields)


def pacing_preflight(state, scope, observations, pace_scope=None):
    """Consume reviewed SCI pace projections as a read-only dispatch signal.

    Uses the reviewed STEM-08 instrument without granting PASS, REUSE or
    dispatch authority. Only rows for this repository are selected, so Lite and
    Plus coverage are never added together. Identical windows attributed to
    both products are rejected as double counting.
    """
    if not isinstance(observations, dict) or not isinstance(observations.get('windows'), list):
        raise QueueError('STEM-08 pacing observations need a windows list')
    if pace_scope is not None and (not isinstance(pace_scope, str) or not pace_scope.strip()):
        raise QueueError('invalid STEM-08 pace scope')
    seen = {}
    for window in observations['windows']:
        if not isinstance(window, dict):
            raise QueueError('invalid STEM-08 pacing window')
        if window.get('line') != 'SCI':
            raise QueueError('STEM-08 pacing consumes only SCI line observations')
        identity = _pacing_identity(window)
        if identity is not None:
            repository = window.get('repository')
            if identity in seen and seen[identity] != repository:
                raise QueueError('double counting between products: identical pace window in both repositories')
            seen[identity] = repository
    payload = {'windows': observations['windows']}
    if 'causal_projections' in observations:
        payload['causal_projections'] = observations['causal_projections']
    try:
        summary = pace.summarize(payload)
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise QueueError('STEM-08 pacing rejected: %s' % error) from error
    repository = state['repository']
    members = [row for row in summary['members'] if row['repository'] == repository]
    rows = [row for row in summary['sac'] if row['repository'] == repository]
    if not members and not rows:
        return {'authority': 'DIAGNOSTIC_ONLY_NO_PASS_NO_REUSE_NO_DISPATCH',
                'instrument': 'pace.py', 'decision': 'MEASURE',
                'baseline_only': True, 'applicable': True,
                'action': 'MEASURE_AND_CONTINUE', 'actions': [], 'signals': [],
                'continue_independent': True, 'rows': [], 'pairs': [],
                'grants_pass': False, 'grants_dispatch': False}
    if len(rows) != len(members):
        raise QueueError('STEM-08 pacing member/SAC projection mismatch')
    target = {pace_scope} if pace_scope is not None else set(scope['ids'])
    matched = [row for row in rows if row['scope'] in target]
    pairs = [p for p in summary['pairs'] if p.get('line') == 'SCI' and p.get('scope') in target]
    result = {'authority': 'DIAGNOSTIC_ONLY_NO_PASS_NO_REUSE_NO_DISPATCH',
              'instrument': 'pace.py', 'decision': summary['decision'],
              'baseline_only': False,
              'local_scopes': sorted({row['scope'] for row in rows}),
              'applicable': bool(matched), 'rows': matched, 'pairs': pairs,
              'grants_pass': False, 'grants_dispatch': False}
    if not matched:
        result.update(action=None, actions=[], signals=[], continue_independent=None)
        return result
    actions = sorted({row['action'] for row in matched})
    def rank(action):
        if action in PACING_HOLD_ORDER:
            return (0, PACING_HOLD_ORDER.index(action), action)
        if action in PACING_CONTINUE:
            return (2, 0, action)
        return (1, 0, action)  # unknown SAC action fails closed as a hold
    independent = {row.get('continue_independent') for row in matched}
    result.update(action=min(actions, key=rank), actions=actions,
                  signals=sorted({signal for row in matched for signal in row['signals']}),
                  continue_independent=(True if independent == {True} else
                                        False if False in independent else None))
    return result


def preflight(state, scope, candidates=(), runs=(), pace_observations=None, pace_scope=None):
    """Reconcile and recover one scope before the runner produces a new run.

    Read-only. Returns PRODUCE, RECONCILE_CANDIDATE, WAIT, RECOVER,
    DISPATCH_ALLOWED (dispatch under the existing attempt and correlation) or
    SAC_HOLD when an applicable reviewed STEM-08 signal requires investigation
    or verification first. Never creates, restarts or closes an attempt.
    """
    queues = validate(state)
    scope = normalize_scope(scope, member_of(state))
    pacing = None
    if pace_observations is not None:
        pacing = pacing_preflight(state, scope, pace_observations, pace_scope)
    decision = reconcile(state, scope, candidates)
    if decision['decision'] == 'RECONCILE_CANDIDATE':
        base = decision
    elif decision['decision'] == 'PRODUCE':
        base = {'decision': 'PRODUCE',
                'reason': 'no stem06_queues yet' if queues is None else decision['reason']}
    else:
        attempt_id = decision['attempt_id']
        plan = next((p for p in recover_receipts(state, runs) if p['attempt_id'] == attempt_id), None)
        if plan is None or plan['decision'] == 'DISPATCH_ALLOWED':
            entry = find(queues, attempt_id)[2]
            base = {'decision': 'DISPATCH_ALLOWED', 'attempt_id': attempt_id,
                    'correlation': entry['correlation'],
                    'reason': 'open attempt without a matching run; dispatch under the same attempt and correlation'}
        else:
            base = {'decision': plan['decision'], 'attempt_id': attempt_id,
                    'run_id': plan.get('run_id'), 'reason': plan['reason']}
    if pacing is not None:
        base = dict(base)
        base['pacing'] = pacing
        # An active campaign/attempt (WAIT/RECOVER/RECONCILE_CANDIDATE) keeps
        # precedence; a measured SAC signal only holds otherwise-dispatchable work.
        if (pacing['applicable'] and pacing['action'] not in PACING_CONTINUE
                and base['decision'] in ('PRODUCE', 'DISPATCH_ALLOWED')):
            return {'decision': 'SAC_HOLD', 'base_decision': base['decision'],
                    'sac_action': pacing['action'], 'signals': pacing['signals'],
                    'pacing': pacing,
                    'reason': 'STEM-08 SAC action %s requires investigation or verification before dispatch; no new run' % pacing['action']}
    return base


def record_receipt(state, holder, attempt_id, receipt, now):
    new = copy.deepcopy(state)
    queues = validate(new)
    if queues is None:
        raise QueueError('no stem06_queues to update')
    name, index, entry = find(queues, attempt_id)
    require_lease(queues, holder, entry['scope'], now)
    receipt = normalize_receipt(receipt, new['repository'])
    if name != 'execution':
        if entry.get('receipt') == receipt:
            return new  # idempotent recovery of the same receipt
        raise QueueError('attempt already has a different receipt; never overwrite evidence')
    if receipt['checkout_sha'] != entry['checkout_sha']:
        raise QueueError('receipt checkout differs from the attempt checkout; open a new attempt')
    if receipt.get('correlation', entry['correlation']) != entry['correlation']:
        raise QueueError('receipt correlation differs from the attempt')
    entry = queues['execution'].pop(index)
    entry.update(queue='adjudication', receipt=receipt, receipt_recorded_utc=stamp(now))
    queues['adjudication'].append(entry)
    validate(new)
    return new


def adjudicate(state, holder, attempt_id, decision, criterion, now, reason):
    """Local adjudication only. ACCEPT_FOR_INTEGRATION is not PASS or REUSE."""
    if decision not in ADJUDICATIONS:
        raise QueueError('decision must be one of ' + ', '.join(ADJUDICATIONS))
    if not isinstance(criterion, str) or not criterion.strip() or not isinstance(reason, str) or not reason.strip():
        raise QueueError('criterion and reason are required')
    new = copy.deepcopy(state)
    queues = validate(new)
    if queues is None:
        raise QueueError('no stem06_queues to update')
    name, index, entry = find(queues, attempt_id)
    if name != 'adjudication':
        raise QueueError('attempt is in %s, not adjudication' % name)
    require_lease(queues, holder, entry['scope'], now)
    if decision == 'ACCEPT_FOR_INTEGRATION' and entry['receipt']['conclusion'] != 'success':
        raise QueueError('a non-success receipt cannot be accepted for integration')
    record = {'decision': decision, 'criterion': criterion, 'reason': reason,
              'authority': 'LOCAL_' + queues['member'].upper(), 'writer': holder,
              'decided_utc': stamp(now), 'grants_pass': False}
    if decision == 'REVIEW':
        entry['review'] = record
        validate(new)
        return new
    entry = queues['adjudication'].pop(index)
    entry['adjudication'] = record
    if decision == 'REJECT':
        entry.update(queue='closed', outcome='REJECTED', closed_utc=stamp(now))
        queues['closed'].append(entry)
    else:
        entry['queue'] = 'integration'
        queues['integration'].append(entry)
    validate(new)
    return new


def record_integration(state, holder, attempt_id, integrated, now):
    new = copy.deepcopy(state)
    queues = validate(new)
    if queues is None:
        raise QueueError('no stem06_queues to update')
    name, index, entry = find(queues, attempt_id)
    if name != 'integration':
        raise QueueError('attempt is in %s, not integration' % name)
    require_lease(queues, holder, entry['scope'], now)
    if (not isinstance(integrated, dict) or set(integrated) != {'branch', 'commit_sha', 'tree_sha', 'pr'}
            or integrated['branch'] != new['canonical_branch']
            or not SHA.fullmatch(str(integrated['commit_sha'])) or not SHA.fullmatch(str(integrated['tree_sha']))
            or (integrated['pr'] is not None and (type(integrated['pr']) is not int or integrated['pr'] <= 0))):
        raise QueueError('integration needs canonical branch, exact commit and tree SHA, and PR or null')
    entry = queues['integration'].pop(index)
    entry.update(integration=dict(integrated, recorded_utc=stamp(now)))
    if entry.get('bilateral'):
        entry.update(queue='closed', outcome='BILATERAL_PENDING', closed_utc=stamp(now))
    else:
        entry.update(queue='closed', outcome='INTEGRATED', closed_utc=stamp(now))
    queues['closed'].append(entry)
    validate(new)
    return new


def bilateral_status(local_state, peer_state, attempt_id, peer_attempt_id):
    """Bilateral closure is computed, never written by one member alone."""
    local = validate(local_state)
    peer = validate(peer_state)
    if local is None or peer is None:
        return 'BILATERAL_PENDING'
    if PEER[local['member']] != peer['member']:
        raise QueueError('peer state is not the other member')
    try:
        _, _, a = find(local, attempt_id)
        _, _, b = find(peer, peer_attempt_id)
    except QueueError:
        return 'BILATERAL_PENDING'
    done = ('BILATERAL_PENDING', 'INTEGRATED')
    if (a.get('outcome') in done and b.get('outcome') in done and a.get('bilateral') and b.get('bilateral')
            and a['adjudication']['decision'] == b['adjudication']['decision'] == 'ACCEPT_FOR_INTEGRATION'):
        return 'BOTH_INTEGRATED_NO_PASS'
    return 'BILATERAL_PENDING'


def git(root, *args):
    return subprocess.check_output(['git', '-C', str(root), *args]).decode().strip()


def blob_sha(data):
    return hashlib.sha1(b'blob %d\0' % len(data) + data).hexdigest()


def verify_checkout(root, expected_head):
    """Exclusive writing starts only from the exact, clean, observed HEAD."""
    if not SHA.fullmatch(str(expected_head)):
        raise QueueError('expected HEAD must be an exact SHA')
    head = git(root, 'rev-parse', 'HEAD')
    if head != expected_head:
        raise QueueError('checkout HEAD %s differs from observed %s' % (head, expected_head))
    if git(root, 'status', '--porcelain'):
        raise QueueError('checkout has uncommitted changes')
    return head


def cas_write(path, expected_revision, expected_blob, mutate, now):
    """Compare-and-swap on the index file; returns (new_blob, new_revision).

    ``mutate`` receives a copy of the state and returns the new state. The
    revision is incremented here; mutations cannot set it. The caller must
    then publish with a non-force ref update guarded by the observed HEAD.
    """
    path = Path(path)
    data = path.read_bytes()
    if blob_sha(data) != expected_blob:
        raise QueueError('CAS: index blob changed; refresh and reconcile')
    state = json.loads(data)
    if state.get('revision') != expected_revision:
        raise QueueError('CAS: revision changed; refresh and reconcile')
    validate(state)
    updated = mutate(copy.deepcopy(state))
    if updated.get('revision') != expected_revision:
        raise QueueError('mutation must not change revision')
    if {k: v for k, v in updated.items() if k not in ('stem06_queues', 'updated_utc')} != \
            {k: v for k, v in state.items() if k not in ('stem06_queues', 'updated_utc')}:
        raise QueueError('queue writer may only change stem06_queues and updated_utc')
    validate(updated)
    updated['revision'] = expected_revision + 1
    updated['updated_utc'] = stamp(now)
    out = (json.dumps(updated, indent=2, ensure_ascii=False) + '\n').encode()
    path.write_bytes(out)
    return blob_sha(out), updated['revision']


def summary(state, now=None):
    now = now or datetime.now(timezone.utc)
    queues = validate(state)
    if queues is None:
        return {'repository': state.get('repository'), 'stem06_queues': 'ABSENT'}
    return {'repository': state['repository'], 'member': queues['member'], 'revision': state['revision'],
            'execution': [e['attempt_id'] for e in queues['execution']],
            'adjudication': [e['attempt_id'] for e in queues['adjudication']],
            'integration': [e['attempt_id'] for e in queues['integration']],
            'closed': {e['attempt_id']: e['outcome'] for e in queues['closed']},
            'active_leases': [{'holder': l['holder'], 'expires_utc': l['expires_utc']}
                              for l in active_leases(queues, now)],
            'grants_pass': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('command', choices=('validate', 'status', 'blob', 'preflight'))
    parser.add_argument('--state', default='qa/certification/continuity.json')
    parser.add_argument('--gate')
    parser.add_argument('--ids', nargs='*', default=[])
    parser.add_argument('--files', nargs='*', default=[])
    parser.add_argument('--contract')
    parser.add_argument('--candidates', help='JSON list of fresh candidate observations')
    parser.add_argument('--runs', help='JSON list from gh run list')
    parser.add_argument('--pace', help='JSON reviewed STEM-08 pace observations')
    parser.add_argument('--pace-scope', help='pacing scope to bind (default: preflight ids)')
    args = parser.parse_args()
    try:
        path = Path(args.state)
        state = json.loads(path.read_text())
        if args.command == 'blob':
            print(json.dumps({'blob': blob_sha(path.read_bytes()), 'revision': state.get('revision')}))
        elif args.command == 'validate':
            validate(state)
            print('OK')
        elif args.command == 'preflight':
            if not args.gate and not args.ids:
                raise QueueError('preflight requires --gate or --ids')
            scope = {'member': member_of(state), 'ids': args.ids or [args.gate],
                     'files': args.files, 'contract': args.contract}
            candidates = json.loads(Path(args.candidates).read_text()) if args.candidates else []
            runs = provider_runs(json.loads(Path(args.runs).read_text())) if args.runs else []
            pace_observations = json.loads(Path(args.pace).read_text()) if args.pace else None
            print(json.dumps(preflight(state, scope, candidates, runs, pace_observations,
                                       args.pace_scope), indent=2, ensure_ascii=False))
        else:
            print(json.dumps(summary(state), indent=2, ensure_ascii=False))
    except (QueueError, ValueError, KeyError, OSError) as error:
        parser.exit(2, 'REFRESH: %s\n' % error)


if __name__ == '__main__':
    main()
