"""Measure rule changes on unchanged descriptions, with no new model judgments."""
from collections import Counter
import json

from benchmark import OUT, read, save
from cue_fresh_score import verify_cues, verify_reconstruction
from downstream_replay import outcomes, identity
from exercise_library_generator_pkg.structured_discovery import assess_transfer

DEST = OUT / 'transfer'


def replay(sample):
    folder = OUT / 'cues' / sample
    generation, stages = outcomes(folder)
    source = read(folder / 'live/source.json')
    verify_cues(generation, source, archived=True)
    labels = iter(read(folder / 'labels.json'))
    rows = []
    for scope in generation['inventoryScopes']:
        primary = next((p['type'] for p in source['equipments'] if p['id'] in scope['scope']), None)
        for record in scope.get('reconstructions', []):
            label = next(labels)
            verify_reconstruction(record)
            if any(record[k] != label[k] for k in ('plan', 'description')):
                raise ValueError('Blind case changed')
            entry = {k: record[k] for k in ('plan', 'description', 'rigid')}
            entry['primaryType'] = primary

            def frozen(messages):
                return json.dumps({'slot': record['second']})

            result = assess_transfer(frozen, {'slot': entry}, {'slot': record['observed']})['slot']
            old_stage = stages[identity(label['description']['name'], label['plan'])]['stage']
            rows.append(dict(sample=sample, n=label['n'], name=label['description']['name'],
                             verdict=label['verdict'], before=record['status'], after=result['status'],
                             priorStage=old_stage, evidence=result))
    if next(labels, None) is not None:
        raise ValueError('Unmatched label')
    return rows


def main():
    rows = replay('paired') + replay('fresh')
    if len(rows) != 73:
        raise ValueError('Incomplete frozen sample')
    DEST.mkdir(exist_ok=True)
    save(DEST / 'frozen.json', rows)
    lines = ['# Frozen review of load transfer, names and reconstruction', '',
             'Both prior samples retain their descriptions, blind judgments and model observations. '
             'These are reconstruction decisions before downstream checks. Repeated movements may occur across samples.',
             '', '| Independent assessment | Cases | Passed before | Passed now |',
             '|---|---:|---:|---:|']
    for label in ('valid', 'problem', 'verify'):
        sample = [r for r in rows if r['verdict'] == label]
        counts = [sum(r[k] == 'PASS' for r in sample) for k in ('before', 'after')]
        lines.append(f'| {label} | {len(sample)} | {counts[0]} | {counts[1]} |')
    lines += ['', '## Changed decisions', '', '| Sample | Name | Assessment | Before | Now | Evidence |',
              '|---|---|---|---|---|---|']
    for row in rows:
        if row['before'] != row['after']:
            reasons = row['evidence'].get('physicalConflicts', []) or ['Bench contact explicit in setup']
            lines.append(f"| {row['sample']} {row['n']} | {row['name']} | {row['verdict']} | "
                         f"{row['before']} | {row['after']} | {' · '.join(reasons)} |")
    lines += ['', '[All frozen readings and decisions](frozen.json)']
    (DEST / 'report.md').write_text('\n'.join(lines) + '\n')
    print(Counter((r['verdict'], r['before'], r['after']) for r in rows))


if __name__ == '__main__':
    main()
