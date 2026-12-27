from score_four import *
from exercise_library_generator_pkg.movement_signature import signature
from pathlib import Path
from collections import defaultdict
import json
root=Path(__file__).parent.parent
last=root/'adjudication_20261227_WmkuFM'
for g,folder in [('previous','coverage_20261227_aeUkdU/broader'),('fresh','generalization_20261227_WtAeEw'),('holdout','holdout_20261227_P0beBs'),('live','adjudication_20261227_WmkuFM/live')]:
 lib=json.load(open(root/folder/'library.json'))
 items={v['id']:v for k in ('equipments','accessoryEquipments') for v in lib[k]}
 baseline=json.load(open(last/(g+'.json'))) if g!='live' else json.load(open(last/'live/report.json'))['catalogueReview']
 seen=defaultdict(list)
 sig={}
 for r,v in zip(lib['exerciseDefinitions'],baseline,strict=True):
  s=signature(r,items,v.get('movementTrace',{}).get('trace') or {})
  sig[r['id']]=s
  if r["name"] in ["Weighted Vest Bench Lunge","Weighted Vest Reverse Lunge","Dumbbell Calf Raise","Dumbbell Lateral Raise","Ring Inverted Row","Ring Row","Barbell Behind-the-Back Deadlift","Barbell Hack Squat","Weighted Vest Ring Row","Weighted Vest Ring Inverted Row","Dumbbell Hip Hinge","Dumbbell Romanian Deadlift"] and g=="previous": print(r["name"],s,r["muscleGroups"])
  if s.identifiable():seen[s].append(r['name'])
 for s,n in seen.items():
  if len(n)>1:print(g,n,s.path,s.actions)
 for r,v in zip(lib['exerciseDefinitions'],baseline,strict=True):
  if v.get('duplicateOf') and sig[v['id']].conflicts(sig[v['duplicateOf']]):print('veto',g,r['name'])
