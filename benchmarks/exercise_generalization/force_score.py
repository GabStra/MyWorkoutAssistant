"""Rescore frozen evidence with the production resistance layer, without model calls."""
from copy import deepcopy

import benchmark as b
from exercise_library_generator_pkg import resistance

OUT = b.OUT / 'force'


def replay(source, baseline, destination):
    rows = source['exerciseDefinitions']
    items = source.get('items') or {x['id']: x for k in ('equipments', 'accessoryEquipments')
                                   for x in source[k]}
    before = b.decisions(rows, b.read(baseline))
    after = b.decisions(rows, resistance.apply(rows, items, deepcopy(before)))
    destination.parent.mkdir(exist_ok=True, parents=True)
    b.save(destination, after)
    return after


def replay_saved():
    """Rescore full input arrays before selecting the independently assessed subset."""
    for name in ['inputs', 'results']:
        b.verify_manifest(b.OUT / (name + '.sha256'), b.OUT)
    b.verify_manifest(b.OUT / 'fixtures.sha256', b.ROOT)
    b.verify_manifest(b.OUT / 'live/labels.sha256', b.OUT / 'live')
    physics = b.regression.physics
    sources = [physics.BASE / entry[0] for entry in physics.HISTORY]
    sources += [b.HISTORY.parent / 'new/source.json', b.HISTORY / 'live/source.json']
    previous = list(b.history())
    b.grade(previous, b.read(b.OUT / 'history-grades.json'))
    indexed = {}
    for src, (_, path, triples) in zip(sources, b.regression.datasets(b.HISTORY), strict=True):
        source = b.read(src)
        after = replay(source, b.HISTORY / path, OUT / 'history' / path)
        for label, _, original in triples:
            result = after[label['n'] - 1]
            if result['id'] != label['id'] or result['id'] != original['id']:
                raise ValueError(f'Changed benchmark identity at {path}')
            indexed[path + '#' + str(label['n'])] = result
    current = [dict(r, actual=indexed[r['key']]['reasons'], status=indexed[r['key']]['status'])
               for r in previous]
    for r in current:
        r.pop('match', None)
        r.pop('note', None)
    for name in ['control', 'mutation', 'live']:
        folder = b.OUT / name
        replay(b.read(folder / 'source.json'), folder / 'execution.json',
               OUT / 'replay' / name / 'execution.json')
    exposure = b.exposure()
    tests = list(b.synthetic(*exposure[1:]))
    old_live = list(b.fresh(*exposure))
    b.grade(tests, b.read(b.OUT / 'paired/grades.json'))
    b.grade(old_live, b.read(b.OUT / 'live/grades.json'))
    return (previous, tests, old_live), (
        current, list(b.synthetic(*exposure[1:], OUT / 'replay')),
        list(b.fresh(*exposure, OUT / 'replay')))


def independent():
    folder = OUT / 'live'
    required = ('before', 'execution', 'blind-reviews', 'novelty', 'source', 'inventory-drafts')
    if not all((folder / (name + '.json')).exists() for name in required):
        return [], []
    if (folder / 'labels.sha256').exists():
        b.verify_manifest(folder / 'labels.sha256', folder)
    source = b.read(folder / 'source.json')
    history, gear, _, _ = b.exposure()
    if any(source[k] != v for k, v in gear.items()):
        raise ValueError('Inventory drift in new generation')
    history.extend(b.read(b.OUT / 'live/inventory-drafts.json'))
    rows = source['exerciseDefinitions']
    if {r['id'] for r in rows} & {r['id'] for r in history}:
        raise ValueError('Historical candidate identity reused')
    draft_names = [r['name'] for r in b.read(folder / 'inventory-drafts.json')]
    novelty = b.read(folder / 'novelty.json')
    if ([r['name'] for r in novelty] != draft_names or any(type(r['keep']) is not bool for r in novelty)
            or not {r['name'] for r in rows} <= set(draft_names)):
        raise ValueError('Incomplete independent novelty screen')
    kept = {r['name'] for r in novelty if r['keep']}
    before = b.decisions(rows, b.read(folder / 'before.json'))
    after = replay(source, folder / 'before.json', OUT / 'replay/independent/execution.json')
    if after != b.read(folder / 'execution.json'):
        raise ValueError('Production results differ from the same-candidate replay')
    labels = b.read(folder / 'blind-reviews.json')
    old, new = [], []
    for i, (row, label, left, right) in enumerate(zip(rows, labels, before, after, strict=True), 1):
        if (row['id'] != label['id'] or row['name'] != label['name'] or label['n'] != i
                or label['verdict'] not in ('problem', 'valid', 'verify') or not label['reason'].strip()):
            raise ValueError(f'Stale fresh label at {i}')
        for target, result in [(old, left), (new, right)]:
            target.append(b.record(f'independent/{i}', 'Independent', label, result,
                                   retained=row['name'] in kept))
    return old, new


def adjudicate(pairs):
    """Reuse exact explanation matches only. Grade changed reasons and new hits blind."""
    pending = []
    copies = []
    for left, right in pairs:
        if left['key'] != right['key'] or left['expected'] != right['expected']:
            raise ValueError('Comparison populations differ')
        if b.detected(left) and 'match' not in left:
            pending.append((left, 'before/' + left['key']))
        if b.detected(right):
            if b.detected(left) and left['actual'] == right['actual']:
                copies.append((left, right))
            else:
                pending.append((right, 'after/' + right['key']))
    tasks = [dict(b.tasks([row])[0], key=key) for row, key in pending]
    grades_path = OUT / 'grades.json'
    task_path = OUT / 'reason-tasks.json'
    grades = b.read(grades_path) if grades_path.exists() else []
    if grades and (not task_path.exists() or b.read(task_path)[:len(grades)] != tasks[:len(grades)]):
        raise ValueError('Previously graded explanations have changed')
    b.save(task_path, tasks)
    graded = [dict(row, key=key) for row, key in pending[:len(grades)]]
    b.grade(graded, grades)
    for (row, _), judged in zip(pending, graded):
        row.update(match=judged['match'], note=judged['note'])
    for left, right in copies:
        if 'match' in left:
            right.update(match=left['match'], note=left['note'])
    return len(tasks) - len(grades)


def summarize(rows):
    missing = any(b.detected(row) and 'match' not in row for row in rows)
    # Omit explanation rates until every hit in this cohort is graded.
    prepared = [dict(row, match=row.get('match', False)) for row in rows]
    metrics = b.metrics(prepared)
    if missing:
        metrics.update(explanations=None, explainedDetection=None)
    if rows and 'pair' in rows[0]:
        metrics['paired'] = b.paired(prepared)
        if missing:
            metrics['paired']['explained'] = None
    return metrics


def sections(saved, fresh):
    for title, rows in b.sections(*saved):
        yield title.replace('Fresh,', 'Generation 6,'), rows
    if fresh:
        for keep, text in [(True, 'novel only'), (False, 'repeated variants')]:
            yield 'Independent, ' + text, [r for r in fresh if r['retained'] == keep]


def main():
    before, after = replay_saved()
    left, right = independent()
    pairs = [p for a, z in zip((*before, left), (*after, right), strict=True)
             for p in zip(a, z, strict=True)]
    pending = adjudicate(pairs)
    lines = ['# Resistance model comparison', '',
             'Each cell shows before → after on the same definitions and upstream observations. '
             'REVIEW and REJECT both count as flags. Uncertain cases are excluded from detection and false-alarm rates. '
             'A dash means no eligible cases. Only the independent generation was withheld from development.', '',
             f'Explanation judgments outstanding: {pending}. '
             'An explanation counts when at least one reason identifies the assessed defect or its direct consequence.', '',
             '| Set | N | Problems flagged | Valid flagged | Correct reason among hits | Problems explained | Uncertain flagged | REVIEW rate |',
             '|---|---:|---:|---:|---:|---:|---:|---:|']
    summaries = {}

    def add(*cells):
        lines.append('| ' + ' | '.join(str(c).replace('|', '/').replace('\n', ' ') for c in cells) + ' |')

    def compare(first, second):
        return ' → '.join('pending' if v is None else b.ratio(v) for v in (first, second))

    for (title, old), (other, new) in zip(sections(before, left), sections(after, right), strict=True):
        if title != other or [r['key'] for r in old] != [r['key'] for r in new]:
            raise ValueError('Cohort drift')
        a, z = summarize(old), summarize(new)
        summaries[title] = dict(before=a, after=z)
        add(title, len(old), *(compare(a[k], z[k]) for k in a if k not in ('n', 'paired')))
    lines += ['', '## One-change tests', '',
              'A flip requires a passing control and a flagged mutation. An explained flip also identifies the intended change.',
              '', '| Set | Flips | Explained flips |', '|---|---:|---:|']
    for title, summary in summaries.items():
        if 'paired' in summary['before']:
            a, z = (x['paired'] for x in summary.values())
            add(title, compare((a['flips'], a['total']), (z['flips'], z['total'])),
                compare(*[None if m['explained'] is None else (m['explained'], m['total']) for m in (a, z)]))
    lines += ['', '## Decisions', '',
              'Includes changed statuses or explanations, unresolved misses and false alarms, and every new independent definition.',
              '', '| Sample | Exercise | Assessment | Before | After | Expected | Earlier reasons | Current reasons | Reason match |',
              '|---|---|---|---|---|---|---|---|---|']
    for old, new in pairs:
        if (new['group'] == 'Independent' or old['status'] != new['status'] or old['actual'] != new['actual']
                or (new['verdict'] == 'problem' and not b.flagged(new))
                or (new['verdict'] == 'valid' and b.flagged(new))):
            suffix = ' (repeat)' if new.get('retained') is False else ''
            add(new['key'] + suffix, new['name'], new['verdict'], old['status'], new['status'], new['expected'],
                ' · '.join(old['actual']) or '—', ' · '.join(new['actual']) or '—',
                new.get('match', 'pending' if b.detected(new) else '—'))
    b.save(OUT / 'metrics.json', summaries)
    b.save(OUT / 'decisions.json', [dict(before=a, after=z) for a, z in pairs])
    (OUT / 'report.md').write_text('\n'.join(lines) + '\n')
    print(f'{len(pairs)} comparisons, {pending} explanations awaiting review')


if __name__ == '__main__':
    main()
