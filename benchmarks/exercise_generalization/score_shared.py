"""Offline comparison against the same independent labels and pre-change decisions."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

from benchmark import decisions, read
from score_independent import PINS as EARLIER_PINS, links


PINS = {
    **EARLIER_PINS,
    'typed/prerequisites/results.json': '10cd951affe7d8a43874d512dfa2b10668f4c51f125d3b6f19c307c8c740c421',
    'library.json': '54091322524251d9ba8bc277951e1ed14ce6299f5fcb91e8ee010e4d5d76d757',
    'report.json': 'c1ad583816abf31376e694ec04ae9235d2ba2a499c6b5dc125cacc2052e92c16',
    'audit.json': '0072b427621eb9219513ef719fc5f143fcfbc3517b4cb2566d9e74802d831930',
    'final.json': 'c3204163ab2aaa8261ddab18f1871f62e86fd839a342ed6da1193e774dfe57e6',
    'novelty.json': 'b33778c16a4aa97f7fa4a042fa55eae8eb96b212e3140230a008d3944bdb07e0',
}


def frozen(root, file):
    data = (root / file).read_bytes()
    if hashlib.sha256(data).hexdigest() != PINS[file]:
        raise ValueError(f'Frozen input changed: {file}')
    return json.loads(data)


def metrics(batch, index):
    counts = Counter((label['verdict'], pair[index]['status'] != 'PASS') for label, *pair in batch)
    tp, fn, fp, tn = [counts[v, flagged] for v in ('issue', 'ok') for flagged in (True, False)]
    return dict(total=len(batch), statuses=Counter(r[index + 1]['status'] for r in batch),
                detected=tp, missed=fn, falseAlarms=fp, cleared=tn,
                uncertainFlagged=counts['uncertain', True], uncertainPassed=counts['uncertain', False],
                precision=tp / (tp + fp) if tp + fp else None, recall=tp / (tp + fn) if tp + fn else None)


def score(root, candidate, *, fresh):
    rows = frozen(root, 'library.json' if fresh else 'broader/library.json')['exerciseDefinitions']
    if fresh:
        baseline = frozen(root, 'report.json')['catalogueReview']
        audit = frozen(root, 'audit.json')
        # The blind panel used row numbers. The frozen audit binds those to production IDs.
        for key, file in [('label', 'final.json'), ('novelty', 'novelty.json')]:
            if [r[key] for r in audit] != sorted(frozen(root, file), key=lambda x: x['n']):
                raise ValueError(f'Independent audit differs from {file}')
        labels = {r['id']: dict(r['label'], name=r['name'], novelty=r['novelty']['status']) for r in audit}
    else:
        baseline = frozen(root, 'typed/prerequisites/results.json')
        audit = frozen(root, 'typed/independent/audit.json')
        labels = {r['id']: r for r in audit}
    names = {r['id']: r['name'] for r in rows}
    ids = {v['n']: k for k, v in labels.items()}
    if len(ids) != len(audit) or names != {k: v['name'] for k, v in labels.items()}:
        raise ValueError('Independent labels must map one-to-one to definitions')
    expected = {(k, ids[v['duplicateOf']]) for k, v in labels.items() if v.get('duplicateOf')}
    batch = [(labels[a['id']], a, b) for a, b in zip(decisions(rows, baseline), decisions(rows, candidate), strict=True)]
    result = {}
    for i, (stage, results) in enumerate([('baseline', baseline), ('candidate', candidate)]):
        result[stage] = dict(metrics(batch, i), duplicates=links(results, expected, names))
        if fresh:
            result[stage]['novelty'] = {g: metrics([r for r in batch if r[0]['novelty'] == g], i)
                                        for g in ('new', 'repeat', 'uncertain')}

    def detail(row):
        return {key: row.get(key) for key in ('status', 'reasons', 'duplicateOf')}

    changes = [dict(id=a['id'], name=v['name'], verdict=v['verdict'], category=v['category'],
                    expected=v['reason'], before=detail(a), actual=detail(b))
               for v, a, b in batch if detail(a) != detail(b)]
    result['changes'] = changes
    for verdict, key in [('issue', 'newlyCaught'), ('ok', 'newFalseAlarms'), ('uncertain', 'newUncertain')]:
        result[key] = [r['name'] for r in changes if r['verdict'] == verdict
                       and r['before']['status'] == 'PASS' and r['actual']['status'] != 'PASS']
    result['newlyPassed'] = [r['name'] for r in changes if r['before']['status'] != 'PASS'
                             and r['actual']['status'] == 'PASS']
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('previous', 'fresh', 'results'):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    print(json.dumps({key: score(getattr(args, key), read(args.results / f'{key}.json'), fresh=key == 'fresh')
                      for key in ('previous', 'fresh')}, indent=2, ensure_ascii=False))
