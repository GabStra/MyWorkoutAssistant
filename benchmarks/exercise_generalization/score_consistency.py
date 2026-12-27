"""Score wording changes separately from stochastic changes on identical input."""
from pathlib import Path
import sys
from benchmark import read, save

VARIANTS = ('source', 'a', 'b', 'repeat')


def score(batches):
    cases = []
    seen = set()
    for rows in zip(*(batches[k] for k in VARIANTS), strict=True):
        base = rows[0]
        key, expected = base['n'], base['expected']
        ids = {r[k]['id'] for r in rows for k in ('mechanics', 'execution', 'catalogue')}
        hashes = [r['inputHash'] for r in rows]
        if (len(ids) != 1 or key in seen or expected not in ('issue', 'ok')
                or any((r['n'], r['expected']) != (key, expected) for r in rows)
                or len(set(hashes[:3])) != 3 or hashes[0] != hashes[3]):
            raise ValueError(f'Invalid comparison for {key}')
        seen.add(key)
        paths = {k: [r[k]['status'] for r in rows] for k in ('mechanics', 'execution', 'catalogue')}
        flags = [s != 'PASS' for s in paths['catalogue']]
        correct = [v == (expected == 'issue') for v in flags[:3]]
        cases.append(dict(n=key, name=base['name'], expected=expected, paths=paths,
                          reasons=[r['catalogue']['reasons'] for r in rows],
                          stable=len(set(flags[:3])) == 1, allCorrect=all(correct),
                          alwaysWrong=not any(correct), repeatFlip=flags[0] != flags[3],
                          wordingFlips=flags[1:3].count(not flags[0]), correct=sum(correct)))
    if not cases:
        raise ValueError('Empty benchmark')
    return dict(movements=len(cases), descriptions=3*len(cases),
                **{k: sum(c[k] for c in cases) for k in
                   ('stable', 'allCorrect', 'alwaysWrong', 'repeatFlip', 'wordingFlips', 'correct')},
                missed=sum(3-c['correct'] for c in cases if c['expected'] == 'issue'),
                falseAlarms=sum(3-c['correct'] for c in cases if c['expected'] == 'ok'),
                exactStable=sum(len(set(c['paths']['catalogue'][:3])) == 1 for c in cases), cases=cases)


if __name__ == '__main__':
    folder = Path(sys.argv[1])
    batches = {k: read(folder / (k + '.json')) for k in VARIANTS}
    for variant in ('c', 'd', 'e', 'f'):
        if (folder / (variant + '.json')).exists():
            batches[variant] = read(folder / (variant + '.json'))
    if folder.name != 'baseline':
        for k, batch in batches.items():
            prior = read(folder.parent / 'baseline' / (k + '.json'))
            if [r['inputHash'] for r in batch] != [r['inputHash'] for r in prior]:
                raise ValueError('Candidate inputs changed')
    summary = score(batches)
    for variant in ('c', 'd', 'e', 'f'):
        if variant not in batches:
            continue
        # Keep unseen wording separate. Never inflate the development denominator.
        misses, alarms, flips = [], [], []
        for original, unseen in zip(batches['source'], batches[variant], strict=True):
            n = original['n']
            if (n != unseen['n'] or original['catalogue']['id'] != unseen['catalogue']['id']
                    or original['expected'] != unseen['expected']
                    or any(unseen['inputHash'] == r['inputHash'] for k in VARIANTS
                           for r in batches[k] if r['n'] == n)):
                raise ValueError(f'Invalid held-out wording for {n}')
            flagged = unseen['catalogue']['status'] != 'PASS'
            if flagged != (original['catalogue']['status'] != 'PASS'):
                flips.append(n)
            if flagged != (original['expected'] == 'issue'):
                (alarms if flagged else misses).append(n)
        key = 'heldOut' if variant == 'c' else 'wording' + variant.upper()
        summary[key] = dict(total=len(batches[variant]), missed=misses, falseAlarms=alarms, flips=flips)
    save(folder / 'scores.json', summary)
    print({k: v for k, v in summary.items() if k != 'cases'})
