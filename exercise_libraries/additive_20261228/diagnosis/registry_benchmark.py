"""Frozen publication and deterministic option coverage. No model or library writes."""
import json
from hashlib import sha256
from pathlib import Path
from benchmark import base, benchmark, read, root, sidecar, sources, audit, d, cold, old, prior
from copy import deepcopy
from exercise_library_generator_pkg.generator import generate_exercise_library
from exercise_library_generator_pkg.mechanical_novelty import MATCH
from exercise_library_generator_pkg.structured_discovery import SELECT
from collections import Counter

from exercise_library_generator_pkg.mechanical_novelty import TaskIndex, frontier, prioritize
from exercise_library_generator_pkg.structured_discovery import enumerate_plans

out = Path(__file__).parent
gear = read('equipment.json')
fresh = '../blind_additive_20261228/'
assert read(fresh+'equipment.json') == gear
for name, digest in read('diagnosis/registry_inputs.json').items():
    assert sha256((root/name).read_bytes()).hexdigest() == digest


def measure(archive, reverse=False):
    equipment = {k:v[::-1] for k,v in gear.items()} if reverse else gear
    index = TaskIndex(equipment, (), sources=[archive])
    bound = index.retain(base, archive['physicalPlans'])
    counts, scopes, scheduled = {}, [], {}
    for key, primary in index.primary.items():
        raw = enumerate_plans(primary, index.supports)
        plans, page = frontier(raw[::-1] if reverse else raw, primary, index.supports, index)
        prior = [r['plan'] for r in page['covered']]
        offered = prioritize(plans, prior, page, supports=index.supports, index=index, primary=primary)
        page['offeredPlans'] = dict(enumerate(offered))
        scopes.append(dict(mechanicalCoverage=[page]))
        ids = lambda plans: [index.offer_id(dict(plan=p, equipmentId=key)) for p in plans]
        kind = primary['type'] if primary else 'accessory'
        scheduled[kind] = ids(offered)
        assert len(set(ids(plans))) == len(plans)
        assert len(raw) == len(page['transferHolds']) + page['equivalentVariants'] + len(prior) + len(plans)
        counts[kind] = dict(raw=len(raw), held=len(page['transferHolds']), equivalent=page['equivalentVariants'],
                            covered=len(prior), open=len(plans), offered=len(offered),
                            unseenAfterPage=page['remainingUnseen'])
    return counts, scheduled, index.record_offers(scopes), len(bound)


def production(previous=None, enabled=True):
    counts=Counter()
    def probe(client,messages,*args,**kwargs):
        instruction=messages[0]['content']
        opts=json.loads(messages[-1]['content'])['options']
        if instruction==MATCH:
            counts['comparisonOptions']+=len(opts)
            counts['comparisons']+=1
            return json.dumps(dict.fromkeys(opts))
        assert instruction==SELECT, instruction[:55]
        counts['offered']+=len(opts)
        return '{"selected":[]}'
    report={}
    library=generate_exercise_library(None,gear,base_library=read('../full_cold_20261228/architecture/after/reference.json'),
        structured_discovery=True,normalized_novelty=enabled,inventory_call=probe,use_catalogue=False,audit_passes=0,
        base_coverage=previous,coverage_report=report,max_workers=1,
        discovery_archives=() if previous else tuple((str(i),v) for i,v in enumerate(sources)))
    assert library['exerciseDefinitions']==base
    counts.update(bound=len(report.get('retainedPlans',{})),registered=len(report['movementRegistry']['records']))
    assert counts['registered'] == len(base)
    return report, counts


def run():
    results = {}
    checks = read('diagnosis/registry_checks.json')['checks']
    cohorts = dict(additive=(read('planning.json')['exerciseDefinitions'],d,audit,base,sources),
                   fresh=(read(fresh+'planning.json')['exerciseDefinitions'],read(fresh+'checkpoint.coverage.json'),
                          read(fresh+'audited.json'),base,sources),
                   cold=(read(cold+'final/planning.json')['exerciseDefinitions'],sources[0],prior['cold']),
                   replay=(read(old+'evidence/updated_rows.json'),read(old+'evidence/updated_report.json'),prior['replay']))
    for name,(pool,source,labels,*args) in cohorts.items():
        updated=deepcopy(source)
        for k,fields in checks[name].items():
            record=updated['metadataChecks'].setdefault(k,{})
            assert not record.keys() & fields.keys()
            record.update(fields)
        result=benchmark(pool,updated,labels,*args)
        result['frozenOnly']=benchmark(pool,source,labels,*args)['after']
        results[name]=result
    previous = read('diagnosis/benchmark.json')
    for key, record in results.items():
        record['priorGate'] = previous[key]['after'] if key in previous else record['before']
        print(key,record['priorGate'],record['after'])
    first, order, state, bound = measure(sidecar)
    assert measure(sidecar, reverse=True) == (first, order, state, bound)
    restored = dict(sidecar, movementRegistry=json.loads(json.dumps(state)))
    second, _, state2, _ = measure(restored)
    universe = sum(x['open'] for x in first.values())
    assert len(state2['offers']) == universe
    assert all(not x['unseenAfterPage'] for x in second.values())
    coverage = dict(registered=len(sidecar['movementRegistry']['records']), solver=len(sidecar['physicalPlans']),
                    bound=bound, first=first, second=second, firstUnique=len(state['offers']),
                    cumulativeUnique=len(state2['offers']), eligible=universe)
    _, control = production(enabled=False)
    archived, current = production()
    repeated, repeat_counts = production(json.loads(json.dumps(archived)))
    assert repeated['movementRegistry']['offers']==state2['offers']
    assert archived['movementRegistry']['records']==repeated['movementRegistry']['records']
    coverage['probe']=dict(legacy=control, registry=current, reloaded=repeat_counts)
    print(coverage['probe'])
    (out/'registry_results.json').write_text(json.dumps(dict(gates=results, coverage=coverage),indent=2)+'\n')


if __name__ == '__main__':
    run()
