"""Score targeted recovery offline, retaining gap-only reviews in the primary metrics."""
import argparse
import hashlib
import json
from pathlib import Path

from score_gaps import actionable, gap_only
from score_shared import frozen, read, score

BASELINES = {
    'previous': 'ca4d36edfc119774559aa890c16d99dd739fc5aae73a28cd8af6375118910046',
    'fresh': 'dfb970c31f15854288d2050eeaaf216d1692d01fec2adab0f0a7c445f5fee49b',
}


def compare(group, root, baseline, candidate):
    file = group + '.json'
    raw = (baseline / file).read_bytes()
    if hashlib.sha256(raw).hexdigest() != BASELINES[group]:
        raise ValueError(f'Changed pre-recovery baseline: {file}')
    before, after = json.loads(raw), read(candidate / file)
    fresh = group == 'fresh'
    audit = frozen(root, 'audit.json' if fresh else 'typed/independent/audit.json')
    labels = {r['id']: r for r in audit}

    def label(row):
        info = labels[row['id']]
        return info['label'] if fresh else info

    def summary(rows):
        # Validate order, IDs, decisions, duplicate links and novelty against frozen inputs.
        result = score(root, rows, fresh=fresh)['candidate']
        batch = [(label(r), r, gap_only(r)) for r in rows]
        result['actionable'] = actionable(batch)
        for key, subset in result.get('novelty', {}).items():
            subset['actionable'] = actionable([entry for entry in batch
                                               if labels[entry[1]['id']]['novelty']['status'] == key])
        return result

    result = dict(baseline=summary(before), candidate=summary(after), changes=[])
    for old, new in zip(before, after, strict=True):
        prior, remaining = (r.get('evidenceGaps', []) for r in (old, new))
        if prior == remaining and all(old.get(k) == new.get(k) for k in ('status', 'reasons', 'duplicateOf')):
            continue
        info, truth = labels[new['id']], label(new)
        result['changes'].append(dict(
            id=new['id'], name=info['name'], verdict=truth['verdict'], category=truth['category'],
            expected=truth['reason'], before=old['status'], after=new['status'],
            beforeReasons=old['reasons'], reasons=new['reasons'], gapOnly=gap_only(new),
            beforeDuplicateOf=old.get('duplicateOf'), duplicateOf=new.get('duplicateOf'),
            resolvedGaps=[s for s in prior if s not in remaining], remainingGaps=remaining))
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('previous', 'fresh', 'baseline', 'candidate'):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    print(json.dumps({g: compare(g, getattr(args, g), args.baseline, args.candidate)
                      for g in BASELINES}, indent=2, ensure_ascii=False))
