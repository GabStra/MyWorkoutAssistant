"""Replay the preceding generation, holding proposals and independent labels fixed."""
from shutil import copyfile
import sys

from benchmark import OUT, read, save
from cue_fresh_score import attach_labels, verify_cues, verify_reconstruction
from downstream_replay import identity, outcomes, records
from plan_generate import main as generate_sample, screened_records, shuffled_records, screen_key

BASE = OUT / 'delta/verified/fresh'
DEST = OUT / 'bearing/final/paired'


def run():
    cache = DEST / 'cache'
    cache.mkdir(mode=0o700, parents=True, exist_ok=True)
    for path in (OUT / 'bearing/verified/paired/cache').iterdir():
        if path.is_file() and len(path.name) == 64 and not (cache / path.name).exists():
            copyfile(path, cache / path.name)
    generate_sample(delta=True, downstream=DEST)


if __name__ == '__main__' and '--live' in sys.argv:
    run()


def physical_key(row):
    from plan_generate import digest
    return digest([row['primary'], row['plan'], row['supports'],
                   {k: v for k, v in row['description'].items() if k != 'name'}])


def compare():
    from benchmark import generate, decisions
    from plan_generate import cue_inputs, digest
    from exercise_library_generator_pkg.structured_discovery import missing_evidence

    live = DEST / 'live'
    run = read(live / 'run.json')
    if run != read(BASE / 'live/run.json'):
        raise ValueError('Different generation inputs')
    _, previous, gear, items = cue_inputs(delta=True)
    if run['inputDigest'] != digest([previous, gear]):
        raise ValueError('Inventory or history changed')
    source = read(live / 'source.json')
    rows = source['exerciseDefinitions']
    generation, stages = outcomes(DEST)
    verify_cues(generation, gear)
    for record in records(generation):
        verify_reconstruction(record, phases=True, joint_model=True)
    for row in rows:
        if missing_evidence(row, generation['physicalPlans'][row['id']]):
            raise ValueError('Missing stage or cue evidence')

    def offline(messages):
        return (DEST / 'cache' / digest([run['model'], messages])).read_text()

    prior = decisions(rows, read(live / 'mechanics.json'))
    if prior != generate.mechanics.screen(rows, items, offline, 5):
        raise ValueError('Different mechanics replay')
    audit = generate.execution.audit(rows, items, prior, offline, 5)
    save(DEST / 'verified-execution.json', audit)
    for result in decisions(rows, audit):
        record = generation['physicalPlans'][result['id']]
        key = identity(record['candidate']['name'], record['plan'])
        stages[key] = dict(stage='Audit ' + result['status'], reasons=result['reasons'])

    labels = read(BASE / 'screen-results.json')
    cases = screened_records(generation, gear)
    original = {physical_key(r): r for r in labels}
    if len(original) != len(cases) or set(map(physical_key, cases)) != set(original):
        raise ValueError('Different physical cases')
    previous = {physical_key(r): r for r in read(BASE / 'results.json')}
    results = []
    for case in cases:
        key = physical_key(case)
        name = case['description']['name']
        old = original[key]
        status = stages.get(identity(name, case['plan']), dict(stage='Novelty hold', reasons=[]))
        results.append(dict(case, originalName=old['description']['name'], novel=old['novel'],
                            verdict=old['verdict'], before=previous.get(key, {}).get('stage', 'Novelty hold'),
                            **status))
    save(DEST / 'results.json', results)
    lines = ['# Same-plan comparison', '',
             'The original equipment, history, physical plans and instructions are fixed. '
             'The independent assessments refer to the original descriptions. One conflicting label was corrected. '
             'The final audit reuses the saved model observations and reruns the contact checks.', '',
             '| Original name | Current name | Before | Now |', '|---|---|---|---|']
    for row in results:
        lines.append(f"| {row['originalName']} | {row['description']['name']} | {row['before']} | {row['stage']} |")
        if row['stage'] != row['before']:
            print(lines[-1])
    lines += ['', '[Verified execution](verified-execution.json) · [Physical plans](live/generation.json) · '
              '[Detailed results](results.json)']
    (DEST / 'report.md').write_text('\n'.join(lines) + '\n')


if __name__ == '__main__':
    compare()
