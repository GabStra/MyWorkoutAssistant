"""Score independent judgments on every fresh description before selection."""
import json
import sys
from collections import Counter

from benchmark import OUT, decisions, read, save
from plan_generate import digest, fresh_inputs
from exercise_library_generator_pkg.structured_discovery import assess_reconstructions


def main(constraints=False, kinematics=False):
    folder = OUT / ('structured/constraints' if constraints else 'structured/fresh')
    assess = assess_reconstructions
    if kinematics:
        from exercise_library_generator_pkg.structured_discovery import assess_kinematics, assess_physics
        assess = assess_kinematics
        folder = OUT / 'structured/kinematics'
    live = folder / 'live'
    report = read(live / 'generation.json')
    scopes = report['inventoryScopes']
    _, previous, gear, _ = fresh_inputs(constraints, kinematics)
    run = read(live / 'run.json')
    if run['inputDigest'] != digest([previous, gear]) or len(scopes) != 7:
        raise ValueError('Inputs changed')
    records = [r for s in scopes for r in s.get('reconstructions', [])]
    labels_path = folder / 'labels.json'
    labels = read(labels_path) if records or labels_path.exists() else []
    results = []
    for i, (record, label) in enumerate(zip(records, labels, strict=True), 1):
        if (label['n'] != i or label['description'] != record['description']
                or label['plan'] != record['plan'] or label['verdict'] not in ('problem', 'valid', 'verify')
                or type(label['novel']) is not bool):
            raise ValueError('Unmatched label')
        def replay(messages):
            return json.dumps(dict(slot=record['second']))
        entry = dict(plan=record['plan'], description=record['description'])
        if kinematics:
            entry['rigid'] = record['rigid']
        decision = assess(replay, {'slot': entry}, {'slot': record['observed']})['slot']
        if json.loads(json.dumps(decision)) != {k: record[k] for k in decision}:
            raise ValueError('Replay mismatch')
        before = ('Withheld' if decision['errors'] else 'PASS')
        if kinematics:
            before = assess_physics(replay, {'slot': entry}, {'slot': record['observed']})['slot']['status']
        results.append(dict(**label, before=before,
                            after=decision['status']))
    stages = read(live / 'stages.json')
    source = read(live / 'source.json')
    rows = source['exerciseDefinitions']
    if digest(source) != stages['sourceDigest'] or any(source[k] != v for k, v in gear.items()):
        raise ValueError('Frozen definitions or equipment changed')
    mechanics = decisions(rows, read(live / 'mechanics.json'))
    audit = decisions(rows, read(live / 'execution.json'))
    if (len(rows) != stages['audited'] or len(mechanics) != stages['mechanics']
            or (rows and not stages['replayVerified'])):
        raise ValueError('Incomplete downstream audit')
    detailed = constraints or kinematics
    proposals = sum(s.get('proposedPlans', 0) for s in scopes)
    counts = (f"{sum(s.get('enumeratedPlans', 0) for s in scopes)} enumerated options, "
              f"{sum(x['offered'] for s in scopes for x in s.get('selections', []))} offered, "
              f"{proposals} model selections, " if detailed else f"{proposals} proposals, ")
    title = '# Constraint-driven generation' if constraints else '# Fresh structured generation'
    lines = ['# Kinematic constraints' if kinematics else title, '',
             f"Seven scopes, {len(set(r['name'] for r in previous))} distinct excluded names. "
             f"{counts}"
             f"{sum(s.get('validatedPlans', 0) for s in scopes)} validated plans, "
             f"{len(results)} reconstructed descriptions, {stages['inventoryDrafts']} inventory drafts "
             f"and {len(rows)} downstream audits.", '',
             'Both REVIEW and REJECT withhold a description. PASS still requires fidelity, equipment, '
             'duplicate and planning checks. The two columns use identical first readings. '
             'Quality and novelty were assessed separately by model reviewers blinded to outcomes.', '',
             '| Description | Novel | Blind assessment | First reading | With recheck | Independent reason |',
             '|---|---|---|---|---|---|']
    if kinematics:
        lines[-2] = '| Description | Novel | Blind assessment | Shared frame | With kinematic checks | Independent reason |'
    for r in results:
        lines.append(f"| {r['description']['name']} | {r['novel']} | {r['verdict']} | {r['before']} | {r['after']} | {r['reason']} |")
    lines += ['', '## Selection', '']
    for verdict in ('problem', 'valid', 'verify'):
        sample = [r for r in results if r['verdict'] == verdict]
        before = sum(r['before'] == 'PASS' for r in sample)
        after = sum(r['after'] == 'PASS' for r in sample)
        novel = sum(r['novel'] for r in sample)
        lines.append(f'- {verdict} — {len(sample)} descriptions, {novel} novel. '
                     f'{before} passed initially and {after} passed with rechecking.')
    if detailed:
        lines += ['', '## Generation stages', '',
                  '| Scope | Options | Selections | Validated | Reconstructed | Passed reconstruction | Rendered |',
                  '|---|---:|---:|---:|---:|---:|---:|']
        for scope in scopes:
            name = scope['scope'].split(' with exact')[0]
            tests = scope.get('reconstructions', [])
            lines.append(f"| {name} | {scope.get('enumeratedPlans', 0)} | {scope.get('proposedPlans', 0)} "
                         f"| {scope.get('validatedPlans', 0)} | {len(tests)} "
                         f"| {sum(r['status'] == 'PASS' for r in tests)} | {len(scope.get('renderedPlans', []))} |")
        lines += ['', f"{stages['inventoryDrafts']} inventory drafts, {stages['emitted']} emitted, "
                  f"{stages['excluded']} excluded by the novelty filter, {stages['eligible']} eligible, "
                  f"{stages['planned']} planned, {stages['mechanics']} screened, {stages['audited']} audited."]
        for row in read(live / 'held.json'):
            lines.append(f"- Withheld during planning — {row['name']} " + ' · '.join(row['reasons']))
    lines += ['', '## After reconstruction', '']
    for scope in scopes:
        accepted = {r['candidate']['name'] for r in scope.get('renderedPlans', [])}
        for record in scope.get('reconstructions', []):
            name = record['description']['name']
            if record['status'] == 'PASS' and name not in accepted:
                lines.append(f'- Withheld after reconstruction — {name}')
        for reason in scope['rejected']:
            if reason.startswith('Fidelity check'):
                lines.append('  - ' + reason)
    for match in report['update']['matched']:
        lines.append('- Already present — ' + match['name'])
    for match in report['update']['needsReview']:
        lines.append('- Original retained for review — ' + match['name'] + '. ' + ' '.join(match['reasons']))
    coverage = ('Scopes with no reconstructed descriptions provide no evidence about recheck accuracy. '
                if detailed else 'Only barbell and dumbbell descriptions reached reconstruction. The other scopes '
                'contribute no evidence about recheck accuracy. ')
    lines += ['', coverage + 'No changes were made to the library.', '', '## Downstream audit', '']
    for row, check in zip(rows, audit, strict=True):
        if row['id'] != check['id']:
            raise ValueError('Audit mismatch')
        notes = list(check['reasons'])
        if detailed:
            plan = report['physicalPlans'][row['id']]
            label, = [r for r in results if r['plan'] == plan['plan']
                      and r['description']['name'] == plan['candidate']['name']]
            notes.extend([f"Blind review — {label['verdict']}",
                          'Novel' if label['novel'] else 'Repeat', label['noveltyReason']])
        lines.append(f"- {row['name']} — {check['status']} " + ' · '.join(notes))
    if not rows:
        lines.append('No definitions reached downstream audit.')
    if detailed:
        lines += ['', '## Scope of the test', '',
                  'This run tests generalization on a new sample. The equipment is unchanged. '
                  'The earlier run supplied its own plans, so the two samples are not paired. '
                  'The blind labels are model-assisted assessments. A mechanical contract check '
                  'cannot establish that a movement is safe or its cues accurate.']
        lines += ['', '[Option checks](space-checks.json) · [Final plan checks](plan-mutations.md)']
    lines += ['', '[Independent reviews](labels.json) · [Generation receipts](live/generation.json) · [Stages](live/stages.json)']
    save(folder / 'results.json', results)
    (folder / 'report.md').write_text('\n'.join(lines) + '\n')
    print(Counter((r['verdict'], r['before'], r['after']) for r in results))


if __name__ == '__main__':
    main('--constraints' in sys.argv, '--kinematics' in sys.argv)
