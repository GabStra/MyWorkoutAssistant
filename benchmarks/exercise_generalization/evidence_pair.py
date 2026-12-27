"""Reproduce the two frozen comparisons and verify cached production reviews."""
from collections import Counter
from shutil import copyfile
import sys

from benchmark import OUT, decisions, generate, read, save
from cue_fresh_score import verify_cues
from downstream_replay import identity, outcomes
from novelty_coverage import verify_scope, Update
from plan_generate import cue_inputs, digest, discovery_history, screened_records, main
from exercise_library_generator_pkg.structured_discovery import bind_profiles

ROOT = OUT / 'evidence/production'


def run(sample, *, frozen=False):
    baseline = OUT / 'orientation/checked' / ('fresh' if sample == 'holdout' else 'paired')
    dest = (OUT / 'evidence/checked' if frozen else ROOT) / ('final' if sample == 'paired' else sample)
    fresh = sample == 'fresh'
    options = dict(bearing=True, orientation=sample == 'holdout', evidence=fresh)
    if '--live' in sys.argv:
        if frozen:
            return
        if not fresh:
            cache = dest / 'cache'
            cache.mkdir(mode=0o700, parents=True, exist_ok=True)
            for path in (baseline / 'cache').iterdir():
                if path.is_file() and len(path.name) == 64 and not (cache / path.name).exists():
                    copyfile(path, cache / path.name)
        main(downstream=dest, **options)
        return
    live = dest / 'live'
    run = read(live / 'run.json')
    base, previous, gear, items = cue_inputs(**options)
    history = discovery_history(gear, **options)
    if run['inputDigest'] != digest([previous, gear]) or run['historyDigest'] != digest(history):
        raise ValueError('History or equipment changed')
    generation, stages = outcomes(dest)

    def offline(messages):
        return (dest / 'cache' / digest([run['model'], messages])).read_text()

    def invoke(client, messages, *args, **kwargs):
        return offline(messages)

    verify_cues(generation, gear, orientation=True, singular=not frozen)
    retained = Update(base, gear, None).retained
    for scope in generation['inventoryScopes']:
        ids = {e['id'] for e in gear['equipments'] if e['id'] in scope['scope']}
        verify_scope(dest, scope, gear, ids, retained, history, previous, offline, True, True, True, evidence=True, singular=not frozen)
    excluded = {r['id'] for r in read(live / 'excluded.json')}
    rows = [r for r in read(live / 'drafts.json') if r['id'] not in excluded]
    receipts, disputes = {}, {}
    if rows:
        plans = generation['physicalPlans']
        reviewed = generate.enrich_library(dict(gear, exerciseDefinitions=rows), calls=(invoke, invoke),
            batch_size=4, generated=True, physical_plans=plans, review_receipts=receipts, adjudications=disputes)
        if bind_profiles(reviewed, plans) != read(live / 'reviewed.json'):
            raise ValueError('Reviewed output changed')
    if receipts != read(live / 'cue-reviews.json') or disputes != read(live / 'cue-adjudications.json'):
        raise ValueError('Cue adjudication changed')
    source = read(live / 'source.json')['exerciseDefinitions']
    if source:
        prior = decisions(source, read(live / 'mechanics.json'))
        if (generate.mechanics.screen(source, items, offline, 5) != prior or
                generate.execution.audit(source, items, prior, offline, 5) != read(live / 'execution.json')):
            raise ValueError('Audit changed')
    if fresh:
        return
    if run != read(baseline / 'live/run.json'):
        raise ValueError('Different generation inputs')
    original, old_stages = outcomes(baseline)
    for a, b in zip(original['inventoryScopes'], generation['inventoryScopes'], strict=True):
        if a['scope'] != b['scope'] or a['selections'] != b['selections']:
            raise ValueError('Selection changed')

    def key(r):
        text = dict(r['description'])
        if not frozen:
            text['executionCue'] = text['executionCue'].replace('to the sides', 'to the side').replace(
                'toward your sides', 'toward your side')
        return digest([r['primary'], r['supports'], r['plan'], text])

    labels = read(baseline / ('results.json' if sample == 'paired' else 'screen-results.json'))
    cases = screened_records(generation, gear)
    if Counter(map(key, cases)) != Counter(map(key, labels)):
        raise ValueError('Candidate, binding or cue changed')
    descriptions = {key(r): r['description'] for r in cases}
    results = []
    for row in labels:
        identifier = identity(row['description']['name'], row['plan'])
        before = old_stages.get(identifier, {}).get('stage', 'Novelty hold')
        after = stages.get(identifier, dict(stage='Novelty hold', reasons=[]))
        description = descriptions[key(row)]
        results.append(dict(row, **after, before=before, description=description,
                            changed=row['description'] != description))
    save(dest / 'results.json', results)
    changed = sum(row['changed'] for row in results)
    lines = ['# Same-plan comparison', '', 'All names, plans, equipment and history are unchanged. '
             f'{changed} instructions changed only in grammatical number. Labels refer to the original cues.',
             '', '| Exercise | Independent label | Before | After |', '|---|---|---|---|']
    for row in results:
        label = ('novel' if row['novel'] else 'repeat') + ', ' + row['verdict']
        lines.append(f"| {row['description']['name']} | {label} | {row['before']} | {row['stage']} |")
        if row['before'] != row['stage']:
            print(lines[-1])
    lines += ['', '[Discovery evidence](live/generation.json) · [Cue disputes](live/cue-adjudications.json) '
              '· [Execution audit](live/execution.json)']
    (dest / 'report.md').write_text('\n'.join(lines) + '\n')
    for stage in ('before', 'stage'):
        print(sample, stage, Counter((r['novel'], r['verdict']) for r in results if r[stage] == 'Audit PASS'))


if __name__ == '__main__':
    for sample in ('paired', 'holdout', 'fresh'):
        run(sample, frozen=True)
        run(sample)
