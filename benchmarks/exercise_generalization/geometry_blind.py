"""Blind geometry recovery from archived, solver-validated single-effort plans."""
from collections import Counter, defaultdict
import re
import sys

from legacy_estimates_run import FOLDER, run
from plan_generate import OUT, inputs, discovery_history, digest, read
from benchmark import decisions, save
from exercise_library_generator_pkg.legacy_estimates import LOADS, description, attach, geometry
from exercise_library_generator_pkg.legacy_physics import reconstruct, plan_values
from exercise_library_generator_pkg.structured_discovery import resources, validate_plan

DEST = FOLDER / 'geometry'


def mask(name):
    stripped = re.sub(r'\b(?:high|low)(?:[ -]to[ -](?:low|high))?(?:[ -]pulley)?\b|\b(?:diagonal|upward|downward)\b',
                      ' ', name, flags=re.I)
    return ' '.join(stripped.split())


def cases(gear):
    _, supports = resources(gear, set())
    items = {x['id']: x for group in gear.values() for x in group}
    rows, targets = {}, defaultdict(list)
    for entry in discovery_history(gear, recovery=True):
        plan = entry['plan']
        primary = items.get(entry['equipmentId'], {})
        if (primary.get('type') not in LOADS
                or plan['mode'] != 'effort' or plan.get('extension', {}).get('kind') == 'sequence'):
            continue
        try:
            fields = validate_plan(plan, primary, supports)
        except ValueError:
            continue
        row = dict(name=mask(entry['name']), equipmentId=entry['equipmentId'], exerciseType=fields['exerciseType'],
                   requiredAccessoryEquipmentIds=sorted(fields['requiredAccessoryEquipmentIds']))
        key = digest(description(row, items))
        rows[key] = dict(row, id=key)
        targets[key].append(entry)
    return list(rows.values()), targets


def audited(gear):
    """Match the exact named plan and inventory, never just a reused definition ID."""
    passed = set()
    for path in OUT.rglob('generation.json'):
        source, execution = path.parent / 'source.json', path.parent / 'execution.json'
        if not source.exists() or not execution.exists():
            continue
        library = read(source)
        if any(library.get(k) != v for k, v in gear.items()):
            continue
        plans = read(path).get('physicalPlans', {})
        for verdict in decisions(library['exerciseDefinitions'], read(execution)):
            record = plans.get(verdict['id'])
            if record and verdict['status'] == 'PASS':
                candidate = record['candidate']
                passed.add(digest(dict(name=candidate['name'], equipmentId=candidate['equipmentId'],
                                       plan=record['plan'])))
    return passed


def score(targets, records, passed):
    results = []
    for key, entries in targets.items():
        for field in ('pulley', 'travel'):
            values = [plan_values(e['plan']).get(field) for e in entries]
            if not any(values):
                continue
            hint = records[key]['estimates'][field]
            expected = values[0] if all(v == values[0] for v in values) else None
            results.append(dict(key=key, field=field, expected=expected, **hint,
                                audited=any(digest(e) in passed for e in entries)))
    return results


def report(results, folder=DEST):
    lines = ['# Blind geometry benchmark', '',
             'The solver validated each reference plan. The audited subset also has an archived execution pass. '
             'Only masked titles, implement types and accessory names reached the model. Identical inputs count '
             'once per attribute. Conflicting references are excluded. Diagonal travel requires every component.',
             '', '| Set | Field | Eligible | Estimated | Correct | Wrong | No estimate | Majority guess |',
             '|---|---|---:|---:|---:|---:|---:|---|']
    for label in ('Audited', 'All'):
        for field in ('pulley', 'travel'):
            rows = [r for r in results if r['field'] == field and r['expected'] and (label == 'All' or r['audited'])]
            hits = sum(r['value'] == r['expected'] for r in rows)
            tried = sum(r['value'] is not None for r in rows)
            common, count = Counter(str(r['expected']) for r in rows).most_common(1)[0]
            lines.append(f'| {label} | {field} | {len(rows)} | {tried} | {hits} | {tried-hits} | '
                         f'{len(rows)-tried} | {common} on {count}/{len(rows)} |')
    lines += ['', '## By reference value across both sets', '',
              '| Field | Reference | Eligible | Correct | Wrong | No estimate |', '|---|---|---:|---:|---:|---:|']
    by_class = defaultdict(Counter)
    for r in results:
        if r['expected']:
            status = 'skip' if not r['value'] else 'hit' if r['value'] == r['expected'] else 'miss'
            by_class[r['field'], str(r['expected'])][status] += 1
    for (field, value), c in sorted(by_class.items()):
        lines.append(f"| {field} | {value} | {sum(c.values())} | {c['hit']} | {c['miss']} | {c['skip']} |")
    lines += ['', f"Excluded {sum(not r['expected'] for r in results)} ambiguous input–attribute pairs. "
              'The larger set includes drafts. Both passes used the same model. Historical plans describe '
              'intended mechanics and do not establish the only possible execution.', '',
              '[Results](results.json) · [Plan references](references.json) · [Model readings](estimates.json)']
    if folder != DEST:
        lines += ['', '## Source of each prediction', '',
                  '| Field | Source | Correct | Wrong |', '|---|---|---:|---:|']
        for field in ('pulley', 'travel'):
            for status in ('solver', 'consensus'):
                group = [r for r in results if r['field'] == field and r['expected'] and r['status'] == status]
                correct = sum(r['value'] == r['expected'] for r in group)
                lines.append(f'| {field} | {status} | {correct} | {len(group)-correct} |')
        lines += ['', 'The solver restricted each description to available single-effort paths. '
                  'Only ambiguous descriptions went to both model passes with a menu of feasible paths '
                  'and associated patterns. These are conditional estimates. [Blind control](../../report.md)']
    (folder / 'report.md').write_text('\n'.join(lines) + '\n')


if __name__ == '__main__':
    _, _, gear, _ = inputs()
    rows, targets = cases(gear)
    print(len(rows), sum(map(len, targets.values())), flush=True)
    if '--solver' not in sys.argv:
        for row in rows:
            row.pop('exerciseType')  # Preserve the frozen blind control binding.
    records = reconstruct(rows, gear, {}, {})
    live = '--live' in sys.argv
    folder = DEST
    if '--solver' in sys.argv:
        folder = DEST / 'solver/patterns'
        paths = run(rows, gear, records, folder, live, geometry)['records']
        for key, record in records.items():
            record['estimates'] = paths[key]
        assert targets == read(DEST / 'references.json')
    else:
        estimates = run(rows, gear, records, folder, live)
        attach(rows, gear, records, estimates)
        save(folder / 'attributes.json', records)
    save(folder / 'references.json', targets)
    results = score(targets, records, audited(gear))
    save(folder / 'results.json', results)
    report(results, folder)
