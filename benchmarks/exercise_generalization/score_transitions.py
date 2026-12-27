"""Score transition evidence separately from proposed changes to the existing review gate."""
from collections import Counter
import sys

from transition_benchmark import OUT, PRIOR, OLD, read, save, groups, references, cached, tr


def audit(rows, ids=None, previous=()):
    if ids is None:
        ids = range(len(rows))
    records = [dict(id=i, planningProfile=dict(inferred=row)) for i,row in zip(ids,rows,strict=True)]
    return tr.audit(records,cached,catalogue=previous)


def compare_rows(rows, baseline, labels):
    stats = Counter()
    changes = []
    for r,old,label in zip(rows,baseline,labels,strict=True):
        if r['id'] != old['id']:
            raise ValueError('Different candidates')
        before, extra = old['status'] != 'PASS', bool(r['conflicts'])
        after = before or extra
        if extra and not before:
            changes.append(dict(id=r['id'],verdict=label,reasons=r['conflicts']))
        if label not in ('issue','ok'):
            continue
        stats['issues' if label=='issue' else 'valid'] += 1
        for stage,flag in [('before',before),('audit',extra),('union',after)]:
            if flag:
                stats[stage+('Detected' if label=='issue' else 'Alarms')] += 1
    return dict(counts=dict(stats),changes=changes)


def evidence(row):
    return [tr.Transition(**t) for t in row['execution']]


def paired(name, rows):
    records = []
    for i in range(0,len(rows),2):
        valid,invalid = rows[i:i+2]
        records.append(dict(valid=valid['status'],invalid=invalid['status'],
                            cleanDetection=bool(invalid['conflicts'] and not valid['conflicts'])))
    return dict(valid=dict(Counter(r['valid'] for r in records)), invalid=dict(Counter(r['invalid'] for r in records)),
                cleanDetection=sum(r['cleanDetection'] for r in records))


def triplets(records):
    tests = []
    for original, equivalent, foil in records:
        a,b,c = map(evidence,(original,equivalent,foil))
        def differs(left,right):
            return bool(tr.compare(left,right)[0])
        tests.append(dict(falseVeto=differs(a,b),direct=differs(a,c),transferred=differs(b,c),
                          empty=not(a and b and c)))
    return dict(total=len(tests),**{k:sum(r[k] for r in tests) for k in tests[0]})


def run(only=()):
    result = {}
    cohorts = dict(references())
    variants = {}
    for name,inputs in groups():
        if only and name not in only:
            continue
        if name in cohorts:
            definitions,labels,pairs,*_ = cohorts[name]
            previous = read(PRIOR/(name+'.json'))
            records = audit(inputs,[r['id'] for r in definitions],previous)
            report = compare_rows(records,previous,[labels[r['id']]['verdict'] for r in records])
            by_id = {r['id']:evidence(r) for r in records}
            report['duplicateVetoes'] = sorted([a,b] for a,b in pairs if tr.compare(by_id[a],by_id[b])[0])
        elif name in ('internal','blind','pairs','triples','contrasts'):
            records = audit(inputs)
            if name in ('internal','blind'):
                report = paired(name,records)
            elif name=='contrasts':
                original,altered = records[:24],records[24:]
                positions = {r['n']:i for i,r in enumerate(inputs[:24])}
                report = triplets((original[positions[n]],row,altered[positions[n]])
                                  for v in 'abc' for n,row in variants[v].items())
            else:
                report = triplets(zip(records[::3],records[1::3],records[2::3],strict=True))
        else:
            labels = read(PRIOR/'final'/(name+'.json'))
            if [r['n'] for r in labels] != [r['n'] for r in inputs]:
                raise ValueError('Wording mismatch')
            previous = [r['catalogue'] for r in labels]
            records = audit(inputs,[r['id'] for r in previous])
            variants[name] = {r['n']:v for r,v in zip(inputs,records,strict=True)}
            report = compare_rows(records,previous,[r['expected'] for r in labels])
        report['statuses'] = dict(Counter(r['status'] for r in records))
        result[name] = report
        save(OUT/(name+'-report.json'),records)
        print(name,{k:v for k,v in report.items() if k!='changes'},flush=True)
    if not only:
        save(OUT/'scores.json',result)


if __name__ == '__main__':
    run(sys.argv[1:])
