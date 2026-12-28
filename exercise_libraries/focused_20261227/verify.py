"""Recompute the reported decisions and counts from saved readings without a model cache."""
from collections import Counter
from focused_benchmark import OUT, PRIOR, compare_rows, paired, read, references, tr

scores = read(OUT/'scores.json')
cohorts = dict(references())
totals = Counter()
wordings = Counter()
for name,score in scores.items():
    rows = read(OUT/(name+'-report.json'))
    for row in rows:
        motion, claim = ([tr.Transition(**t) for t in row[k]] for k in ('execution','declaration'))
        reasons,count = tr.compare(motion,claim)
        assert (reasons,count)==(row['conflicts'],row['agreements'])
        assert row['status']==('REVIEW' if reasons else 'ALIGNED_EVIDENCE' if count else 'UNRESOLVED')
    if 'counts' not in score:
        assert paired(name,rows)==score
        print(name,score)
        continue
    if name in cohorts:
        definitions, labels, *_ = cohorts[name]
        previous = read(PRIOR/(name+'.json'))
        expected = [labels[r['id']]['verdict'] for r in definitions]
        totals.update(score['counts'])
    else:
        labels = read(PRIOR/'final'/(name+'.json'))
        previous = [r['catalogue'] for r in labels]
        expected = [r['expected'] for r in labels]
        wordings.update(score['counts'])
    assert compare_rows(rows,previous,expected)==score
print('historical',totals)
print('wordings',wordings)
