#!/usr/bin/env python3
"""STEM-03 · señal de solapamiento entre ejecuciones observadas (solo lectura).

Mide identidad material (checkout, entorno, comandos, entradas) frente a
resultados, efectos y obligación. Distingue repetición material de recurrencia
útil (una ejecución cubre varias obligaciones), de conflicto reproducible y de
ejecución estrecha subsumida por otra más amplia en el mismo checkout/entorno.

No fusiona, no cancela, no reutiliza evidencia y no concede PASS: la señal no
adjudica. La decisión queda en la autoridad local existente.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re

SHA = re.compile(r'[0-9a-f]{40}')
FIELDS = ('unit_id', 'obligation', 'checkout', 'environment',
          'commands', 'inputs', 'results', 'effects')
DIMENSIONS = ('checkout', 'environment', 'commands', 'inputs', 'results', 'effects')


class RedundancyError(ValueError):
    """Contract violation: refresh the observation, never force a merge."""


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode('utf-8')).hexdigest()


def text_list(value, label):
    if (not isinstance(value, list)
            or any(not isinstance(item, str) or not item.strip() for item in value)
            or len(set(value)) != len(value)):
        raise RedundancyError('invalid ' + label)
    return tuple(sorted(value))


def normalize(unit):
    if not isinstance(unit, dict) or set(unit) != set(FIELDS):
        raise RedundancyError('unit declares exactly: ' + ', '.join(FIELDS))
    for field in ('unit_id', 'obligation'):
        if not isinstance(unit[field], str) or not unit[field].strip():
            raise RedundancyError('invalid ' + field)
    if not isinstance(unit['checkout'], str) or not SHA.fullmatch(unit['checkout']):
        raise RedundancyError('unit needs an exact 40-hex checkout')
    environment = unit['environment']
    if not isinstance(environment, (str, dict, list)) or not environment:
        raise RedundancyError('invalid environment')
    return {'unit_id': unit['unit_id'].strip(),
            'obligation': unit['obligation'].strip(),
            'checkout': unit['checkout'],
            'environment': canonical(environment),
            'commands': text_list(unit['commands'], 'commands'),
            'inputs': text_list(unit['inputs'], 'inputs'),
            'results': text_list(unit['results'], 'results'),
            'effects': text_list(unit['effects'], 'effects')}


def material(unit):
    return (unit['checkout'], unit['environment'], unit['commands'], unit['inputs'])


def outcome(unit):
    return (unit['results'], unit['effects'])


def measure(units):
    """Classify observed units by material identity; returns a signal only."""
    if not isinstance(units, list) or not units:
        raise RedundancyError('at least one observed unit is required')
    observed = [normalize(unit) for unit in units]
    ids = [unit['unit_id'] for unit in observed]
    if len(set(ids)) != len(ids):
        raise RedundancyError('duplicate unit_id')
    groups = {}
    for unit in observed:
        groups.setdefault(material(unit), []).append(unit)
    duplicates, shared, conflicts = [], [], []
    for members in groups.values():
        for i, a in enumerate(members):
            for b in members[i + 1:]:
                if outcome(a) != outcome(b):
                    conflicts.append([a['unit_id'], b['unit_id']])
                elif a['obligation'] == b['obligation']:
                    duplicates.append([a['unit_id'], b['unit_id']])
                else:
                    shared.append([a['unit_id'], b['unit_id']])
    overlap = {dimension: sum(
        1 for i, a in enumerate(observed) for b in observed[i + 1:]
        if a[dimension] == b[dimension])
        for dimension in DIMENSIONS}
    subsumed = []
    for i, a in enumerate(observed):
        for b in observed[i + 1:]:
            if a['checkout'] != b['checkout'] or a['environment'] != b['environment']:
                continue
            for narrow, wider in ((a, b), (b, a)):
                if (set(narrow['commands']) < set(wider['commands'])
                        and set(narrow['inputs']) <= set(wider['inputs'])):
                    subsumed.append({
                        'narrow': narrow['unit_id'], 'wider': wider['unit_id'],
                        'reason': 'narrow commands are a strict subset of a wider execution on the same checkout/environment'})
    return {'schema': 'redundancy-signal-v1', 'units': len(observed),
            'material_groups': sorted(sorted(u['unit_id'] for u in members)
                                      for members in groups.values() if len(members) > 1),
            'material_identity_sha256': sorted({digest(list(key)) for key in groups}),
            'material_duplicates': sorted(duplicates),
            'shared_evidence': sorted(shared),
            'conflicting_repeats': sorted(conflicts),
            'subsumed_by_wider': sorted(subsumed, key=lambda row: (row['narrow'], row['wider'])),
            'dimension_overlap': overlap,
            'adjudication': 'NONE_SIGNAL_ONLY', 'grants_pass': False,
            'reuses_evidence': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--units', required=True, help='JSON list of observed units')
    parser.add_argument('--output')
    args = parser.parse_args()
    try:
        result = measure(json.loads(Path(args.units).read_text(encoding='utf-8')))
    except (RedundancyError, ValueError, OSError) as error:
        parser.exit(2, 'REFRESH: %s\n' % error)
    text = json.dumps(result, indent=2, ensure_ascii=False) + '\n'
    if args.output:
        Path(args.output).write_text(text, encoding='utf-8')
    print(text, end='')


if __name__ == '__main__':
    main()
