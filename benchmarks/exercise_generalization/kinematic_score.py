"""Offline comparison on the same descriptions, plans, gear and blind readings."""
import json

from benchmark import read, save
from plan_generate import digest
from shared_score import FOLDER as BASE, ROOT, SAMPLES, STATUSES, inputs
from exercise_library_generator_pkg.mechanics import PHYSICS
from exercise_library_generator_pkg.structured_discovery import assess_kinematics

FOLDER = ROOT / 'kinematic_replay'


def rigid_flags(sample):
    live = ROOT / sample / 'live'
    gear = read(live / 'source.json')['equipments']
    scopes = read(live / 'generation.json')['inventoryScopes']
    for scope, item in zip(scopes, [None, *gear], strict=True):
        if item and not scope['scope'].endswith('exact equipmentId ' + item['id']):
            raise ValueError('Primary equipment identity changed')
        for _ in scope.get('reconstructions', []):
            yield bool(item and PHYSICS[item['type']][1] == 'rigid')


def frozen():
    batches = inputs()  # Verifies manifests and exact joins with original scope receipts.
    if digest(batches) != read(BASE / 'inputs.json')['digest']:
        raise ValueError('Frozen sample changed')
    baseline = read(BASE / 'checked.json')
    flags = [flag for sample in SAMPLES for flag in rigid_flags(sample)]
    offset = 0
    for batch, calls in zip(batches, read(BASE / 'calls.json'), strict=True):
        readings = []
        for signature, expected in calls:
            raw = (BASE / 'cache' / signature).read_text()
            if digest(raw) != expected:
                raise ValueError('Frozen observation changed')
            readings.append(json.loads(raw))
        for i, original in enumerate(batch):
            old = baseline[offset]
            if original != {k: old[k] for k in original} or old['after'] != old['evidence']['status']:
                raise ValueError(f'Baseline identity or decision mismatch at {offset}')
            for field, response in zip(('observed', 'second'), readings):
                slot = f'P{i}'
                if ((slot in response) != (field in old['evidence'])
                        or response.get(slot) != old['evidence'].get(field)):
                    raise ValueError(f'Mismatched {field} at {offset}')
            yield old, flags[offset]
            offset += 1
    if offset != len(baseline) or offset != len(flags):
        raise ValueError('Incomplete frozen sample')


def evaluate(old, rigid):
    evidence = old['evidence']
    entry = dict(plan=old['plan'], description=old['description'], rigid=rigid)
    cues = {k: entry['description'][k] for k in ('setupCue', 'executionCue')}

    def replay(messages):
        if json.loads(messages[-1]['content'])['slots'] != {'slot': cues} or 'second' not in evidence:
            raise ValueError('Unrecorded reconstruction requested')
        return json.dumps({'slot': evidence['second']})

    decision = assess_kinematics(replay, {'slot': entry}, {'slot': evidence['observed']})['slot']
    if decision['status'] not in STATUSES:
        raise ValueError('Unknown decision')
    return dict(old, before=old['after'], after=decision['status'], rigid=rigid, evidence=decision)


def main():
    rows = [evaluate(old, rigid) for old, rigid in frozen()]
    lines = ['# Kinematic checks on frozen descriptions', '',
             'Both versions use the same setup, execution, gear, physical plan and blind observations. '
             'The revised checks also see the rendered joint action. REVIEW and REJECT both withhold '
             'a description. A pass still requires downstream review. These are development samples.', '',
             '| Sample | Independent label | Cases | Previous passes | Revised passes | Review | Reject |',
             '|---|---|---:|---:|---:|---:|---:|']
    for sample in [*SAMPLES, 'Combined']:
        group = [r for r in rows if sample in ('Combined', r['sample'])]
        for label in ('valid', 'problem', 'verify'):
            subset = [r for r in group if r['verdict'] == label]
            counts = [sum(r['before'] == 'PASS' for r in subset)]
            counts += [sum(r['after'] == status for r in subset) for status in STATUSES]
            lines.append(f"| {sample} | {label} | {len(subset)} | " + ' | '.join(map(str, counts)) + ' |')
            print(sample, label, len(subset), 'passes', counts[0], '->', counts[1])
    lines += ['', '## Changed decisions', '',
              '| Case | Description | Independent label | Previous | Revised |',
              '|---|---|---|---|---|']
    for row in rows:
        if row['before'] != row['after']:
            lines.append(f"| {row['sample']}/{row['n']} | {row['description']['name']} "
                         f"| {row['verdict']} | {row['before']} | {row['after']} |")
    lines += ['', '[All decisions and evidence](results.json) · [Baseline](../shared/report.md)']
    FOLDER.mkdir(exist_ok=True)
    save(FOLDER / 'results.json', rows)
    (FOLDER / 'report.md').write_text('\n'.join(lines) + '\n')


if __name__ == '__main__':
    main()
