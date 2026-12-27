from score_four import references,read,LIB
from exercise_library_generator_pkg.movement_keys import neighbors,load_key
from pathlib import Path
out=Path(__file__).parent
items={v['id']:v for vs in read(LIB/'signatures_20261227_VMihSk/new/equipment.json').values() for v in vs}
for g,(rows,labels,pairs,*_) in references():
 old=neighbors(rows,items)
 peers=read(out/(g+'-peers.json'))
 reports={r['id']:r for r in read(LIB/'consistency_20261227/historical'/(g+'.json'))}
 byid={r['id']:r for r in rows}
 def plan(k):
  c=reports[k];t=(c.get('movementTrace') or {}).get('trace') or {};m=(c.get('physicalModel') or {}).get('phase') or {};h=c.get('contactConstraints') or {}
  return (t.get('position'),tuple(s['action'] for s in t.get('phases',[])),m.get('coupling'),m.get('objectMotion'),h.get('workingArm'),m.get('handSupport'),m.get('objectCount'))
 for a,ids in peers.items():
  for b in ids:
   if a>=b or a not in peers[b] or a in old[b] or b in old[a]:continue
   x,y=plan(a),plan(b)
   if x[:5]==y[:5] and x[0] and x[1] and set(byid[a]['muscleGroups'])&set(byid[b]['muscleGroups']):
    print(g,labels[a]['name'],labels[b]['name'],x,y[5:],load_key(byid[a])==load_key(byid[b]))
