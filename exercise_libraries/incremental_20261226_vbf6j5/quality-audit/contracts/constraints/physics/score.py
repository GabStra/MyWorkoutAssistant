"""Offline comparison of the frozen benchmarks and the separately reviewed generation."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = HERE.parent
spec = spec_from_file_location('constraint_scores', BASE / 'score.py')
constraints = module_from_spec(spec)
spec.loader.exec_module(constraints)
scores = constraints.previous

# Historical source, number reviewed, and digest of the pre-model decisions.
HISTORY = [
    ('../../../updated.json', 569, 'ac0182ae3447307a095983d5bf169ed35415ecca53093281ca496ed603d6025a'),
    ('../../holdout/source.json', 18, '60d490d7489590064574a5c0ebdcbb804cb2a59293c096f4261c6c3f843e7aca'),
    ('../fresh/source.json', 48, 'bf72b1084ea17ea76708131020504322bcc81964c18e04cab7c50e6601445dd0'),
    ('unseen/source.json', 43, 'cc786bcf16394e8689379220f3f9a79a3f7e6ff4c5136347829e9247c0671a29'),
]


SOURCE_HASHES = {
    '../../../updated.json': 'e189e07556f446816dff1be531339858463c796ee65113297e08c31838d7ef09',
    '../../holdout/source.json': '2f5a4b46016f1e5fbf342d3c80b962d3526acee96ca27d6312e0505aea9fee12',
    '../fresh/source.json': '6a4aad38bc072c9679e0345dd33f0e2f724d5e829547dfbe4e87ed119dc3111c',
    'unseen/source.json': '16c81d270105d8c9b99d2c99e7f9ea0b59758183bb5f52432878af30fde2f0c2',
}


def inventory(source):
    return [scores.index(source[k]) for k in ('equipments', 'accessoryEquipments')]


def datasets(folder):
    expected = inventory(scores.read(BASE / HISTORY[0][0]))
    seen = set()
    for (title, old, rows), (src, count, digest) in zip(constraints.datasets(BASE), HISTORY, strict=True):
        source = scores.read(BASE / src, SOURCE_HASHES[src])
        if inventory(source) != expected or len(rows) != count:
            raise ValueError(f'Benchmark population or inventory changed for {title}')
        seen.update(scores.index(source['exerciseDefinitions']))
        labels = scores.index([label for label, _, _ in rows])
        if old == 'unseen/execution.json':
            title, path = 'Third generation', 'unseen.json'
        else:
            path = old
        pairs = scores.join(source, labels, folder / path, (BASE / old, digest))
        yield title, path, pairs

    new = folder / 'new'
    if not (new / 'assessments.json').exists():
        return
    source = scores.read(new / 'source.json')
    labels = scores.index(scores.read(new / 'assessments.json'))
    if inventory(source) != expected or labels.keys() & seen:
        raise ValueError('Inventory changed or a reviewed ID occurs in an earlier generation')
    drafts = [r['name'] for r in scores.read(new / 'inventory-drafts.json')]
    novelty = scores.read(new / 'novelty.json')
    if [r['name'] for r in novelty] != drafts or any(type(r['keep']) is not bool for r in novelty):
        raise ValueError('Incomplete novelty review')
    names = [r['name'] for r in source['exerciseDefinitions']]
    if len(set(names)) != len(names) or not set(names) <= set(drafts):
        raise ValueError('Duplicate or unmatched candidate names')
    retained = set(names) & {r['name'] for r in novelty if r['keep']}
    if retained != {r['name'] for r in labels.values()}:
        raise ValueError('Assessment set differs from retained candidates')
    pairs = scores.join(source, labels, new / 'execution.json', (new / 'before.json', None))
    yield 'New generation', 'new/execution.json', pairs


def report(folder=HERE):
    summary = ['# Structured physical model benchmark', '',
               'Each cell shows flags **before → after** on the same definitions. REVIEW and REJECT '
               'both count as flags. A flag can identify a different issue from the independent review. '
               'Cases needing evidence are excluded from detection and false-alarm rates.', '',
               '| Sample | Assessed | Problems detected | False alarms | Uncertain cases flagged |',
               '|---|---:|---:|---:|---:|']
    details = []
    for title, path, rows in datasets(folder):
        rates = ' | '.join(constraints.rates(rows, k) for k in ('problem', 'valid', 'verify'))
        summary.append(f'| [{title}]({path}) | {len(rows)} | {rates} |')
        fresh = path.startswith('new/')
        if fresh:
            new = folder / 'new'
            drafts = len(scores.read(new / 'inventory-drafts.json'))
            total = len(scores.read(new / 'source.json')['exerciseDefinitions'])
            summary += ['', 'The four earlier sets were available during development. '
                        f'The new generation produced {drafts} drafts and {total} definitions. '
                        f'The independent novelty screen retained {len(rows)} of those definitions. '
                        'Only this last sample tests generalization to new candidates.', '',
                        '[Definitions](new/source.json) · [Novelty](new/novelty.json) · '
                        '[Assessments](new/assessments.json) · [Prior decisions](new/before.json)']
        details.extend(['', f'## {title}', '',
                        'All independently assessed candidates.' if fresh else
                        'Status changes, remaining misses and false alarms.', ''])
        matching = []
        for label, old, current in rows:
            missed = label['verdict'] == 'problem' and current['status'] == 'PASS'
            false_alarm = label['verdict'] == 'valid' and current['status'] != 'PASS'
            if fresh or missed or false_alarm or old['status'] != current['status']:
                fields = [str(label['n']), label['name'], scores.CLASSES[label['verdict']],
                          old['status'], current['status'], label['reason'], ' · '.join(current['reasons']) or '—']
                matching.append('| ' + ' | '.join(map(scores.cell, fields)) + ' |')
        if matching:
            details += ['| # | Exercise | Assessment | Before | After | Independent reason | Validator reason |',
                        '|---:|---|---|---|---|---|---|', *matching]
        else:
            details.append('None.')
    return '\n'.join(summary + details + ['', 'Run `python3 score.py` here to recompute the comparison offline.', ''])


if __name__ == '__main__':
    text = report()
    (HERE / 'report.md').write_text(text, encoding='utf-8')
    print(text.split('\n\n## ')[0])
