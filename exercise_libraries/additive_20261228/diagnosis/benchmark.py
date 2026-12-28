"""Offline publication replay. Only score against labels after the gate runs."""
from collections import Counter
from copy import deepcopy
from hashlib import sha256
import json
from unittest.mock import patch

from cases import out, root, read, audit, clean, d
from exercise_library_generator_pkg import history, movement_cycle, movement_identity, publication
from exercise_library_generator_pkg.movement_contract import _facts
from exercise_library_generator_pkg.incremental import persist_plans, retained_plans

cold = '../full_cold_20261228/'
old = '../extraction_20261228/'
for name, digest in read(cold+'architecture/frozen.json').items():
    assert sha256((root.parent/name).read_bytes()).hexdigest() == digest, name
for name, digest in read('diagnosis/inputs.json').items():
    assert sha256((root/name).read_bytes()).hexdigest() == digest, name

items = {r['id']:r for g in read('equipment.json').values() for r in g}
assert read('equipment.json') == read(cold+'equipment.json')
base = read(cold+'architecture/after/reference.json')['exerciseDefinitions']
sources = [dict(read(f+'.coverage.json'), exerciseDefinitions=read(f+'.json')['exerciseDefinitions'])
           for f in (cold+'final/library', old+'resume/library')]
prior = read(cold+'audit.json')


def screen(rows, source, existing, archives):
    report = deepcopy(source)
    for k in ('publicationDecisions','publicationHolds','reviewQueue','publicationReview'):
        report.pop(k, None)
    history.prepare(rows, existing, items, report, *archives)
    evidence = report['physicalIdentities']
    for row in rows + existing:
        k = row['id']
        if evidence.get(k):
            evidence[k] = movement_identity.working_identity(row, evidence[k])
        if k in report['movementCycles']:
            kind = items.get(row.get('equipmentId'), {}).get('type')
            report['movementCycles'][k] = movement_cycle.reassess(
                report['movementPlans'][k], report['movementCycles'][k], kind)
    with patch.object(movement_cycle, 'screen', return_value=None):
        publication.screen(rows, existing, items, report, {})
    history.remember(rows, items, report)
    return report


def benchmark(pool, source, labels, existing=None, archives=()):
    rows = [r for r in pool if r['id'] in source['movementPlans']]
    assert len(rows) == len(source['movementPlans'])
    result = screen(rows, source, existing or [], archives)
    reverse = screen(rows[::-1], source, existing or [], archives)
    assert result['publicationDecisions'] == reverse['publicationDecisions']
    truth = {r['id']: r for r in labels}
    before = {k:v['status'] for k,v in truth.items()}
    for row in rows:
        k = row['id']
        t = truth[k]
        facts = _facts(row)
        assert (row['name'], facts['setupCue'], facts['executionCue'], sorted(row['muscleGroups'])) == (
            t['name'], t['setup'], t['execution'], t['primary'])
        assert before[k] == source['publicationDecisions'][k]
    after = before | result['publicationDecisions']
    good = {k for k,t in truth.items() if (clean(t) if 'novelty' in t else t['verdict']=='ok' and not t['target'])}
    def score(decisions):
        active = {k for k,v in decisions.items() if v=='PASS'}
        return dict(Counter(decisions.values()), usable=len(active & good), precision=round(100*len(active & good)/len(active),1),
                    recovery=round(100*len(active & good)/len(good),1))
    changes = [dict(n=t['n'], name=t['name'], usable=k in good, before=before[k], after=after[k],
                    reasons=result.get('publicationHolds',{}).get(k,[])) for k,t in truth.items() if before[k]!=after[k]]
    return dict(total=len(truth), replayed=len(rows), eligible=len(good), before=score(before), after=score(after),
                priorConcerns=len(result.get('priorConcerns',{})), plans=len(result.get('retainedMovementPlans',{})),
                changes=changes)


# Export and reload the reference plans just as a subsequent incremental run would.
sidecar = {}
history.prepare([], base, items, sidecar, *sources)
persist_plans(dict(exerciseDefinitions=base), sidecar)
assert len(retained_plans(base, [sidecar])) == len(base) == 145
assert all(sidecar['physicalPlans'][k] == s['physicalPlans'][k]
           for s in sources for k in s['physicalPlans'] if k in sidecar['physicalPlans'])

def replay_all():
    return dict(
        additive=benchmark(read('planning.json')['exerciseDefinitions'], d, audit, base, sources),
        plansOnly=benchmark(read('planning.json')['exerciseDefinitions'], d, audit, base,
                            [dict(sidecar, rejectionHistory={})]),
        withoutArchives=benchmark(read('planning.json')['exerciseDefinitions'], d, audit, base),
        cold=benchmark(read(cold+'final/planning.json')['exerciseDefinitions'], sources[0], prior['cold']),
        replay=benchmark(read(old+'evidence/updated_rows.json'), read(old+'evidence/updated_report.json'), prior['replay']))


if __name__ == '__main__':
    results = replay_all()
    for key, value in results.items():
        print(key, {k:v for k,v in value.items() if k != 'changes'})
    (out/'benchmark.json').write_text(json.dumps(results,indent=2)+'\n')
