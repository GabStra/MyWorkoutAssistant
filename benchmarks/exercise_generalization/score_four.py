"""Score four frozen cohorts. Exit 1 for regressions and 2 for missing judgments."""
import argparse
from collections import Counter
import json
from pathlib import Path

from score_three import LIB, ROOTS, checked, cohort, compare, diagnosis, linked_labels, read

BASE = LIB / 'adjudication_20261227_WmkuFM'
PINS = {
    'previous.json': '8bee8853f37545798d61bbe3c08f378fbeb854744a7cada05e05880d4729edb6',
    'fresh.json': '47685face15614265d6ef567824e5e32336bf916b71fdff9a49452504d84c332',
    'holdout.json': '8a5156203a0682311632706143ad0acfc33c299a9b6e0321a959ce6438427c8c',
    'judgments.json': '15f8b3839e1b9e924c39b7567d7717c0ab9d6ba3c20bd8b423b6bc4d7c3568f5',
    'live/report.json': '25c4aa47a2437e52bd028f870fa288812722b5d5c46248e30b661bb7fc0737bb',
    'live/audit.json': '0f9609fad7b53d14c19c3b66823a328a0ffbf0d8ebae999fd9fade51f85cad14',
    'live/alignment.json': '64f570a580ade0ecf603621eae17ff4dcfb2ce04e7d02125e44ad68e51c83dbd',
    'live/library.json': '5df9549ff71d762223e1f6324e3d6ab95f1b2d8b9ea4dbc9c65b60073e069acf',
}


def indexed(records):
    reviews = {(r['group'], r['id']): r for r in records}
    if len(reviews) != len(records):
        raise ValueError('Duplicate diagnosis judgments')
    return reviews


def references():
    """Revalidate inherited diagnoses against the exact adjudicated reasons and duplicate links."""
    def load(file):
        return checked(BASE, file, PINS)

    reviews = indexed(load('judgments.json'))
    pending = []
    for group in ROOTS:
        ref = cohort(group)
        rows, labels, expected, _, alignment = ref
        before = load(group + '.json')
        prior = compare(group, BASE, reviews, pending, reference=ref, candidate=before)
        alignment.update((r['id'], r['diagnosis']['match']) for r in prior['changes'] if 'diagnosis' in r)
        yield group, (rows, labels, expected, before, alignment)
    if pending or reviews:
        raise ValueError('Incomplete or unused baseline diagnoses')
    rows = load('live/library.json')['exerciseDefinitions']
    labels, ids, expected = linked_labels(rows, load('live/audit.json'))
    before = load('live/report.json')['catalogueReview']
    alignment = {ids[r['n']]: r['match'] for r in load('live/alignment.json')}
    yield 'live', (rows, labels, expected, before, alignment)


def aggregate(summaries):
    """Pool raw counts so small cohorts do not receive disproportionate weight."""
    keys = ('total', 'detected', 'missed', 'falseAlarms', 'cleared', 'uncertainFlagged', 'uncertainPassed')
    result = {k: sum(s[k] for s in summaries) for k in keys}
    hits = result['detected']
    for name, error in [('precision', 'falseAlarms'), ('recall', 'missed')]:
        denominator = hits + result[error]
        result[name] = hits / denominator if denominator else None
    counts = Counter({k: sum(s['diagnosis'][k] for s in summaries) for k in ('matched', 'partial', 'unrelated')})
    result['diagnosis'] = diagnosis(counts, result)
    return result


def release(cohorts):
    def measures(summary):
        d = summary['diagnosis']
        return dict(precision=summary['precision'], recall=summary['recall'], matched=d['matched'],
                    diagnosisAccuracy=d['accuracy'], diagnosisPrecision=d['precision'], diagnosisRecall=d['recall'])

    failures = []
    for group, result in cohorts.items():
        candidate = measures(result['candidate'])
        for metric, old in measures(result['baseline']).items():
            new = candidate[metric]
            if old is not None and (new is None or new < old):
                failures.append(dict(group=group, metric=metric, baseline=old, candidate=new))
    return dict(passed=not failures, regressions=failures)


def score(folder, records, *, pending_only=False):
    reviews = indexed(records)
    pending = []
    output = {g: compare(g, folder, reviews, pending, reference=ref) for g, ref in references()}
    if reviews:
        raise ValueError(f'Unused judgments: {list(reviews)}')
    if pending_only:
        return pending
    if pending:
        raise ValueError(f'{len(pending)} diagnoses required. Run with --pending and complete the returned list.')
    combined = {stage: aggregate([r[stage] for r in output.values()]) for stage in ('baseline', 'candidate')}
    return dict(output, aggregate=combined, release=release(output))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    parser.add_argument('--pending', action='store_true')
    parser.add_argument('--judgments', type=Path)
    args = parser.parse_args()
    try:
        result = score(args.folder, read(args.judgments) if args.judgments else [], pending_only=args.pending)
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2, ensure_ascii=False))
    if not args.pending and not result['release']['passed']:
        raise SystemExit(1)
