"""Compare physical evidence decisions and independently judged explanations offline."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

from score_gaps import actionable, gap_only
from score_shared import frozen, read, score

PINS = {
    'previous.json': 'df65446aa4b1eac82b863498217cf820f50d66ac49101fa1e67292dbfff628c6',
    'fresh.json': '5ce480085ff34e8f1ccbff82982f91f38e026aab6f29a254a1719affd1c6821d',
    'alignment.json': '0317572c6adb42811096e7b390b8ba3cd13488fbbe54544d5f1adc9b405df12a',
}


def pinned(root, file):
    raw = (root / file).read_bytes()
    if hashlib.sha256(raw).hexdigest() != PINS[file]:
        raise ValueError(f'Changed recovery baseline: {file}')
    return json.loads(raw)


def diagnosis(counts, metrics):
    hits, alarms, misses = (metrics[k] for k in ('detected', 'falseAlarms', 'missed'))
    if counts.total() != hits:
        raise ValueError('Incomplete diagnosis coverage')
    matched = counts['matched']
    return dict(matched=matched, partial=counts['partial'], unrelated=counts['unrelated'],
                accuracy=matched / hits if hits else None,
                precision=matched / (hits + alarms) if hits + alarms else None,
                recall=matched / (hits + misses) if hits + misses else None)


def compare(group, root, baseline, candidate, judgments):
    file = group + '.json'
    before, after = pinned(baseline, file), read(candidate / file)
    fresh = group == 'fresh'
    audit = frozen(root, 'audit.json' if fresh else 'typed/independent/audit.json')
    labels = {r['id']: dict(r['label'], name=r['name']) if fresh else r for r in audit}
    original = {r['id']: r for r in pinned(baseline, 'alignment.json') if r['group'] == group}
    result = {stage: score(root, rows, fresh=fresh)['candidate']
              for stage, rows in [('baseline', before), ('candidate', after)]}
    result['changes'] = []
    counts = [Counter(), Counter()]

    for old, new in zip(before, after, strict=True):
        key = old['id']
        truth = labels[key]
        changed = any(old.get(k) != new.get(k) for k in ('reasons', 'duplicateOf'))
        if changed or old['status'] != new['status']:
            result['changes'].append(dict(id=key, name=truth['name'], verdict=truth['verdict'],
                                          expected=truth['reason'], before=old['status'], after=new['status'],
                                          beforeReasons=old['reasons'], reasons=new['reasons']))
        if truth['verdict'] != 'issue':
            continue
        if old['status'] != 'PASS':
            counts[0][original[key]['match']] += 1
        if new['status'] == 'PASS':
            continue
        if changed:
            review = judgments.pop((group, key), {})
            if (review.get('reasons') != new['reasons'] or review.get('duplicateOf') != new.get('duplicateOf')
                    or review.get('match') not in ('matched', 'partial', 'unrelated') or not review.get('note')):
                raise ValueError(f'Independent diagnosis required for {group} {key} {truth["name"]}')
            result['changes'][-1]['diagnosis'] = review
        else:
            review = original[key]
        counts[1][review['match']] += 1

    for stage, rows, tally in zip(('baseline', 'candidate'), (before, after), counts):
        result[stage]['diagnosis'] = diagnosis(tally, result[stage])
        result[stage]['actionable'] = actionable([(labels[r['id']], r, gap_only(r)) for r in rows])
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('previous', 'fresh', 'baseline', 'candidate'):
        parser.add_argument(name, type=Path)
    parser.add_argument('--judgments', type=Path, help='New independent judgments bound to exact candidate reasons')
    args = parser.parse_args()
    reviews = read(args.judgments) if args.judgments else []
    judgments = {(r['group'], r['id']): r for r in reviews}
    if len(judgments) != len(reviews):
        raise ValueError('Duplicate diagnosis judgments')
    output = {g: compare(g, getattr(args, g), args.baseline, args.candidate, judgments)
              for g in ('previous', 'fresh')}
    if judgments:
        raise ValueError(f'Unused judgments: {list(judgments)}')
    print(json.dumps(output, indent=2, ensure_ascii=False))
