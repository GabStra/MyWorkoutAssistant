"""Compare the reconciled validator with the same candidates before reconciliation."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = HERE.parent
spec = spec_from_file_location('physics_scores', BASE / 'score.py')
physics = module_from_spec(spec)
spec.loader.exec_module(physics)
scores = physics.scores

# Digests of the previous decisions, including candidates outside the scored subset.
HISTORY = {
    'library.json': '75f6fcc0144568b028ad2b113dd32c9bcfc13e417f8091c3a4409c07f249630b',
    'holdout.json': '2cd346b57d9dc3cd73dad260abd8e23e9caddaaa665a03730a4b3f0b526bc7b8',
    'fresh.json': '2c9988575444a6fa87a60e5856da97d75384094bcdaa544730a57cae25285a38',
    'unseen.json': 'caca0288b0a4e560114877a61e92a31fd098f19b655446298b7401366d1b57fb',
    'new/execution.json': '06ccfcd230d0bf34a54c1b5cd9d51ea1f73264ef57da6ea5727c477e8e4d02ab',
}


def datasets(folder):
    sources = [physics.BASE / entry[0] for entry in physics.HISTORY] + [BASE / 'new/source.json']
    for line in (BASE / 'new/labels.sha256').read_text().splitlines():
        digest, name = line.split()
        scores.read(BASE / 'new' / name, digest)
    expected = physics.inventory(scores.read(sources[0]))
    seen = set()
    for (title, old, rows), src in zip(physics.datasets(BASE), sources, strict=True):
        source = scores.read(src)
        seen.update(scores.index(source['exerciseDefinitions']))
        labels = scores.index([label for label, _, _ in rows])
        path = old
        if old == 'new/execution.json':
            title, path = 'Fourth generation', 'new.json'
        pairs = scores.join(source, labels, folder / path, (BASE / old, HISTORY[old]))
        yield title, path, pairs

    new = folder / 'live'
    if not (new / 'assessments.json').exists():
        return
    source = scores.read(new / 'source.json')
    labels = scores.index(scores.read(new / 'assessments.json'))
    if physics.inventory(source) != expected or scores.index(source['exerciseDefinitions']).keys() & seen:
        raise ValueError('Inventory changed or a candidate ID occurs in an earlier generation')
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
    yield 'New generation', 'live/execution.json', pairs


def report(folder=HERE):
    summary = ['# Reconciled physical model benchmark', '',
               'Each cell shows flags **before → after** on the same definitions. REVIEW and REJECT '
               'both count as flags. A flag can identify a different issue from the independent review. '
               'Cases needing evidence are excluded from detection and false-alarm rates.', '',
               '| Sample | Assessed | Problems detected | False alarms | Uncertain cases flagged |',
               '|---|---:|---:|---:|---:|']
    details = []
    for title, path, rows in datasets(folder):
        rates = ' | '.join(physics.constraints.rates(rows, k) for k in ('problem', 'valid', 'verify'))
        summary.append(f'| [{title}]({path}) | {len(rows)} | {rates} |')
        fresh = path.startswith('live/')
        if fresh:
            new = folder / 'live'
            drafts = len(scores.read(new / 'inventory-drafts.json'))
            total = len(scores.read(new / 'source.json')['exerciseDefinitions'])
            summary += ['', 'The five earlier sets were available during development. '
                        f'The new generation produced {drafts} drafts and {total} definitions. '
                        f'The independent novelty screen retained {len(rows)} of those definitions. '
                        'Only this last sample tests generalization to new candidates.', '',
                        '[Definitions](live/source.json) · [Novelty](live/novelty.json) · '
                        '[Assessments](live/assessments.json) · [Prior decisions](live/before.json)']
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
