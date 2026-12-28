"""Offline sensitivity checks on the archived selection inputs and title readings."""
from pathlib import Path
import json
from itertools import combinations
from collections import Counter
from copy import deepcopy
from workout_generator_pkg.muscle_roles import project_training_muscles
from workout_generator_pkg.profile_selection import compatible, signals, hints
from exercise_library_generator_pkg.movement_identity import requirement_gaps

root=Path(__file__).parent
def read(name): return json.loads((root/(name+'.json')).read_text())
def rows(name):
    return {r['id']:project_training_muscles(r) for r in read(name)['library']['exerciseDefinitions']}
before,after=rows('before'),rows('after')
passed=lambda which: {k for k,v in read(which+'_decisions')['publicationDecisions'].items() if v=='PASS'}
keys=sorted(passed('control') & passed('revised') & after.keys())
def pairs(data):
    return {(a,b) for a,b in combinations(keys,2) if compatible(data[a],data[b])}
def score(data):
    return dict(pairs=len(pairs(data)),withSignals=sum(bool(signals(data[k])) for k in keys),
                withProgression=sum(bool(hints(data[k]).get('progression')) for k in keys))
restored=deepcopy(after)
for k in keys:
    if 'family' in hints(before[k]):
        hints(restored[k])['family']=hints(before[k])['family']
out=dict(shared=len(keys),previous=score(before),revised=score(after),familyOnly=score(restored),
         adjustable=sum((after[k]['planningProfile']['derived'].get('selectableLoad') or {}).get('selectableCount',0)>1 for k in keys))
trials=read('stability')
labels=read('../blind_audit')['byId']
ids=set(trials[0]['evidence'])
assert all(set(t['evidence'])==ids for t in trials)
def counts(keys):return Counter(labels[k]['verdict'] for k in keys)
changed=lambda f:{k for k in ids if len({json.dumps(t['evidence'][k][f],sort_keys=True) for t in trials})>1}
gaps=Counter(k for t in trials for k in t['gaps'])
out.update(titleRows=len(ids),titleChanges=len(changed('required')),flagCounts={i:counts(k for k,n in gaps.items() if n>=i) for i in [1,2,3]})
varying=[]
for k in ids:
    readings=[t['evidence'][k] for t in trials]
    for a,b in combinations(readings,2):
        if a['required']==b['required'] and bool(requirement_gaps(a))!=bool(requirement_gaps(b)):
            varying.append(labels[k]['name'])
out['sameRequirementDifferentDecision']=sorted(set(varying))
print(json.dumps(out,indent=2))
(root/'diagnosis.json').write_text(json.dumps(out,indent=2)+'\n')
