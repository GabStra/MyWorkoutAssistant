"""Replay exact proposals and test request and decision invariance under regrouping."""
from collections import Counter
from shutil import copyfile
import sys
from contextlib import redirect_stdout
from io import StringIO

from benchmark import OUT, decisions, generate, read, save
from cue_fresh_score import verify_cues
from downstream_replay import identity, outcomes
from novelty_coverage import verify_scope, Update
from plan_generate import replay_space, cue_inputs, digest, discovery_history, screened_records, main
from exercise_library_generator_pkg.structured_discovery import bind_profiles

ROOT = OUT / 'isolated/verified'
PREVIOUS = OUT / 'evidence/production'
SAMPLES = {'paired': 'final', 'holdout': 'holdout', 'repeat': 'fresh', 'fresh': None}


def regroup(live, generation, gear, items, offline):
    plans = generation['physicalPlans']
    excluded = {r['id'] for r in read(live / 'excluded.json')}
    drafts = [r for r in read(live / 'drafts.json') if r['id'] not in excluded]
    source = read(live / 'source.json')['exerciseDefinitions']
    expected = read(live / 'reviewed.json')['exerciseDefinitions']
    mechanics = decisions(source, read(live / 'mechanics.json'))
    execution = decisions(source, read(live / 'execution.json'))

    def indexed(rows):
        result = {r['id']: r for r in rows}
        if len(result) != len(rows):
            raise ValueError('Duplicate decision')
        return result

    def replay(groups):
        requests = []
        def call(messages):
            requests.append(digest(messages))
            return offline(messages)
        def invoke(client, messages, *args, **kwargs):
            return call(messages)
        receipts, disputes = {}, {}
        reviewed, first, final = [], [], []
        for batch in groups(drafts):
            library = generate.enrich_library(dict(gear, exerciseDefinitions=batch), calls=(invoke, invoke),
                batch_size=4, generated=True, physical_plans=plans, review_receipts=receipts,
                adjudications=disputes, isolated_reviews=True)
            reviewed.extend(bind_profiles(library, plans)['exerciseDefinitions'])
        for batch in groups(source):
            prior = generate.mechanics.screen(batch, items, call, isolated_reviews=True)
            first.extend(decisions(batch, prior))
            final.extend(decisions(batch, generate.execution.audit(batch, items, prior, call, isolated_reviews=True)))
        if (indexed(reviewed) != indexed(expected) or indexed(first) != indexed(mechanics)
                or indexed(final) != indexed(execution) or receipts != read(live / 'cue-reviews.json')
                or disputes != read(live / 'cue-adjudications.json')):
            raise ValueError('Regrouping changed a decision')
        return sorted(requests)

    normal = replay(lambda rows: [rows] if rows else [])
    reverse = replay(lambda rows: [rows[::-1]] if rows else [])
    singles = replay(lambda rows: [[r] for r in rows])
    if not normal == reverse == singles:
        raise ValueError('Regrouping changed a model request')
    return dict(planned=len(drafts), audited=len(source), requests=len(normal), requestDigest=digest(normal))


def stance_replay(dest, original, report):
    """Check that the only newly withheld outputs are independently labeled stance repeats."""
    labels = read(dest / 'results.json')
    expected = {identity(r['description']['name'], r['plan']): r['id'] for r in labels
                if r['stage'] == 'Audit PASS' and not r['novel']}
    matches = report['normalizedMatches']
    if not expected or {identity(r['name'], r['plan']) for r in matches} != expected.keys():
        raise ValueError('Stance holds differ from the independently labeled repeats')
    for match in matches:
        old, new = match['previous'], match['plan']
        if (match['normalizedFields'] != ['position'] or old['equipmentId'] != match['equipmentId']
                or {new['position'], old['plan']['position']} != {'standing', 'kneeling'}
                or dict(new, position=old['plan']['position']) != old['plan']):
            raise ValueError('Stance changed more than position')
    if report['inventoryScopes'] != original['inventoryScopes']:
        raise ValueError('Selection or review changed before the stance check')
    save(dest / 'stance-matches.json', matches)
    return set(expected.values())


def run(sample, live_run=False, *, normalized=False, recovery=False, solver=False, targeted=False):
    solver = solver or targeted
    recovery = recovery or solver
    normalized = normalized or recovery
    if solver:
        if sample != 'fresh':
            raise ValueError('Solver validation uses the fresh cohort')
        dest, baseline = OUT / ('families/fresh' if targeted else 'solver/fresh'), None
    elif recovery:
        dest = OUT / 'recovery/final' / sample
        baseline = OUT / 'normalized' / ('fresh' if sample == 'latest' else sample) if sample != 'fresh' else None
        screen_sample = 'latest'
    elif normalized:
        dest = OUT / 'normalized' / sample
        baseline = ROOT / ('fresh' if sample == 'previous' else sample) if sample != 'fresh' else None
        screen_sample = 'previous'
    else:
        dest = ROOT / sample
        baseline = PREVIOUS / SAMPLES[sample] if SAMPLES[sample] else None
        screen_sample = 'repeat'
    opts = dict(bearing=True, orientation=sample == 'holdout', evidence=sample == 'repeat',
                isolated=sample in ('fresh', 'previous'), normalized=normalized and sample in ('latest', 'fresh'),
                recovery=recovery and sample == 'fresh', solver=solver, targeted=targeted)
    if live_run:
        if baseline:
            cache = dest / 'cache'
            cache.mkdir(mode=0o700, parents=True, exist_ok=True)
            for path in (baseline / 'cache').iterdir():
                if path.is_file() and len(path.name) == 64 and not (cache / path.name).exists():
                    copyfile(path, cache / path.name)
        main(downstream=dest, **opts)
        return
    live = dest / 'live'
    info = read(live / 'run.json')
    base, previous, gear, items = cue_inputs(**opts)
    history = discovery_history(gear, **opts)
    if solver and info.get('baseDigest') != digest(base):
        raise ValueError('Active definitions changed')
    if info['inputDigest'] != digest([previous, gear]) or info['historyDigest'] != digest(history):
        raise ValueError('History or equipment changed')
    generation, stages = outcomes(dest)
    if generation.get('reviewMode') != 'isolated':
        raise ValueError('Wrong review policy')
    def offline(messages):
        return (dest / 'cache' / digest([info['model'], messages])).read_text()
    # Regenerate with a different worker count and emission batch size. Any
    # changed request is a cache miss, so this check cannot call the model.
    def invoke(client, messages, *args, **kwargs):
        return offline(messages)
    report = {}
    with redirect_stdout(StringIO()):
        library = generate.generate_exercise_library(
            None, gear, request=info['request'], base_library=base, inventory_call=invoke,
            reasoner_call=invoke, chat_call=invoke, audit_passes=0, max_workers=1,
            definition_batch_size=2, coverage_report=report, structured_discovery=True,
            discovery_history=history, discovery_references=tuple(previous), normalized_novelty=normalized, recover_novelty=recovery)
    retained_ids = {row['id'] for row in base['exerciseDefinitions']}
    drafts = [row for row in library['exerciseDefinitions'] if row['id'] not in retained_ids]
    stance_control = solver and not targeted
    removed = stance_replay(dest, generation, report) if stance_control else set()
    expected_drafts = [r for r in read(live / 'drafts.json') if r['id'] not in removed]
    expected_plans = {k: v for k, v in generation['physicalPlans'].items() if k not in removed}
    if drafts != expected_drafts or report['physicalPlans'] != expected_plans:
        raise ValueError('Changing worker count changed definition output')
    if solver and report['legacyPhysics'] != generation['legacyPhysics']:
        raise ValueError('Legacy geometry changed')
    if not stance_control and report.get('normalizedMatches') != generation.get('normalizedMatches'):
        raise ValueError('Normalized match evidence changed')
    verify_cues(generation, gear, orientation=True, singular=True)
    retained = Update(base, gear, None).retained
    for scope in generation['inventoryScopes']:
        ids = {e['id'] for e in gear['equipments'] if e['id'] in scope['scope']}
        verify_scope(dest, scope, gear, ids, retained, history, previous, offline, True, True, True,
                     evidence=True, singular=True, recover_novelty=recovery)
    stability = regroup(live, generation, gear, items, offline)
    save(dest / 'stability.json', stability)
    print(sample, stability)
    if not baseline:
        return
    old, before = outcomes(baseline)
    if info != read(baseline / 'live/run.json'):
        raise ValueError('Different inputs')
    for a, b in zip(old['inventoryScopes'], generation['inventoryScopes'], strict=True):
        if a['scope'] != b['scope'] or a['selections'] != b['selections']:
            raise ValueError('Different selection')
    def key(r):
        return digest([r['primary'], r['supports'], r['plan'], r['description']])
    labels = read(baseline / ('screen-results.json' if sample == screen_sample else 'results.json'))
    if Counter(map(key, screened_records(generation, gear))) != Counter(map(key, labels)):
        raise ValueError('Changed exercise, binding, plan or wording')
    results = []
    title = 'Normalized plan comparison' if normalized else 'Isolated review comparison'
    columns = 'Isolated | Normalized' if normalized else 'Grouped | Isolated'
    if recovery:
        title, columns = 'Novelty recovery comparison', 'Original | With recovery'
    lines = ['# ' + title, '', 'All names, plans, cues, equipment and history are fixed.',
             '', f'| Exercise | Independent label | {columns} |', '|---|---|---|---|']
    for row in labels:
        name = row['description']['name']
        identifier = identity(name, row['plan'])
        prior = before.get(identifier, {}).get('stage', 'Novelty hold')
        after = stages.get(identifier, dict(stage='Novelty hold', reasons=[]))
        result = {k: row[k] for k in ('primary', 'supports', 'plan', 'description', 'novel', 'verdict')}
        results.append(dict(result, before=prior, **after))
        label = ('novel' if row['novel'] else 'repeat') + ', ' + row['verdict']
        lines.append(f"| {name} | {label} | {prior} | {after['stage']} |")
        if prior != after['stage'] and 'Audit PASS' in (prior, after['stage']):
            print(lines[-1])
    if recovery:
        lines += ['', '## Reopened for reconstruction', '']
        reopened = [entry for scope in generation['inventoryScopes'] for entry in scope.get('noveltyScreen', [])
                    if 'recoveryReview' in entry]
        for entry in reopened:
            stage = stages[identity(entry['description']['name'], entry['plan'])]
            lines.append(f"- {entry['description']['name']} — {entry['difference']}, {stage['stage']}")
        if not reopened:
            lines.append('No additional proposals qualified.')
    if normalized:
        lines += ['', '## Matched plans', '']
        for match in generation['normalizedMatches']:
            lines.append(f"- {match['name']} matches {match['previous']['name']} "
                         f"({', '.join(match['normalizedFields']) or 'same task'}).")
        if not generation['normalizedMatches']:
            lines.append('No additional matches.')
    save(dest / 'results.json', results)
    lines += ['', '[Regrouping check](stability.json) · [Discovery](live/generation.json) · [Audit](live/execution.json)']
    (dest / 'report.md').write_text('\n'.join(lines) + '\n')
    for stage in ('before', 'stage'):
        print(sample, stage, Counter((r['novel'], r['verdict']) for r in results if r[stage] == 'Audit PASS'))


if __name__ == '__main__':
    recovery = '--recovery' in sys.argv
    normalized = '--normalized' in sys.argv
    samples = list(SAMPLES)
    if normalized or recovery:
        samples.insert(-1, 'previous')
    if recovery:
        samples.insert(-1, 'latest')
    targeted = '--families' in sys.argv
    solver = '--solver' in sys.argv or targeted
    if solver:
        samples = ['fresh']
    with replay_space(targeted):
        for sample in [arg for arg in sys.argv[1:] if arg not in ('--live', '--normalized', '--recovery', '--solver', '--families')] or samples:
            run(sample, '--live' in sys.argv, normalized=normalized, recovery=recovery, solver=solver, targeted=targeted)
