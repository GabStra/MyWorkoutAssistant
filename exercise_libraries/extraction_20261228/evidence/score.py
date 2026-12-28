"""Recompute comparative quality, evidence availability and shortlist metrics offline."""
import json
from pathlib import Path
from collections import Counter
from copy import deepcopy
from itertools import combinations
from exercise_library_generator_pkg.movement_identity import requirement_gaps
from workout_generator_pkg.muscle_roles import project_training_muscles
from workout_generator_pkg.profile_selection import compatible, hints, signals
from workout_generator_pkg.library_profiles import validate_profile
root=Path(__file__).parent
def read(n):return json.loads((root/(n+'.json')).read_text())
gear={x['id']:x for g in ('equipments','accessoryEquipments') for x in read('../resume/midcheck')[g]}
def key(r):
 return (r['name'],tuple(r['gear']),r['setup'],r['execution'])
def pair(row,c):
 return (row['name'],tuple(gear[k]['name'] for k in [row.get('equipmentId'),*row['requiredAccessoryEquipmentIds']] if k),c.get('setupCue'),c.get('executionCue'))
def paired(prefix):
 labels={r['n']:r for r in read(prefix+'labels')}
 blind=read(prefix+'blind')
 assert len(labels)==len(blind) and set(labels)=={r['n'] for r in blind}
 return {key(r):labels[r['n']]['verdict'] for r in blind}
fresh={}
for prefix in ('','changed_','remaining_','refresh_'):
 fresh.update(paired(prefix))
scores={}
for run in ('fresh','recheck'):
 d=read(run+'/coverage')
 pub=read(run+'/library')['exerciseDefinitions']
 assert not d['generationFailures']
 assert {x['id'] for x in pub}=={k for k,v in d['publicationDecisions'].items() if v=='PASS'}
 for row in pub:
  validate_profile(row['planningProfile'],row,gear)
  assert row['id'] in d['spatialReadings']
  assert pair(row,row['planningProfile']['inferred'])[1:]==pair(d['physicalPlans'][row['id']]['candidate'],d['physicalPlans'][row['id']]['cues'])[1:]
 scores[run]={s:Counter(fresh[pair(r['candidate'],r['cues'])] for k,r in d['physicalPlans'].items() if d['publicationDecisions'][k]==s) for s in ('PASS','REVIEW','REJECT')}
base=read('../plan_benchmark/revised_decisions')
inputs={r['id']:r for r in read('../resume/midcheck')['exerciseDefinitions']}
old={r['id']:r for r in read('../plan_benchmark/after')['library']['exerciseDefinitions']}
inputs.update(old)
scores['selection']={}
def passed(d):return {k for k,v in d['publicationDecisions'].items() if v=='PASS'}
shared=sorted(passed(base)&passed(read('../plan_benchmark/control_decisions'))&old.keys())
assert len(shared)==79
for run in ('baseline','incremental/updated','updated'):
 d=base if run=='baseline' else read(run+'_report')
 rows=deepcopy(inputs) if run=='baseline' else {r['id']:r for r in read(run+'_rows')}
 assert rows.keys()==base['publicationDecisions'].keys()==d['publicationDecisions'].keys()
 labels={k:r['verdict'] for k,r in read('../blind_audit')['byId'].items()}
 solver=paired('../solver_')
 for k,r in d['physicalPlans'].items():
  original=base['physicalPlans'][k]
  which=pair(r['candidate'],r['cues'])
  if which!=pair(original['candidate'],original['cues']):labels[k]=fresh[which]
  elif k not in labels:labels[k]=solver[which]
 for k in passed(d):
  v=rows[k]['planningProfile']['inferred']
  assert k in d['spatialReadings'] and k in labels
  if k in d['physicalPlans']:
   r=d['physicalPlans'][k]
   assert pair(rows[k],v)[1:]==pair(r['candidate'],r['cues'])[1:]
  else:assert pair(rows[k],v)==pair(inputs[k],inputs[k]['planningProfile']['inferred'])
 scores[run]={s:Counter(labels.get(k,'unrated') for k,v in d['publicationDecisions'].items() if v==s) for s in ('PASS','REVIEW','REJECT')}
 sample=[project_training_muscles(rows[k]) for k in shared]
 scores['selection'][run]=dict(rows=len(sample),progression=sum(bool(hints(r).get('progression')) for r in sample),signals=sum(bool(signals(r)) for r in sample),stabilizers=sum(bool(hints(r).get('stabilizers')) for r in sample),pairs=sum(compatible(a,b) for a,b in combinations(sample,2)))
scores['titleRepeats']=[Counter(labels[k] for k,v in trial['evidence'].items() if requirement_gaps(v)) for trial in read('transfer')]
(root/'scores.json').write_text(json.dumps(scores,indent=2))
print(scores)
