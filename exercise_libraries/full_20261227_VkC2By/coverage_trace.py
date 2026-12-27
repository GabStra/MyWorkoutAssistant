from pathlib import Path
import json
from collections import Counter
from exercise_library_generator_pkg.discovery import selection_key
root=Path(__file__).parent
def read(path):
    return json.loads((root/path).read_text())
old=read('../incremental_20261226_vbf6j5/quality-audit/active.json')
new=read('broader/library.json')
a,b=[read(f+'library.coverage.json') for f in ('','broader/')]
items={i['id']:i for k in ('equipments','accessoryEquipments') for i in old[k]}
def key(row):
    return selection_key(row,items)

from exercise_library_generator_pkg import generator as g
from exercise_library_generator_pkg.physical_requirements import issues
from plan_generate import digest, generate
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import patch
from copy import deepcopy
gear=read('equipment.json')
model=generate.resolve_llm_endpoint().model
observed={}
def replay(folder, expected, base=None):
    rows=[]
    def invoke(client,messages,*args,**kwargs):
        return (root/folder/'cache'/digest([model,messages])).read_text()
    original=g._normalize_and_filter_candidates
    def capture(candidates,equipment):
        rows.extend(deepcopy(candidates))
        return original(candidates,equipment)
    report={}
    with patch.object(g,'_normalize_and_filter_candidates',capture),redirect_stdout(StringIO()):
        result=g.generate_exercise_library(object(),gear,inventory_call=invoke,reasoner_call=invoke,chat_call=invoke,
           semantic_review_call=invoke,planning_calls=(invoke,invoke),mechanics_call=invoke,
           structured_discovery=base is None,base_library=base,max_workers=6,coverage_report=report)
    for k in ('generationFailures','semanticDiscards'):
        result.pop(k,None)
    assert result==read(folder+'library.json')
    for k in ('published','selected','execution','mechanics'):
        assert report[k]==expected[k],k
    print(folder or 'structured',len(rows),len(set(map(key,rows))))
    for row in rows:
        stage='selected' if row['name'] in report['selected'] else 'filtered'
        observed.setdefault(key(row),[]).append([folder or 'structured',stage,row['name']])
    return result
replay('broader/',b,replay('',a))
fresh={key(x):x for x in new['exerciseDefinitions']}
missing=[]
for row in old['exerciseDefinitions']:
    k=key(row)
    if k in fresh:continue
    hits=observed.get(k,[])
    similar=[x['name'] for t,x in fresh.items() if t[:2]==k[:2]]
    missing.append(dict(name=row['name'],id=row['id'],equipment=items.get(k[1],{}).get('name','Accessories'),
      stage=('never in merged inventory' if not hits else 'selected' if any(s=='selected' for f,s,n in hits) else 'filtered'),
      trace=hits,sameLabelOtherSupports=similar,currentEquipmentFlags=issues(row,gear)))
assert sorted(x['name'] for x in missing)==read('all-comparison.json')['previousOnly']
print(Counter(x['stage'] for x in missing),sum(bool(x['currentEquipmentFlags']) for x in missing),sum(bool(x['sameLabelOtherSupports']) for x in missing))
print([(x['name'],x['trace']) for x in missing if x['trace']])
(root/'missing-trace.json').write_text(json.dumps(missing,indent=2)+'\n')

from exercise_library_generator_pkg.structured_discovery import resources, enumerate_plans, reconstruction_errors
from exercise_library_generator_pkg.mechanical_novelty import signature
summary={}
for primary,scope in zip([None,*gear['equipments']],a['inventoryScopes'],strict=True):
    label=primary['name'] if primary else 'Accessories'
    _,supports=resources(gear,{primary['id']} if primary else set())
    def sig(p):
        return signature(p,supports)
    plans=enumerate_plans(primary,supports)
    m,n=scope['mechanicalCoverage']
    grouped={sig(p) for p in plans}-{sig(x['plan']) for x in m['transferHolds']}
    available=grouped-{sig(x['plan']) for x in m['covered']}
    assert len(available)==m['available']
    offers=[]; selected=set()
    for rec,q in zip((m,n),scope['selections'],strict=True):
        choices=rec['offeredPlans']
        offers.append({sig(p) for p in choices.values()})
        selected.update(sig(choices[k]) for k in q['selected'])
    offered=set.union(*offers)
    eligible2=grouped-{sig(x["plan"]) for x in n["covered"]}
    gain=min(len(eligible2-offers[0]),len(offers[1]))-len(offers[1]-offers[0])
    published={sig(x['plan']) for x in scope['renderedPlans']}
    summary[label]=dict(plans=len(plans),grouped=len(grouped),available=len(available),
        offered=len(offered),repeated=len(offers[0]&offers[1]),unseen=len(available-offered),
        unseenBothEligible=len(available-{sig(x['plan']) for x in n['covered']}-offered),
        additionalOfferCapacity=gain,selected=len(selected),rendered=len(published),misses=sum(r['equipment']==label for r in missing))
    print(label,list(summary[label].values()))
print(Counter({k:sum(v[k] for v in summary.values()) for k in summary[label]}))
(root/'discovery-counts.json').write_text(json.dumps(summary,indent=2)+'\n')
