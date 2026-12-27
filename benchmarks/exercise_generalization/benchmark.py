"""Offline baseline scoring. Inputs are joined by identity, never exercise name alone."""
from collections import Counter
import hashlib
import importlib.util
import json
from pathlib import Path
import sys

from families import family
from synthetic import HISTORY, OUT, cases, generate, render

spec = importlib.util.spec_from_file_location('regression', HISTORY / 'score.py')
regression = importlib.util.module_from_spec(spec)
spec.loader.exec_module(regression)
read = generate.read
ROOT = Path(__file__).resolve().parents[2]


def save(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + '\n')


def combo(row):
    return (row.get('equipmentId'), *sorted(row.get('requiredAccessoryEquipmentIds', [])))


def exposure():
    _, historical, gear, _ = generate.inputs()
    for path in ['../../../fresh', '../../unseen', '../new', 'live']:
        historical.extend(read(HISTORY / path / 'inventory-drafts.json'))
    groups = {family(r) for r in historical} - {None}
    combos = {combo(r) for r in historical}
    return historical, gear, groups, combos


def decisions(rows, results):
    keys = [r['id'] for r in rows]
    if len(set(keys)) != len(keys) or keys != [r['id'] for r in results]:
        raise ValueError('Missing, duplicate or reordered decisions')
    for result in results:
        if result['status'] not in ('PASS', 'REVIEW', 'REJECT') or not isinstance(result['reasons'], list):
            raise ValueError('Malformed result')
        if bool(result['reasons']) != (result['status'] != 'PASS'):
            raise ValueError('Decision and reasons disagree')
    return results


def record(key, group, label, decision, **metadata):
    return dict(key=key, group=group, name=label['name'], verdict=label['verdict'],
                expected=label['reason'], actual=decision['reasons'], status=decision['status'], **metadata)


def history():
    for index, (_, path, triples) in enumerate(regression.datasets(HISTORY)):
        group = 'Library' if not index else f'Generation {index}'
        for label, _, decision in triples:
            yield record(path + '#' + str(label['n']), group, label, decision)


def synthetic(gear, groups, combos, results=OUT):
    fixtures = cases()
    for arm in ('control', 'mutation'):
        rows, items = render(fixtures, arm, gear)
        source = read(OUT / arm / 'source.json')
        if source['exerciseDefinitions'] != rows or source['items'] != items:
            raise ValueError('Changed synthetic input')
        audits = decisions(rows, read(results / arm / 'execution.json'))
        for case, row, audit in zip(fixtures, rows, audits, strict=True):
            group = case['principle']
            if group == 'family_transfer' and (not family(row) or family(row) in groups):
                raise ValueError('Family exposure: ' + row['name'])
            if group == 'equipment_transfer' and (combo(row) in combos or family(row) not in groups):
                raise ValueError('Equipment transfer is not isolated: ' + row['name'])
            label = dict(name=row['name'], verdict='valid' if arm == 'control' else 'problem',
                         reason='Unmodified control' if arm == 'control' else case['reason'])
            yield record(arm + '/' + case['key'], group, label, audit, family=family(row),
                         pair=case['key'], arm=arm)


def fresh(historical, gear, groups, combos, results=OUT):
    folder = OUT / 'live'
    source = read(folder / 'source.json')
    if any(source[k] != v for k, v in gear.items()):
        raise ValueError('Equipment drift')
    drafts, novelty = (read(folder / f'{p}.json') for p in ('inventory-drafts', 'novelty'))
    if [r['name'] for r in drafts] != [r['name'] for r in novelty] or any(
            type(r['keep']) is not bool for r in novelty):
        raise ValueError('Novelty screen incomplete')
    retained = {r['name'] for r in novelty if r['keep']}
    rows = source['exerciseDefinitions']
    if {r['id'] for r in historical} & {r['id'] for r in rows}:
        raise ValueError('Historical identity reuse')
    labels = read(folder / 'blind-reviews.json')
    audits = decisions(rows, read(results / 'live/execution.json'))
    for i, (row, label, audit) in enumerate(zip(rows, labels, audits, strict=True), 1):
        if (label['n'] != i or label['id'] != row['id'] or label['name'] != row['name']
                or label['verdict'] not in ('problem', 'valid', 'verify') or not label['reason'].strip()):
            raise ValueError('Mismatched assessment')
        group = family(row)
        yield record(f'live/{i}', 'Fresh', label, audit, retained=row['name'] in retained,
                     family=group, newFamily=bool(group and group not in groups), newGear=combo(row) not in combos)


def flagged(row):
    return row['status'] != 'PASS'


def detected(row):
    return row['verdict'] == 'problem' and flagged(row)


def tasks(rows):
    return [{k: row[k] for k in ('key', 'name', 'expected', 'actual')} for row in rows if detected(row)]


def grade(rows, judgments):
    requests = tasks(rows)
    if [r['key'] for r in requests] != [g['key'] for g in judgments]:
        raise ValueError('Explanation grades incomplete or reordered')
    by_key = {g['key']: g for g in judgments}
    if len(by_key) != len(judgments):
        raise ValueError('Duplicate grade')
    for row in rows:
        if detected(row):
            judgment = by_key[row['key']]
            if type(judgment['match']) is not bool or not judgment['note'].strip():
                raise ValueError('Invalid grade')
            row.update(match=judgment['match'], note=judgment['note'])


def metrics(rows):
    counts = Counter(r['verdict'] for r in rows)
    hit = sum(map(detected, rows))
    correct = sum(r['match'] for r in rows if detected(r))
    return dict(n=len(rows), detection=(hit, counts['problem']),
                falseAlarms=(sum(flagged(r) and r['verdict'] == 'valid' for r in rows), counts['valid']),
                explanations=(correct, hit), explainedDetection=(correct, counts['problem']),
                uncertain=(sum(flagged(r) and r['verdict'] == 'verify' for r in rows), counts['verify']),
                review=(sum(r['status'] == 'REVIEW' for r in rows), len(rows)))


def paired(rows):
    controls = {r['pair']: r for r in rows if r['arm'] == 'control'}
    changes = {r['pair']: r for r in rows if r['arm'] == 'mutation'}
    if controls.keys() != changes.keys() or len(rows) != len(controls)*2:
        raise ValueError('Broken pairs')
    flips = [k for k in controls if not flagged(controls[k]) and flagged(changes[k])]
    return dict(total=len(controls), flips=len(flips), explained=sum(changes[k]['match'] for k in flips))


def ratio(pair):
    num, den = pair
    return f'{num}/{den} ({num/den:.1%})' if den else '—'


def sections(historical, trials, live):
    yield 'Saved sets combined', historical
    for group in dict.fromkeys(r['group'] for r in historical):
        yield group, [r for r in historical if r['group'] == group]
    yield 'Fresh, novel only', [r for r in live if r['retained']]
    yield 'Fresh, repeated variants', [r for r in live if not r['retained']]
    yield 'All paired tests', trials
    for group in dict.fromkeys(r['group'] for r in trials):
        yield group.replace('_', ' ').capitalize(), [r for r in trials if r['group'] == group]


def report(historical, trials, live, folder):
    summaries = {}
    lines = ['# Exercise validator generalization benchmark', '',
             'The first six sets are frozen historical reference scores. Prospective results follow separately.', '',
             'REVIEW and REJECT both count as flags. Detection includes flags for the wrong reason. '
             'Explanation accuracy requires at least one reason identifying the independently labeled defect. '
             'Problems explained requires both. Uncertain examples are excluded from both class rates. '
             'A dash means no eligible examples.', '',
             '| Set | N | Problems flagged | Valid flagged | Right reason among hits | Problems explained | Uncertain flagged | REVIEW rate |',
             '|---|---:|---:|---:|---:|---:|---:|---:|']
    for name, rows in sections(historical, trials, live):
        m = summaries[name] = metrics(rows)
        rates = [ratio(v) for k,v in m.items() if k != 'n']
        lines.append(f"| {name} | {len(rows)} | " + ' | '.join(rates) + ' |')
    lines += ['', '## One-change tests', '',
              'A flip requires a passing control and a flagged mutation. An explained flip also identifies the intended change.',
              '', '| Test | Flips | Explained flips |', '|---|---:|---:|']
    for name, rows in sections(historical, trials, live):
        if rows and 'pair' in rows[0]:
            p = summaries[name]['paired'] = paired(rows)
            lines.append(f"| {name} | {p['flips']}/{p['total']} | {p['explained']}/{p['total']} |")
    lines += ['', '## Coverage and limitations', '',
              'Exposure includes the original library and all five preceding draft inventories, including rejects. '
              'A new combination requires a previously unseen primary implement and accessory set as a tuple. '
              'Unknown movement families never qualify as novel. Family transfer also introduces unweighted, gear-free setups. '
              'The equipment challenge keeps the family familiar. Both are designed stress tests, not prevalence estimates.',
              '', f"Among the {len(live)} fresh definitions, {sum(r['newFamily'] for r in live)} used an unseen family, "
              f"{sum(r['newGear'] for r in live)} used a new equipment combination and "
              f"{sum(not r['family'] for r in live)} had no assigned family. Novelty also checks meaning and aliases.",
              '', 'Targets are 95% detection, at most 3% false alarms and 90% explanation accuracy. '
              'These small samples cannot certify those rates. Labels and explanation grades are model-assisted. '
              'The saved sets were available during development. Do not fit rules to these test cases and then claim independent validation.',
              '', '## Pair details', '', '| Principle | Control | Control result | Mutant | Exact reason | Intended change | Actual reasons |',
              '|---|---|---|---|---|---|---|']
    def line(*cells):
        lines.append('| ' + ' | '.join(str(x).replace('|', '/').replace('\n', ' ') for x in cells) + ' |')
    controls = {r['pair']: r for r in trials if r['arm'] == 'control'}
    for r in trials:
        if r['arm'] == 'mutation':
            ctrl = controls[r['pair']]
            line(r['group'], r['name'], ctrl['status'], r['status'], r.get('match', '—'),
                 r['expected'], ' · '.join(r['actual']) or '—')
    lines += ['', '## Novel live definitions', '', '| Exercise | Label | Decision | Independent finding | Validator reasons |',
              '|---|---|---|---|---|']
    for r in live:
        if r['retained']:
            line(r['name'], r['verdict'], r['status'], r['expected'], ' · '.join(r['actual']) or '—')
    save(folder / 'metrics.json', summaries)
    save(folder / 'decisions.json', historical + trials + live)
    (folder / 'report.md').write_text('\n'.join(lines) + '\n')


def verify_manifest(path, root):
    for line in path.read_text().splitlines():
        digest, name = line.split('  ', 1)
        if hashlib.sha256((root / name).read_bytes()).hexdigest() != digest:
            raise ValueError(f'Input drift: {name}')


def main():
    verify_manifest(OUT / 'fixtures.sha256', ROOT)
    verify_manifest(OUT / 'live/labels.sha256', OUT / 'live')
    verify_manifest(OUT / 'inputs.sha256', OUT)
    previous = list(history())
    grade(previous, read(OUT / 'history-grades.json'))
    rows, gear, groups, combos = exposure()
    results = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else OUT
    if results == OUT:
        verify_manifest(OUT / 'results.sha256', OUT)
    live = list(fresh(rows, gear, groups, combos, results))
    trials = list(synthetic(gear, groups, combos, results))
    for prefix, records in [('live', live), ('paired', trials)]:
        path = results / prefix
        path.mkdir(exist_ok=True)
        requested = tasks(records)
        if not (path / 'reason-tasks.json').exists():
            save(path / 'reason-tasks.json', requested)
        if requested != read(path / 'reason-tasks.json'):
            raise ValueError('Stale explanation tasks. Use a new results folder.')
    if any(not (results / name / 'grades.json').exists() for name in ('live', 'paired')):
        print('Explanation tasks exported. Grade each reason-tasks.json before final scoring.')
        return
    for prefix, records in [('live', live), ('paired', trials)]:
        grade(records, read(results / prefix / 'grades.json'))
    report(previous, trials, live, results)


if __name__ == '__main__':
    main()
