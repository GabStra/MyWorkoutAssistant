"""Replay the bearing sample with fixed selections, history and naming inputs."""
from shutil import copyfile
import sys
from benchmark import OUT, read, save
from plan_generate import main as generate_sample, screened_records, digest
from downstream_replay import outcomes, identity, records
from cue_fresh_score import verify_cues, verify_reconstruction

BASE = OUT / 'bearing/fresh'
ROOT = OUT / 'orientation/checked'


def run(fresh):
    sample = 'fresh' if fresh else 'paired'
    dest = ROOT / sample
    cache = dest / 'cache'
    cache.mkdir(mode=0o700, parents=True, exist_ok=True)
    seed = OUT / 'orientation/final' / sample
    if not seed.is_dir():
        seed = BASE
    for path in (seed / 'cache').iterdir():
        if path.is_file() and len(path.name) == 64 and not (cache / path.name).exists():
            copyfile(path, cache / path.name)
    generate_sample(orientation=fresh, bearing=True, downstream=dest)


if __name__ == '__main__' and '--live' in sys.argv:
    run('--fresh' in sys.argv)


def compare(sample="paired"):
    from collections import Counter
    from benchmark import generate, decisions
    from plan_generate import cue_inputs
    from exercise_library_generator_pkg.structured_discovery import missing_evidence

    dest = ROOT / sample
    live = dest / 'live'
    run = read(live / 'run.json')
    if run != read(BASE / 'live/run.json'):
        raise ValueError('Different input history')
    base, previous, gear, items = cue_inputs(bearing=True)
    if run['inputDigest'] != digest([previous, gear]):
        raise ValueError('Equipment changed')
    generation, stages = outcomes(dest)
    original = read(BASE / 'live/generation.json')
    for before, after in zip(original['inventoryScopes'], generation['inventoryScopes'], strict=True):
        if before['selections'] != after['selections'] or before['scope'] != after['scope']:
            raise ValueError('Selection changed')
    verify_cues(generation, gear, orientation=True)
    for record in records(generation):
        verify_reconstruction(record, phases=True, joint_model=True, orientation_model=True)
    source = read(live / 'source.json')['exerciseDefinitions']
    for row in source:
        if missing_evidence(row, generation['physicalPlans'][row['id']]):
            raise ValueError('Missing plan evidence')

    def offline(messages):
        return (dest / 'cache' / digest([run['model'], messages])).read_text()

    if sample == 'paired':
        from novelty_coverage import verify_scope, Update, discovery_history
        history = discovery_history(gear, bearing=True)
        if digest(history) != run['historyDigest']:
            raise ValueError('Different plan history')
        retained = Update(base, gear, None).retained
        for scope in generation['inventoryScopes']:
            ids = {e['id'] for e in gear['equipments'] if e['id'] in scope['scope']}
            verify_scope(dest, scope, gear, ids, retained, history, previous, offline, True, True, True)
    if source:
        prior = decisions(source, read(live / 'mechanics.json'))
        if prior != generate.mechanics.screen(source, items, offline, 5):
            raise ValueError('Mechanics replay changed')
        if generate.execution.audit(source, items, prior, offline, 5) != read(live / 'execution.json'):
            raise ValueError('Execution replay changed')

    def key(row):
        return digest([row['primary'], row['supports'], row['plan'], row['description']['name']])

    old = {key(r): r for r in read(BASE / 'screen-results.json')}
    previous = {key(r): r['stage'] for r in read(BASE / 'results.json')}
    cases = screened_records(generation, gear)
    if len(cases) != len(old) or set(map(key, cases)) != set(old):
        raise ValueError('Plan, name or binding changed')
    results = []
    for case in cases:
        row = old[key(case)]
        before = previous.get(key(case), 'Novelty hold')
        stage = stages.get(identity(case['description']['name'], case['plan']),
                           dict(stage='Novelty hold', reasons=[]))
        target = row['novel'] and row['verdict'] == 'valid' and (before == 'Novelty hold' or before.startswith('Reconstruction'))
        results.append(dict(case, before=before, novel=row['novel'], verdict=row['verdict'],
                            changed=case['description'] != row['description'], target=target, **stage))
    save(dest / 'results.json', results)
    lines = ['# Same-plan comparison', '',
             'The equipment, exclusions, selections, names and physical plans are identical. '
             'The independent labels refer to the original instructions. The cue column identifies revised wording. '
             'Final model judgments can vary with batch composition.', '',
             '| Name | Original novelty | Cue | Previous outcome | Current outcome |',
             '|---|---|---|---|---|']
    for row in sorted(results, key=lambda r: not r['target']):
        lines.append(f"| {row['description']['name']} | {'Novel' if row['novel'] else 'Repeat'} "
                     f"| {'Revised' if row['changed'] else 'Same'} | {row['before']} | {row['stage']} |")
        if row['target'] or row['stage'] == 'Audit PASS':
            print(lines[-1])
    print(Counter(r['stage'] for r in results if r['target']))
    lines += ['', '## Outcome of the twelve original holds', '']
    for group in ('Novelty', 'Reconstruction'):
        affected = [r for r in results if r['target'] and r['before'].startswith(group)]
        cleared = sum(not r['stage'].startswith(group) for r in affected)
        passed = sum(r['stage'] == 'Audit PASS' for r in affected)
        lines.append(f'- {group} cleared for {cleared} of {len(affected)}. {passed} passed final audit.')
    lines += ['', '## Remaining holds', '',
              'These are recorded reviewer decisions. They can conflict with the equipment or movement plan.', '']
    cue_reviews = read(live / 'cue-reviews.json')
    for row in results:
        if row['target'] and row['stage'] != 'Audit PASS':
            reasons = [cue_reviews.get(row.get('id'), {}).get(r, r) for r in row['reasons']]
            detail = ' '.join(reasons) or 'No confirmed material difference from the prior task.'
            lines.append(f"- **{row['description']['name']}** — {detail}")
    lines += ['', '[All decisions](results.json) · [Plan evidence](live/generation.json) · [Final audit](live/execution.json)']
    (dest / 'report.md').write_text('\n'.join(lines) + '\n')


if __name__ == '__main__' and '--fresh' not in sys.argv:
    compare()
