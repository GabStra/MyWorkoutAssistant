"""Score frozen cohorts. Use --pending first, then supply the completed list via --judgments."""
import argparse
from collections import Counter
import hashlib
import json

from pathlib import Path

from benchmark import ROOT, decisions, read
from score_claims import diagnosis, pinned
from score_gaps import actionable, gap_only
from score_shared import frozen, links, metrics

LIB = ROOT / 'exercise_libraries'
ROOTS = dict(previous=LIB / 'coverage_20261227_aeUkdU', fresh=LIB / 'generalization_20261227_WtAeEw',
             holdout=LIB / 'holdout_20261227_P0beBs')
PINS = {
    'previous.json': 'ce6fea41d5e264f8ae2c58a79774f3906b490b3052ff57bc7d8a8df77e074d38',
    'fresh.json': '963e0a861f0b3672f61482af3bf2cc05c92b1fc58fe467d8bcd95d030f3e84c4',
    'audit.json': 'bdfc90b6d8bc4643dfad9b807dde7f2fc8ad9ef15dc9f9a863866af1b676d418',
    'alignment.json': '20eeaef104647be59df3221ee363981a09d8cb2df8db7aaa1d6703f3a8c91ff2',
    'report.json': 'd7a07369c255b978cd9cb30a02b57a1a4466a1cae371e50e4245b7f305c767d1',
    'library.json': 'd82bc5e2e046f06b403571676aa92f3e7a4f7613ee0cb306ae7d29891ca5791c',
}


def checked(root, file, pins=PINS):
    raw = (root / file).read_bytes()
    if hashlib.sha256(raw).hexdigest() != pins[file]:
        raise ValueError(f'Changed benchmark input: {file}')
    return json.loads(raw)


def linked_labels(definitions, audit):
    labels = {r['id']: dict(r.get('label', r), name=r['name']) for r in audit}
    ids = {v['n']: k for k, v in labels.items()}
    if len(ids) != len(audit) or {r['id']: r['name'] for r in definitions} != {k: v['name'] for k, v in labels.items()}:
        raise ValueError('Audit does not match definitions')
    expected = {(k, ids[v['duplicateOf']]) for k, v in labels.items() if v.get('duplicateOf')}
    return labels, ids, expected


def cohort(group):
    root = ROOTS[group]
    load = checked if group == 'holdout' else frozen
    definitions = load(root, 'broader/library.json' if group == 'previous' else 'library.json')['exerciseDefinitions']
    audit = load(root, 'typed/independent/audit.json' if group == 'previous' else 'audit.json')
    labels, ids, expected = linked_labels(definitions, audit)
    if group == 'holdout':
        before = checked(root, 'report.json')['catalogueReview']
        alignment = {ids[r['n']]: r['match'] for r in checked(root, 'alignment.json')}
    else:
        before = checked(LIB / 'claims_20261227_8OiFy4', group + '.json')
        recovery = LIB / 'recovery_20261227_Wzvj8s'
        alignment = {r['id']: r['match'] for r in pinned(recovery, 'alignment.json') if r['group'] == group}
        for old, new in zip(pinned(recovery, group + '.json'), before, strict=True):
            if new['id'] in alignment and any(old.get(k) != new.get(k) for k in ('id', 'reasons', 'duplicateOf')):
                raise ValueError('Prior diagnosis no longer applies')
    return definitions, labels, expected, before, alignment


def compare(group, folder, reviews, pending, *, reference=None, candidate=None):
    rows, labels, expected, before, alignment = reference or cohort(group)
    after = candidate if candidate is not None else read(folder / (group + '.json'))
    names = {k: v['name'] for k, v in labels.items()}
    batch = [(labels[a['id']], a, b) for a, b in zip(decisions(rows, before), decisions(rows, after), strict=True)]
    result = {'changes': []}
    counts = [Counter(), Counter()]
    for label, old, new in batch:
        key = new['id']
        changed = any(old.get(k) != new.get(k) for k in ('reasons', 'duplicateOf'))
        if changed or old['status'] != new['status']:
            result['changes'].append(dict(id=key, name=label['name'], verdict=label['verdict'],
                                          before=old['status'], after=new['status'], beforeReasons=old['reasons'],
                                          reasons=new['reasons'], expected=label['reason']))
        if label['verdict'] != 'issue':
            continue
        if old['status'] != 'PASS':
            counts[0][alignment[key]] += 1
        if new['status'] == 'PASS':
            continue
        if not changed:
            counts[1][alignment[key]] += 1
            continue
        record = dict(group=group, id=key, name=label['name'], expected=label['reason'],
                      reasons=new['reasons'], duplicateOf=new.get('duplicateOf'))
        review = reviews.pop((group, key), None)
        if review is None:
            pending.append(dict(record, match='', note=''))
            continue
        if (any(review.get(k) != record[k] for k in ('reasons', 'duplicateOf'))
                or review.get('match') not in ('matched', 'partial', 'unrelated') or not review.get('note', '').strip()):
            raise ValueError(f'Invalid diagnosis for {group} {key}')
        counts[1][review['match']] += 1
        result['changes'][-1]['diagnosis'] = review
    for i, (stage, values) in enumerate([('baseline', before), ('candidate', after)]):
        summary = result[stage] = metrics(batch, i)
        summary['duplicates'] = links(values, expected, names)
        summary['actionable'] = actionable([(labels[v['id']], v, gap_only(v)) for v in values])
        if i == 0 or not pending:
            summary['diagnosis'] = diagnosis(counts[i], summary)
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    parser.add_argument('--pending', action='store_true', help='Print new diagnosis records to complete')
    parser.add_argument('--judgments', type=Path)
    args = parser.parse_args()
    records = read(args.judgments) if args.judgments else []
    reviews = {(r['group'], r['id']): r for r in records}
    if len(reviews) != len(records):
        parser.error('Duplicate judgments')
    pending = []
    output = {g: compare(g, args.folder, reviews, pending) for g in ROOTS}
    if reviews:
        parser.error(f'Unused judgments: {list(reviews)}')
    if pending and not args.pending:
        parser.error(f'{len(pending)} diagnoses required. Run with --pending and complete the returned list.')
    print(json.dumps(pending if args.pending else output, indent=2, ensure_ascii=False))
