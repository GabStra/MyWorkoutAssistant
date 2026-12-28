"""Cross-tabulate frozen row judgments against the actual upstream plan, using IDs."""
import json
from pathlib import Path
from collections import Counter
import hashlib
root=Path(__file__).resolve().parent
def read(p):return json.loads((root/p).read_text())
for k,v in read('audit/freeze.json').items():
 assert hashlib.sha256((root/'audit'/k).read_bytes()).hexdigest()==v
labels=read('audit.json')
assert read('audit/labels.json')==[{k:r[k] for k in ('n','verdict','reason','category','duplicateOf')} for r in labels]
reports=[read(f+'library.coverage.json') for f in ['', 'broader/']]
targets={r['name']:r for r in read('inventory.json')['exerciseDefinitions']}
defs={r['id']:r for r in read('broader/library.json')['exerciseDefinitions']}
groups={}
for i,report in enumerate(reports):
 for key,p in report['movementPlans'].items():
    assert key not in groups
    groups[key]=(i,p['source'],defs[key]['name'] in report['movementInventory']['targets'])
assert len(groups)==len(labels)==len(defs)==400
for g in sorted(set(groups.values())):
 rows=[x for x in labels if groups[x['id']]==g]
 print(g,len(rows),Counter(r['verdict'] for r in rows),Counter(r['category'] for r in rows if r['verdict']=='issue'))
for verdict in ('ok','issue','uncertain'):
 rows=[x for x in labels if x['verdict']==verdict]
 print(verdict,len(rows),Counter(tuple(sorted(reports[groups[x['id']][0]]['cueReviews'][x['id']].items())) for x in rows).most_common(3))
print('issues passed',Counter(r['category'] for r in labels if r['verdict']=='issue' and r['validator']=='PASS'))
for cat in ['mechanics','metadata','equipment','identity','duplicate','tracking']:
 rows=[r for r in labels if r['category']==cat and r['verdict']=='issue']
 print(cat,len(rows),Counter(r['validator'] for r in rows))
for k in ['muscleGroups','secondaryMuscleGroups','bodyWeightPercentage','exerciseType','requiredAccessoryEquipmentIds','equipmentId']:
 def norm(x):return sorted(x) if isinstance(x,list) else x
 print(k,Counter((x['verdict'], norm(defs[x['id']][k])==norm(targets[x['name']][k])) for x in labels if groups[x['id']][2]))
from exercise_library_generator_pkg.generator import _candidate_key
from exercise_library_generator_pkg.structured_discovery import missing_evidence
from exercise_library_generator_pkg.incremental import reviewed_seeds
from exercise_library_generator_pkg.discovery import discover
gear=read('equipment.json')
_,origins=reviewed_seeds(read('inventory.json'),gear,discover(gear)[0],{})
print('actual origin',Counter((groups[x['id']][0],x['verdict']) for x in labels if _candidate_key(defs[x['id']]) in origins))
replay=[]
seen=set()
for f in ['../full_blind_20261227/','../coverage_20261227_aeUkdU/']:
 old=read(f+'library.coverage.json')
 for r in read(f+'library.json')['exerciseDefinitions']:
    key=_candidate_key(r)
    if r['id'] not in old['physicalPlans'] or key in seen or r!=targets.get(r['name']):continue
    seen.add(key)
    plan=old['physicalPlans'][r['id']]
    failure=missing_evidence(r,plan,gear)
    out=next((x for x in labels if _candidate_key(defs[x['id']])==key),None)
    replay.append(dict(name=r['name'],old=f,eligible=key in origins,priorPlanErrors=failure,
        newSource=groups[out['id']][1] if out else None, verdict=out['verdict'] if out else None,issue=out and out['category']))
print('archived solver plans',len(replay),Counter((r['eligible'],not r['priorPlanErrors'],r['newSource'],r['verdict']) for r in replay))
print([(r['name'],r['issue']) for r in replay if not r['priorPlanErrors'] and r['verdict']=='issue'])
print('errors',Counter(str(x['priorPlanErrors']) for x in replay if x['priorPlanErrors']))
from exercise_library_generator_pkg.plan_metadata import choices,compile_intent
from exercise_library_generator_pkg.generator import _all_equipment_items
from copy import deepcopy
items=_all_equipment_items(gear)
mutations=Counter()
for k,(i,source,_) in groups.items():
 if source!='proposal':continue
 plan=reports[i]['movementPlans'][k]
 row=defs[k]
 options=choices(row,items,row['planningProfile']['derived']['muscles']['primary'])
 data=dict(plan['movement'],**{a:plan['equipment'][a] for a in ('contact','bearing')},
           prescription=plan['prescription']['intent'],**{a:b for a,b in plan['prescription'].items() if a not in ('tracking','intent')})
 compile_intent(data,options)
 if not any(j=='elbow' and a=='flexion' for j,a in data['actions']):continue
 for substitute in ('plantarflexion','invalid_action'):
    changed=deepcopy(data)
    for pair in changed['actions']:
        if pair==['elbow','flexion']:
            pair[1]=substitute
            break
    try:compile_intent(changed,options)
    except ValueError:mutations[(substitute,'blocked')]+=1
    else:mutations[(substitute,'accepted')]+=1
print(mutations)
(root/'plan-replay.json').write_text(json.dumps(replay,indent=2)+'\n')
