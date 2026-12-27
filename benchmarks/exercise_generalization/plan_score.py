"""Reproduce the legacy audits and score new, independently assessed physical plans."""
from math import sqrt
from pathlib import Path
from shutil import copy2, copytree
from tempfile import TemporaryDirectory
from unittest.mock import patch

import benchmark as b
import force_score
import force_transfer

BASE = b.OUT / 'force'
OUT = b.OUT / 'structured/holdout'


def regressions():
    """Execute the original scoring code without modifying the frozen comparison."""
    with TemporaryDirectory() as work:
        scratch = Path(work)
        for name in ('live', 'transfer'):
            copytree(BASE / name, scratch / name)
        for name in ('transfer.json', 'grades.json', 'reason-tasks.json'):
            copy2(BASE / name, scratch / name)
        with patch.object(force_score, 'OUT', scratch), patch.object(force_transfer, 'FOLDER', scratch):
            force_score.main()
            force_transfer.run(False)
        for directory in (Path('.'), Path('transfer')):
            for filename in ('decisions.json', 'metrics.json'):
                path = directory / filename
                if b.read(BASE / path) != b.read(scratch / path):
                    raise ValueError(f'Legacy decision, label or metric changed in {path}')
        decisions = b.read(scratch / 'decisions.json')
        transfer = b.read(scratch / 'transfer/metrics.json')['after']
        scores = {k: v['after'] for k, v in b.read(scratch / 'metrics.json').items()}
        scores['Blind transfer, eligible'] = transfer
        old = [pair['after'] for pair in decisions if pair['after']['group'] == 'Independent']
        return scores, old, len(decisions)


def structured():
    folder = OUT / 'live'
    required = ('generation', 'source', 'execution', 'blind-reviews', 'novelty', 'inventory-drafts')
    if not all((folder / f'{name}.json').exists() for name in required):
        return None
    if (folder / 'labels.sha256').exists():
        b.verify_manifest(folder / 'labels.sha256', folder)
    source = b.read(folder / 'source.json')
    history, gear, _, _ = b.exposure()
    for previous in (b.OUT, BASE, b.OUT / 'structured', b.OUT / 'structured/final'):
        history.extend(b.read(previous / 'live/inventory-drafts.json'))
    rows = source['exerciseDefinitions']
    if any(source[k] != v for k, v in gear.items()):
        raise ValueError('Equipment changed')
    if {r['id'] for r in history} & {r['id'] for r in rows}:
        raise ValueError('Historical exercise identity reused')
    plans = b.read(folder / 'generation.json')['physicalPlans']
    if any(not plans.get(r['id']) for r in rows):
        raise ValueError('Missing physical plan for a scored definition')
    names = [r['name'] for r in b.read(folder / 'inventory-drafts.json')]
    novelty = b.read(folder / 'novelty.json')
    if (names != [r['name'] for r in novelty] or any(type(r['keep']) is not bool for r in novelty)
            or not {r['name'] for r in rows} <= set(names)):
        raise ValueError('Incomplete novelty review')
    retained = {r['name'] for r in novelty if r['keep']}
    labels = b.read(folder / 'blind-reviews.json')
    decisions = b.decisions(rows, b.read(folder / 'execution.json'))
    results = []
    for i, (row, label, decision) in enumerate(zip(rows, labels, decisions, strict=True), 1):
        if (row['id'] != label['id'] or row['name'] != label['name'] or label['n'] != i
                or label['verdict'] not in ('problem', 'valid', 'verify') or not label['reason'].strip()):
            raise ValueError(f'Mismatched independent assessment at {i}')
        results.append(b.record(f'structured/{i}', 'Structured', label, decision,
                                id=row['id'], retained=row['name'] in retained))
    requests = b.tasks(results)
    task_path, grades_path = OUT / 'reason-tasks.json', OUT / 'grades.json'
    if grades_path.exists():
        if b.read(task_path) != requests:
            raise ValueError('Explanation evidence changed since grading')
        b.grade(results, b.read(grades_path))
    else:
        b.save(task_path, requests)
    return results


def interval(pair):
    """Wilson 95% score interval, expressed as proportions."""
    if not pair or not pair[1]:
        return None
    hits, n = pair
    p, z = hits / n, 1.96
    center = p + z*z / (2*n)
    radius = z * sqrt((p * (1-p) + z*z / (4*n)) / n)
    return [max(0., (center - radius) / (1 + z*z/n)), min(1., (center + radius) / (1 + z*z/n))]


def summary(rows):
    metrics = force_score.summarize(rows)
    problems = metrics['detection'][1]
    metrics['defects'] = (problems, problems + metrics['falseAlarms'][1])
    metrics['intervals'] = {k: interval(metrics[k]) for k in ('defects', 'detection', 'falseAlarms', 'explanations')}
    return metrics


def rate(metrics, field, bounds=False):
    counts = metrics[field]
    text = 'pending' if counts is None else b.ratio(counts)
    ci = metrics.get('intervals', {}).get(field)
    if bounds and ci:
        text += f' [{ci[0]:.0%}–{ci[1]:.0%}]'
    return text


def main():
    OUT.mkdir(exist_ok=True, parents=True)
    legacy, old, n = regressions()
    new = structured()
    stats = {'regressions': legacy, 'generation': {}, 'coverage': {}}
    lines = ['# Physical plan generation benchmark', '',
             '## Independent generation samples', '',
             'The samples used the same equipment and different candidates. The second run also excluded '
             'the first run’s drafts. Differences are descriptive, not a paired estimate of improvement. '
             'Defect prevalence counts problems among conclusive assessments. REVIEW and REJECT both count as flags. '
             'A correct explanation identifies at least one independently recorded defect or its direct consequence. '
             'Intervals are 95% Wilson intervals and do not account for correlated movements or reviewer errors. '
             'A dash means no eligible cases.', '',
             '| Sample | N | Defects | Problems flagged | Valid flagged | Correct explanation among hits | Uncertain flagged | REVIEW rate |',
             '|---|---:|---:|---:|---:|---:|---:|---:|']

    def add(*cells):
        lines.append('| ' + ' | '.join(str(c).replace('|', '/').replace('\n', ' ') for c in cells) + ' |')

    for name, folder, data in [('Previous', BASE, old), ('Structured', OUT, new)]:
        if data is None:
            continue
        drafts = b.read(folder / 'live/inventory-drafts.json')
        generation = b.read(folder / 'live/generation.json')
        stats['coverage'][name] = dict(scopes=len(generation['inventoryScopes']), drafts=len(drafts),
                                       evaluated=len(data), novel=sum(r['retained'] for r in data),
                                       validNovel=sum(r['retained'] and r['verdict'] == 'valid' for r in data))
        for keep, group in [(True, 'novel'), (False, 'repeats')]:
            key = f'{name}, {group}'
            m = summary([r for r in data if r['retained'] == keep])
            stats['generation'][key] = m
            add(key, m['n'], *(rate(m, f, bounds=True) for f in
                               ('defects', 'detection', 'falseAlarms', 'explanations', 'uncertain', 'review')))
    lines += ['', '| Sample | Scopes | Drafts | Evaluated | Novel | Valid novel |',
              '|---|---:|---:|---:|---:|---:|']
    for name, counts in stats['coverage'].items():
        add(name, *counts.values())
    if new is None:
        lines += ['', 'New assessment inputs are pending.']
    else:
        b.save(OUT / 'decisions.json', new)
        missing = sum(b.detected(r) and 'match' not in r for r in new)
        lines += ['', f'All {len(new)} scored definitions have a physical plan. '
                  f'{missing} explanation judgments remain outstanding. '
                  'Independent assessments are model-assisted and do not establish hardware safety.', '',
                  '[Physical plans and discovery receipts](live/generation.json) · [Definitions](live/source.json) · '
                  '[Novelty](live/novelty.json) · [Blind assessments](live/blind-reviews.json)']
    lines += ['', '## Regression replay', '',
              f'Replayed {n} previous cases and {legacy["Blind transfer, eligible"]["raw"]["n"]} additional '
              'transfer definitions using the frozen upstream evidence and the current resistance layer. '
              'Decisions, reasons and aggregate scores match the earlier reports. Two transfer pairs remain excluded '
              'because their controls require missing attachments. These historical definitions predate physical plans. '
              'Replay checks for regressions only. It cannot establish the quality of the new generator. '
              'Subgroups overlap and should not be added together.', '',
              '| Set | N | Problems flagged | Valid flagged | Correct explanations | Problems explained | Explained flips |',
              '|---|---:|---:|---:|---:|---:|---:|']
    for name, m in legacy.items():
        p = m.get('paired')
        add(name, m['n'], *(rate(m, f) for f in ('detection', 'falseAlarms', 'explanations', 'explainedDetection')),
            b.ratio((p['explained'], p['total'])) if p else '—')
    if new is not None:
        lines += ['', '## New definitions', '', '| Exercise | Split | Assessment | Decision | Independent reason | Validator reasons | Explanation match |',
                  '|---|---|---|---|---|---|---|']
        for row in new:
            add(row['name'], 'Novel' if row['retained'] else 'Repeat', row['verdict'], row['status'],
                row['expected'], ' · '.join(row['actual']) or '—', row.get('match', 'pending' if b.detected(row) else '—'))
    b.save(OUT / 'metrics.json', stats)
    (OUT / 'report.md').write_text('\n'.join(lines) + '\n')
    print(OUT / 'report.md')


if __name__ == '__main__':
    main()
