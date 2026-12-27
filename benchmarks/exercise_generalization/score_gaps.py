"""Offline status and actionable-finding metrics against pinned pre-gap audits."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

from score_shared import frozen, metrics, read, score

BASELINES = {
    'previous': 'f45d84be3c17cf65a242b03831fcaa1b9bd56336679084684d8e957abcdc7541',
    'fresh': '66e13920f8470dc037d22ce08c9969f4acabbcc49fd7bb56b3d80e77ed1360cc',
}


def gap_only(row):
    gaps = row.get('evidenceGaps', [])
    if not isinstance(gaps, list) or not set(gaps) <= set(row['reasons']):
        raise ValueError(f'Invalid evidence gaps on {row["id"]}')
    return row['status'] == 'REVIEW' and not set(row['reasons']).difference(gaps)


def actionable(batch):
    # This projection measures alerts only. Gap-only reviews remain reviews in production.
    projected = [(label, dict(status='PASS') if gap else row) for label, row, gap in batch]
    result = metrics(projected, 0)
    del result['statuses']
    counts = Counter(label['verdict'] for label, _, gap in batch if gap)
    result.update(gapOnly=sum(counts.values()), gapOnlyByVerdict=counts)
    return result


def compare(group, root, baseline, candidate):
    file = group + '.json'
    raw = (baseline / file).read_bytes()
    if hashlib.sha256(raw).hexdigest() != BASELINES[group]:
        raise ValueError(f'Changed shared baseline: {file}')
    before, after = json.loads(raw), read(candidate / file)
    fresh = group == 'fresh'
    # Reuse the frozen cohort, order, label, novelty and duplicate-link checks.
    result = {stage: score(root, rows, fresh=fresh)['candidate']
              for stage, rows in [('baseline', before), ('candidate', after)]}
    audit = frozen(root, 'audit.json' if fresh else 'typed/independent/audit.json')
    labels = {r['id']: r for r in audit}
    batch, changes = [], []
    for old, new in zip(before, after, strict=True):
        info = labels[new['id']]
        label = info['label'] if fresh else info
        gap = gap_only(new)
        batch.append((label, new, gap))
        if gap or new.get('evidenceGaps') or any(old.get(k) != new.get(k) for k in ('status', 'reasons', 'duplicateOf')):
            changes.append(dict(id=new['id'], name=info['name'], verdict=label['verdict'],
                                category=label['category'], expected=label['reason'],
                                before=old['status'], after=new['status'], gapOnly=gap,
                                beforeReasons=old['reasons'], reasons=new['reasons'],
                                evidenceGaps=new.get('evidenceGaps', [])))
    result.update(actionable=actionable(batch), changes=changes)
    if fresh:
        result['actionable']['novelty'] = {
            g: actionable([t for t in batch if labels[t[1]['id']]['novelty']['status'] == g])
            for g in result['candidate']['novelty']}
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('previous', 'fresh', 'baseline', 'candidate'):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    print(json.dumps({g: compare(g, getattr(args, g), args.baseline, args.candidate)
                      for g in BASELINES}, indent=2, ensure_ascii=False))
