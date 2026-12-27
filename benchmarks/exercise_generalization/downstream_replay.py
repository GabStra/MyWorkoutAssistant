"""Paired, isolated replay of fidelity review, planning and downstream audit."""
import argparse
from collections import Counter
from shutil import copyfile

from benchmark import OUT, decisions, read, save, verify_manifest
from plan_generate import digest, main as generate_sample

from exercise_library_generator_pkg.planning_profiles import _matching_review

BASE = OUT / 'structured/kinematics'
DEST = OUT / 'downstream/final'
OLD_CACHE = OUT / 'downstream/checked/cache'


def identity(name, plan):
    from workout_generator_pkg.exercise_naming import definition_name
    return digest([definition_name(name), plan])


def records(generation):
    return [r for s in generation['inventoryScopes'] for r in s.get('reconstructions', [])]


def outcomes(folder):
    live = folder / 'live'
    generation = read(live / 'generation.json')
    source = read(live / 'source.json')
    stages = read(live / 'stages.json')
    rows = source['exerciseDefinitions']
    if digest(source) != stages['sourceDigest'] or len(rows) != stages['audited'] or (rows and not stages['replayVerified']):
        raise ValueError('Incomplete downstream replay')
    audit = {d['id']: d for d in decisions(rows, read(live / 'execution.json'))}
    held = {r['id']: r['reasons'] for r in read(live / 'held.json')}
    excluded = {r['id'] for r in read(live / 'excluded.json')}
    reviews = {identity(r['name'], r['plan']): r['decision']
               for s in generation['inventoryScopes'] for r in s.get('fidelityReviews', [])}
    aliases = {identity(r['description']['name'], r['plan']): r['previous']
               for s in generation['inventoryScopes'] for r in s.get('aliasReviews', []) if r['confirmed']}
    disputed = {identity(r['description']['name'], r['plan']): r['previous']
                for s in generation['inventoryScopes'] for r in s.get('aliasReviews', []) if r.get('disputed')}
    cue_reviews = read(live / 'cue-reviews.json') if folder == DEST else {}
    if folder == DEST and set(cue_reviews) != set(held) | set(audit):
        raise ValueError('Missing cue review')
    if folder == DEST:
        reviewed = read(live / 'reviewed.json')['exerciseDefinitions']
        if len(reviewed) != len(cue_reviews) or {r['id'] for r in reviewed} != set(cue_reviews):
            raise ValueError('Reviewed definitions differ from cue receipts')
        for row in reviewed:
            key = row['id']
            if not _matching_review(row['planningProfile'], generation['physicalPlans'][key], cue_reviews[key]):
                raise ValueError(f'Cue decision and retained text disagree for {key}')
    accepted = {identity(r['candidate']['name'], r['plan'])
                for s in generation['inventoryScopes'] for r in s.get('renderedPlans', [])}
    links = {identity(r['candidate']['name'], r['plan']): k for k, r in generation['physicalPlans'].items()}
    if len(links) != len(generation['physicalPlans']) or not links.keys() <= accepted:
        raise ValueError('Ambiguous plan binding')
    if set(links.values()) != set(held) | set(audit) | excluded:
        raise ValueError('Unaccounted emitted definitions')
    matches = {identity(r['name'], r['plan']): r['previous']['name']
               for r in generation.get('normalizedMatches', [])}
    if set(matches) & links.keys() or not set(matches) <= accepted:
        raise ValueError('Normalized hold is not bound to a filtered candidate')
    results = {}
    for r in records(generation):
        name = r['description']['name']
        key = identity(name, r['plan'])
        identifier = links.get(key)
        reason = []
        if r['status'] != 'PASS':
            stage = 'Reconstruction ' + r['status']
            evidence = r.get('supportEvidence', r)
            evidence = evidence.get('projection', evidence)
            reason = list(dict.fromkeys(evidence.get('errors', []) + evidence.get('secondErrors', [])
                                        + r.get('physicalConflicts', [])))
        elif key in disputed:
            if key in accepted:
                raise ValueError('Disputed alias reached emission')
            stage, reason = 'Alias REVIEW', [disputed[key]]
        elif key in aliases:
            if key in accepted:
                raise ValueError('Confirmed alias reached emission')
            stage, reason = 'Already represented', [aliases[key]]
        elif key not in accepted:
            stage = 'Before emission'
            if key in reviews:
                reason = [reviews[key]]
        elif key in matches:
            stage, reason = 'Equivalent physical plan', [matches[key]]
        elif not identifier:
            stage = 'Filtered or discarded'
        elif identifier in excluded:
            stage = 'Excluded'
        elif identifier in held:
            stage = 'Planning hold'
            reason = [cue_reviews.get(identifier, {}).get(k, k) for k in held[identifier]]
        else:
            stage, reason = 'Audit ' + audit[identifier]['status'], audit[identifier]['reasons']
        if key in results:
            raise ValueError('Duplicate plan identity')
        results[key] = dict(stage=stage, id=identifier, reasons=reason)
    return generation, results


def compare():
    old, before = outcomes(BASE)
    new, after = outcomes(DEST)
    if read(BASE / 'live/run.json') != read(DEST / 'live/run.json'):
        raise ValueError('Model, request or inventory changed')
    if len(before) != 31 or before.keys() != after.keys():
        raise ValueError('Candidate set changed')
    paired = []
    for a, b, label in zip(records(old), records(new), read(BASE / 'labels.json'), strict=True):
        if (a != b or any(a[k] != label[k] for k in ('description', 'plan'))):
            raise ValueError(f"Original candidate or reconstruction changed at {label['n']}")
        key = identity(label['description']['name'], label['plan'])
        paired.append(dict(**label, before=before[key], after=after[key]))
    save(DEST / 'results.json', paired)
    lines = ['# Downstream review replay', '',
             'All 31 descriptions, plans, blind readings and reconstruction decisions match the original run. '
             'Only the review pipeline and its downstream outputs were regenerated. A pass here is an audit result, '
             'not approval for publication. Independent labels are model-assisted.', '',
             'Downstream model responses can vary with batch composition. The separate '
             '[frozen execution replay](../checked/execution-gate.json) isolates the stationary hold correction '
             'using [unchanged model evidence](../checked/live/execution.json).', '',
             '## Previously withheld valid novel cases', '']
    focus = [r for r in paired if r['novel'] and r['verdict'] == 'valid'
             and r['before']['stage'] in ('Planning hold', 'Before emission')]
    if len(focus) != 6:
        raise ValueError('Expected six previously withheld valid novel descriptions')
    for row in focus:
        lines.append(f"- {row['n']}. {row['description']['name']} — {row['before']['stage']} → {row['after']['stage']}")
    lines += ['', '## All candidates', '',
              '| Case | Description | Blind label | Novel | Before | After | New reasons |',
              '|---|---|---|---|---|---|---|']
    for row in paired:
        reason = ' · '.join(map(str, row['after']['reasons'])).replace('|', '/').replace('\n', ' ')
        lines.append(f"| {row['n']} | {row['description']['name']} | {row['verdict']} | {row['novel']} "
                     f"| {row['before']['stage']} | {row['after']['stage']} | {reason or '—'} |")
    lines += ['', '## Regression checks', '']
    for title, matches in [
            ('Previously passing cases now withheld', [r for r in paired if r['before']['stage'] == 'Audit PASS'
                                                        and r['after']['stage'] != 'Audit PASS']),
            ('Passing cases with problem or uncertain labels', [r for r in paired if r['after']['stage'] == 'Audit PASS'
                                                                and r['verdict'] != 'valid'])]:
        lines.append('- ' + title + ' — ' + (', '.join(str(r['n']) for r in matches) or 'none'))
    lines += ['', '[Cue verdicts](live/cue-reviews.json) · [Scope receipts](live/generation.json) · '
              '[Paired results](results.json) · [Execution audit](live/execution.json)']
    (DEST / 'report.md').write_text('\n'.join(lines) + '\n')
    print('Six previously withheld cases', Counter(r['after']['stage'] for r in focus))
    print('All descriptions', Counter(r['after']['stage'] for r in paired))


def main(live):
    verify_manifest(BASE / 'evidence.sha256', BASE)
    if live:
        cache = DEST / 'cache'
        cache.mkdir(mode=0o700, parents=True, exist_ok=True)
        if not OLD_CACHE.is_dir():
            raise ValueError('Original API cache required for paired replay')
        for path in OLD_CACHE.iterdir():
            if path.is_file() and len(path.name) == 64 and not (cache / path.name).exists():
                copyfile(path, cache / path.name)
        generate_sample(kinematics=True, downstream=DEST)
    compare()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live', action='store_true', help='Capture changed messages and verify the paired replay')
    main(parser.parse_args().live)
