"""Score frozen row decisions and duplicate pairs separately. No model calls."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

from benchmark import decisions, read


PINS = {
    'broader/library.json': 'bc1c3065f7729f46832a917c69553a4ed1ae0d366060a112e7ba358db36c5dd9',
    'typed/execution.json': '811a26f01d57971990b6bac6bed3fd262205bb0aac46151b5962e69feb4947a4',
    'typed/independent/audit.json': 'e3b28543622a6e5b5688e521e3ad7be1716217d2e567a1ce62df367ea01e34b5',
}


def frozen(root, file):
    data = (root / file).read_bytes()
    if hashlib.sha256(data).hexdigest() != PINS[file]:
        raise ValueError(f'Frozen input changed: {file}')
    return json.loads(data)


def links(results, expected, names):
    predicted = set()
    for row in results:
        target = row.get('duplicateOf')
        if target is not None:
            if target not in names or target == row['id']:
                raise ValueError(f'Invalid duplicate link on {row["id"]}')
            predicted.add((row['id'], target))

    def pairs(edges):
        return {tuple(sorted(edge)) for edge in edges}

    def describe(edges):
        return sorted([names[a], names[b]] for a, b in edges)

    truth, found = pairs(expected), pairs(predicted)
    return dict(expected=len(truth), predicted=len(found), matched=len(truth & found),
                directionalHits=len(expected & predicted),
                reversedOnly=describe((b, a) for a, b in expected if (b, a) in predicted and (a, b) not in predicted),
                missed=describe(truth - found), unmatched=describe(found - truth))


def score(root, candidate):
    rows = frozen(root, 'broader/library.json')['exerciseDefinitions']
    baseline = decisions(rows, frozen(root, 'typed/execution.json'))
    decisions(rows, candidate)
    audit = frozen(root, 'typed/independent/audit.json')
    names = {r['id']: r['name'] for r in rows}
    labels = {a['id']: a for a in audit}
    ids = {a['n']: a['id'] for a in audit}
    if len(ids) != len(audit) or len(audit) != len(rows) or labels.keys() != names.keys():
        raise ValueError('Independent labels must map one-to-one to definitions')
    for row in baseline:
        a = labels[row['id']]
        if (a['name'], a['validator'], a['flags']) != (names[row['id']], row['status'], row['reasons']):
            raise ValueError(f'Baseline mismatch for {a["name"]}')
    expected = {(a['id'], ids[a['duplicateOf']]) for a in audit if a['duplicateOf'] is not None}
    issues = {k for k, a in labels.items() if a['verdict'] == 'issue'}
    plausible = {k for k, a in labels.items() if a['verdict'] == 'ok'}
    uncertain = names.keys() - issues - plausible

    def summary(results):
        flagged = {r['id'] for r in results if r['status'] != 'PASS'}
        tp, fp = len(issues & flagged), len(plausible & flagged)
        return dict(statuses=Counter(r['status'] for r in results),
                    detected=tp, missed=len(issues)-tp, falseAlarms=fp, cleared=len(plausible)-fp,
                    uncertainFlagged=len(uncertain & flagged), uncertainPassed=len(uncertain - flagged),
                    precision=tp / (tp + fp) if tp + fp else None, recall=tp / len(issues),
                    falsePositiveRate=fp / len(plausible),
                    duplicates=links(results, expected, names))

    old, new = [{r['id'] for r in results if r['status'] != 'PASS'} for results in (baseline, candidate)]

    def changes(group):
        return dict(total=len(group), baselineFlagged=len(group & old), candidateFlagged=len(group & new),
                    newlyFlagged=sorted(names[k] for k in group & (new-old)),
                    newlyPassed=sorted(names[k] for k in group & (old-new)))

    categories = sorted({labels[k]['category'] for k in issues})
    def detail(row):
        label = labels[row['id']]
        return dict(name=label['name'], classification=label['verdict'], category=label['category'],
                    independentReason=label['reason'], status=row['status'], reasons=row['reasons'],
                    duplicateOf=names.get(row.get('duplicateOf')))

    return dict(total=len(rows), baseline=summary(baseline), candidate=summary(candidate),
                newlyFlagged=[detail(r) for r in candidate if r['id'] in new-old],
                missed=[detail(r) for r in candidate if r['id'] in issues-new],
                issues=changes(issues), plausible=changes(plausible), uncertain=changes(uncertain),
                byIssueCategory={c: changes({k for k in issues if labels[k]['category'] == c}) for c in categories})


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run', type=Path)
    parser.add_argument('candidate', type=Path)
    args = parser.parse_args()
    print(json.dumps(score(args.run, read(args.candidate)), indent=2, ensure_ascii=False))
