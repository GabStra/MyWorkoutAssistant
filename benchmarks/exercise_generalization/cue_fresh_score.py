"""Audit the isolated cue sample offline, using independent labels for every description."""
import argparse
from collections import Counter
import json
from pathlib import Path

from benchmark import decisions, read, save
from downstream_replay import identity, outcomes, records
from plan_generate import blind_records, cue_folder, cue_inputs, digest, discovery_history
from exercise_library_generator_pkg.planning_profiles import _matching_review
from exercise_library_generator_pkg.plan_cues import compile_cues
from exercise_library_generator_pkg.structured_discovery import assess_kinematics, resources


def attach_labels(blind, answers):
    if len(answers) != len(blind):
        raise ValueError('Expected one independent review per description')
    labels = []
    for case, answer in zip(blind, sorted(answers, key=lambda a: a['n']), strict=True):
        if (case['n'] != answer['n'] or answer['verdict'] not in ('problem', 'valid', 'verify')
                or type(answer['novel']) is not bool
                or any(not isinstance(answer[k], str) or not answer[k].strip() for k in ('reason', 'noveltyReason'))
                or any(k in answer and answer[k] != value for k, value in case.items())):
            raise ValueError(f"Incorrect review for case {case['n']}")
        labels.append(dict(case, **{k: answer[k] for k in ('verdict', 'novel', 'reason', 'noveltyReason')}))
    return labels


def verify_reconstruction(record, transfer=False, phases=False, *, joint_model=False, orientation_model=False):
    confirmations = iter(record.get('confirmations', []))
    current = record
    def replay(messages):
        nonlocal current
        payload = json.loads(messages[-1]['content'])
        if 'independent' in payload.get('slots', {}):
            current = next(confirmations)
            return json.dumps(dict(independent=current['observed']))
        if 'independent' in payload.get('setups', {}):
            return json.dumps(dict(independent=current['baseReading']))
        field = 'baseReading' if 'setups' in payload else 'second'
        return json.dumps(dict(slot=record[field]))
    entry = {k: record[k] for k in ('description', 'plan', 'rigid')}
    assess = assess_kinematics
    if transfer or phases:
        from exercise_library_generator_pkg.structured_discovery import assess_transfer
        entry['primaryType'] = record['primaryType']
        assess = assess_transfer
    if phases:
        from exercise_library_generator_pkg.structured_discovery import assess_phases
        from functools import partial
        assess = partial(assess_phases, joint_model=joint_model, orientation_model=orientation_model,
                         evidence_review='confirmations' in record)
    check = assess(replay, {'slot': entry}, {'slot': record['observed']})['slot']
    if json.loads(json.dumps(check)) != {k: record[k] for k in check}:
        raise ValueError('Reconstruction replay differs')


def verify_cues(generation, gear, *, archived=False, orientation=False, singular=False):
    # Historical wording belongs to the original compiler receipt. New runs also
    # require a byte-for-byte regeneration using the current production code.
    from workout_generator_pkg.exercise_naming import definition_name
    compiled = {}
    for scope in generation['inventoryScopes']:
        allowed = {r['id'] for r in gear['equipments'] if r['id'] in scope['scope']}
        if not allowed and 'equipmentId must be null' not in scope['scope']:
            raise ValueError('Unrecognized primary equipment')
        primary, supports = resources(gear, allowed)
        for entry in scope.get('compiledPlans', []):
            key = digest([primary and primary['id'], entry['plan'], entry['name']])
            if not archived and entry['cues'] != compile_cues(entry['plan'], primary, supports, orientation=orientation, singular=singular):
                raise ValueError('Cue generation differs from recorded compilation')
            compiled[key] = entry['cues']
            if isinstance(entry['name'], str):
                normalized = digest([primary and primary['id'], entry['plan'], definition_name(entry['name'])])
                if compiled.setdefault(normalized, entry['cues']) != entry['cues']:
                    raise ValueError('Ambiguous normalized cue identity')
        for record in scope.get('reconstructions', []):
            cues = compiled[digest([primary and primary['id'], record['plan'], record['description']['name']])]
            if cues != {k: v for k, v in record['description'].items() if k != 'name'}:
                raise ValueError('Plan and reconstructed cues disagree')
    for item in generation.get('physicalPlans', {}).values():
        key = item['candidate'].get('equipmentId')
        cues = compiled[digest([key, item['plan'], item['candidate']['name']])]
        if any(item['cues'][k] != v for k, v in cues.items()):
            raise ValueError('Emitted cues changed')


def score(paths, transfer=False, novelty=False, expanded=False, phases=False, contrast=False, delta=False, bearing=False, orientation=False, evidence=False, isolated=False, normalized=False, recovery=False, solver=False, targeted=False):
    solver = solver or targeted
    recovery = recovery or solver
    normalized = normalized or recovery
    isolated = isolated or normalized
    evidence = evidence or isolated
    orientation = orientation or evidence
    bearing = bearing or orientation
    delta = delta or bearing
    contrast = contrast or delta
    phases = phases or contrast
    expanded = expanded or phases
    novelty = novelty or expanded
    transfer = transfer or novelty
    folder = cue_folder(transfer, novelty, expanded, phases, contrast, delta, bearing, orientation, evidence, isolated, normalized, recovery, solver, targeted)
    live = folder / 'live'
    generation, stages = outcomes(folder)
    base, previous, gear, _ = cue_inputs(transfer, novelty, expanded, phases, contrast, delta, bearing, orientation, evidence, isolated, normalized, recovery, solver, targeted)
    if solver and read(live / 'run.json').get('baseDigest') != digest(base):
        raise ValueError('Active definitions changed')
    if novelty:
        history = discovery_history(gear, expanded=expanded, phases=phases, contrast=contrast, delta=delta, bearing=bearing, orientation=orientation, evidence=evidence, isolated=isolated, normalized=normalized, recovery=recovery, solver=solver, targeted=targeted)
        if (digest(history) != read(live / 'run.json')['historyDigest']
                or list(history) != read(live / 'discovery-history.json')):
            raise ValueError('Historical plans changed')
    source = read(live / 'source.json')
    if (len(generation['inventoryScopes']) != 7 or read(live / 'run.json')['inputDigest'] != digest([previous, gear])
            or any(source[k] != v for k, v in gear.items())
            or read(folder / 'history.json') != sorted({r['name'] for r in previous})):
        raise ValueError('Input history or equipment changed')
    decisions(source['exerciseDefinitions'], read(live / 'mechanics.json'))
    verify_cues(generation, gear, archived=not transfer, orientation=orientation, singular=evidence)
    blind = blind_records(generation, gear)
    if read(folder / 'blind.json') != blind:
        raise ValueError('Blind descriptions changed')
    labels_path = folder / 'labels.json'
    if delta and not paths:
        paths = [folder / 'answers.json']
    answers = [r for p in paths for r in read(p)] if paths else (read(labels_path) if blind else [])
    labels = attach_labels(blind, answers)
    if labels_path.exists() and read(labels_path) != labels:
        raise ValueError('Previously scored labels changed')
    receipts = read(live / 'cue-reviews.json')
    reviewed = read(live / 'reviewed.json')['exerciseDefinitions']
    if (len(receipts) != len(reviewed) or set(receipts) != {r['id'] for r in reviewed}
            or set(receipts) != {r['id'] for r in source['exerciseDefinitions'] + read(live / 'held.json')}):
        raise ValueError('Incomplete cue decisions')
    for row in reviewed:
        key = row['id']
        if not _matching_review(row['planningProfile'], generation['physicalPlans'][key], receipts[key]):
            raise ValueError(f'Cue decision and retained text disagree for {key}')
    results = []
    for record, label in zip(records(generation), labels, strict=True):
        verify_reconstruction(record, transfer=transfer, phases=phases, joint_model=bearing, orientation_model=orientation)
        result = stages[identity(label['description']['name'], label['plan'])]
        if result['stage'] == 'Planning hold':
            result['reasons'] = [receipts[result['id']].get(reason, reason) for reason in result['reasons']]
        results.append(dict(label, reconstruction=record['status'], **result))
    save(labels_path, labels)
    save(folder / 'results.json', results)
    if normalized:
        # Keep downstream result files restricted to reconstructed candidates,
        # but show the complete blind sample even when the screen holds all.
        from plan_generate import screen_key, screened_records
        screened = read(folder / 'screen-results.json')
        if Counter(map(screen_key, screened)) != Counter(map(screen_key, screened_records(generation, gear))):
            raise ValueError('Screen labels do not match production candidates')
        downstream = {screen_key(r): r for r in results}
        results = [dict(row, **dict(stage='Novelty hold', reconstruction=None,
                                     reasons=[row.get('closest') or 'No confirmed distinction']))
                   if row['held'] else dict(downstream[screen_key(row)], n=row['n']) for row in screened]
    title = '# Fresh load transfer and naming check' if transfer else '# Fresh physical plan cues'
    if novelty:
        title = '# Fresh mechanical novelty check'
    if expanded:
        title = '# Fresh generation with expanded mechanics'
    if phases:
        title = '# Fresh generation with phase-by-phase kinematics'
    if contrast:
        title = '# Novelty-first generation'
    if delta:
        title = '# Novelty assessment with structured plan comparisons'
    if bearing:
        title = '# Fresh generation with joint, support and linked-action checks'
    if orientation:
        title = '# Fresh generation with orientation and support checks'
    if evidence:
        title = '# Fresh generation with physical evidence review'
    if isolated:
        title = '# Fresh generation with isolated reviews'
    if normalized:
        title = '# Fresh generation with normalized task comparisons'
    if recovery:
        title = '# Fresh generation with reconsideration of novelty holds'
    if solver:
        title = '# Fresh generation with solver-based legacy geometry'
    if targeted:
        title = '# Fresh generation targeting rotation, anti-rotation and loaded carries'
        if not results and not any(s['selected'] for scope in generation['inventoryScopes'] for s in scope['selections']):
            coverage = [c for scope in generation['inventoryScopes'] for c in scope['mechanicalCoverage']]
            offered = Counter(p['pattern'] for c in coverage for p in c.get('offeredPlans', {}).values())
            lines = [title, '', f"The selector returned no new exercises across seven equipment scopes after "
                     f"excluding {len(read(folder / 'history.json'))} prior names. No candidates reached "
                     "reconstruction or the final audit. The active library was unchanged.", '',
                     '| Target pattern | Existing matches | Offered | Selected |', '|---|---|---:|---:|']
            for pattern in ('rotation', 'anti_rotation', 'carry'):
                names = [r['name'] for c in coverage for r in c['covered'] if r['plan']['pattern'] == pattern]
                lines.append(f"| {pattern} | {', '.join(names) or '—'} | {offered[pattern]} | 0 |")
            lines += ['', 'The selector returned no reasons. The available options may still warrant separate review.',
                      '', '[Coverage](../coverage.md) · [Plan inputs](../plans-blind.json) · [Generation](live/generation.json)']
            (folder / 'report.md').write_text('\n'.join(lines) + '\n')
            return
    lines = [title, '',
             f"Seven equipment scopes, {len(read(folder / 'history.json'))} prior names excluded, "
             f"{len(blind)} reconstructed descriptions and {len(reviewed)} planning review{'s' if len(reviewed) != 1 else ''}. "
             "All descriptions were classified before revealing validator outcomes. "
             "Novelty judgments use the available historical names. This sample uses a new selection and "
             "cannot establish a paired improvement over earlier generations.", '',
             '| Blind assessment | Total | Passed reconstruction | Passed final audit | Novel audit passes |',
             '|---|---:|---:|---:|---:|']
    if normalized:
        lines[3:3] = ['', f'The table includes all {len(results)} [screened descriptions](screen-results.json). '
                        f'{sum(r["stage"] == "Novelty hold" for r in results)} were held before reconstruction.']
    for label in ('valid', 'problem', 'verify'):
        sample = [r for r in results if r['verdict'] == label]
        passed = [r for r in sample if r['stage'] == 'Audit PASS']
        lines.append(f"| {label} | {len(sample)} | {sum(r['reconstruction'] == 'PASS' for r in sample)} "
                     f"| {len(passed)} | {sum(r['novel'] for r in passed)} |")
    lines += ['', '| Case | Name | Blind assessment | Novel | Outcome | Reason |', '|---|---|---|---|---|---|']
    for r in results:
        note = ' · '.join(r['reasons']).replace('|', '/').replace('\n', ' ')
        lines.append(f"| {r['n']} | {r['description']['name']} | {r['verdict']} | {r['novel']} "
                     f"| {r['stage']} | {note or '—'} |")
    lines += ['', 'The independent assessments are model-assisted. An audit pass does not establish safety. '
              'The active library was unchanged.', '',
              '[Reviews](labels.json) · [Cue decisions](live/cue-reviews.json) · [Stages](live/stages.json) · '
              '[Generation evidence](live/generation.json) · [Full results](results.json)']
    (folder / 'report.md').write_text('\n'.join(lines) + '\n')
    print(Counter(r['stage'] for r in results))
    print(Counter((r['verdict'], r['novel']) for r in results if r['stage'] == 'Audit PASS'))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--labels', nargs='+', type=Path, help='JSON arrays of independent judgments keyed by n')
    parser.add_argument('--transfer', action='store_true', help='Score the isolated transfer sample')
    parser.add_argument('--novelty', action='store_true', help='Score the isolated mechanical novelty sample')
    parser.add_argument('--expanded', action='store_true', help='Score the isolated expanded mechanics sample')
    parser.add_argument('--phases', action='store_true', help='Score the isolated phase kinematics sample')
    parser.add_argument('--contrast', action='store_true')
    parser.add_argument('--delta', action='store_true')
    parser.add_argument('--bearing', action='store_true')
    parser.add_argument('--orientation', action='store_true')
    parser.add_argument('--evidence', action='store_true')
    parser.add_argument('--isolated', action='store_true')
    parser.add_argument('--normalized', action='store_true')
    parser.add_argument('--recovery', action='store_true')
    parser.add_argument('--solver', action='store_true')
    parser.add_argument('--families', action='store_true')
    args = parser.parse_args()
    score(args.labels, args.transfer, args.novelty, args.expanded, args.phases, args.contrast, args.delta, args.bearing, args.orientation, args.evidence, args.isolated, args.normalized, args.recovery, args.solver, args.families)
