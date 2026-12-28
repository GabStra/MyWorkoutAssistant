"""Offline diagnostic only. Selection ceilings are not estimates of valid exercises."""
from collections import Counter
import json
from pathlib import Path
from exercise_library_generator_pkg.structured_discovery import reconstruction_errors

root = Path(__file__).parent
def read(group, key):
    return json.loads((root / group / (key+'.json')).read_text())

def labels(group):
    return {r['name']: v['verdict'] for r,v in zip(read(group,'blind'), read(group,'final'),strict=True)}

prior = '../canonical_movement_20261227/revised'
before, after = labels(prior), labels('result')
assert read(prior,'report')['selected']==read('result','report')['selected']
print('Prior -> current by name',Counter((before.get(n),after.get(n)) for n in before.keys() | after.keys()))
report = read('solver','report')
assert report['selected']==read('structured','report')['selected']
print('Scope | raw available offered selected rendered kept | patterns offered selected kept | ceiling at same selection count')
totals=Counter()
phases=Counter()
for scope in report['inventoryScopes']:
    coverage, = scope['mechanicalCoverage']
    offered=coverage['offeredPlans']
    selected=[offered[k] for k,v in coverage['outcomes'].items() if v!='not_selected']
    assert len(selected)==scope['proposedPlans']
    gear=next((x for x in read('solver','equipment')['equipments'] if x['id'] in scope['scope']),{})
    kept=[v['movement'] for v in report['movementPlans'].values() if v['equipment']['primary']==gear.get('id')]
    def breadth(rows):return len({r['pattern'] for r in rows})
    counts=[coverage['inputPlans'],coverage['available'],len(offered),len(selected),scope['count'],len(kept),
            breadth(offered.values()),breadth(selected),breadth(kept),min(len(selected),breadth(offered.values()))]
    print(gear.get('name','Accessory'),*counts)
    totals.update(dict(enumerate(counts)))
    phases.update(coverage['outcomes'].values())
    for item in scope.get('reconstructions',[]):
        if item['status']=='PASS' or item.get('primaryType')!='WEIGHTVEST':continue
        # The saved setup explicitly states that a vest is worn. Isolate that interface only.
        assert 'wearing a weight vest' in item['description']['setupCue'].lower()
        def errors(obs):return reconstruction_errors(item['plan'],obs,phase_model=True)
        pair=[item['observed'],item['second']]
        print(item['description']['name'],'errors per read', [len(errors(o)) for o in pair], '->',
              [len(errors(dict(o,contact='torso',gripHands=0,anchor='none'))) for o in pair])
print('Total',*[totals[i] for i in range(len(totals))])
print(phases)
for group in ('result','solver'):
    plans=read(group,'report')['movementPlans']
    print(group,'equipment-pattern pairs',len({(p['equipment']['primary'],p['movement']['pattern']) for p in plans.values()}))
    print('Pedal positions',Counter(p['movement']['position'] for p in plans.values() if p['equipment']['contact']=='pedals'))
broad=read('result','report')['movementPlans']
gaps=Counter()
for scope in report['inventoryScopes']:
    gear=next((x for x in read('solver','equipment')['equipments'] if x['id'] in scope['scope']),{})
    def patterns(plans):
        return {p['movement']['pattern'] for p in plans.values() if p['equipment']['primary']==gear.get('id')}
    c=scope['mechanicalCoverage'][0]
    for pattern in sorted(patterns(broad)-patterns(report['movementPlans'])):
        states=Counter(c['outcomes'][k] for k,p in c['offeredPlans'].items() if p['pattern']==pattern)
        bucket=('no offer' if not states else 'not selected' if set(states)=={'not_selected'} else 'downstream')
        gaps[bucket]+=1
        print(gear.get('name','Accessory'),pattern,dict(states))
print('Broad pairs absent in solver',gaps)
from exercise_library_generator_pkg.structured_discovery import resources, enumerate_plans
gear=read('solver','equipment')
for s in report['inventoryScopes']:
    allowed={x['id'] for x in gear['equipments'] if x['id'] in s['scope']}
    plans=enumerate_plans(*resources(gear,allowed))
    assert len(plans)==s['enumeratedPlans']
    offered={p['pattern'] for p in s['mechanicalCoverage'][0]['offeredPlans'].values()}
    expected={p['movement']['pattern'] for p in broad.values() if p['equipment']['primary'] in (allowed or {None})}
    if expected-offered:
        print(allowed,'absent before selection',sorted(expected-{p['pattern'] for p in plans}),'lost before offer',sorted((expected-offered)&{p['pattern'] for p in plans}))
