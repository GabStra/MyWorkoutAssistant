from score_four import references,read,LIB
from exercise_library_generator_pkg.movement_keys import neighbors
from exercise_library_generator_pkg.motion_evidence import Motion
from exercise_library_generator_pkg.movement_signature import signature
from pathlib import Path
out=Path(__file__).parent
items={v['id']:v for vs in read(LIB/'signatures_20261227_VMihSk/new/equipment.json').values() for v in vs}
for g,(rows,labels,pairs,*_) in references():
 old=neighbors(rows,items)
 peers=read(out/(g+'-peers.json'))
 reports={r['id']:r for r in read(out/(g+'.json'))}
 byid={r['id']:r for r in rows}
 def plan(k):
  c=reports[k];t=(c.get('movementTrace') or {}).get('trace') or {};m=Motion.read(t,c);return m,signature(byid[k],items,m)
 for a,b in pairs:
  x,u=plan(a);y,v=plan(b)
  if b not in old[a] and a not in old[b]:
   print(g, labels[a]['name'],labels[b]['name'], x.comparable(y),u.incompatible(v,compare_load=False))
   if not x.comparable(y) or u.incompatible(v,compare_load=False): print(x,y,u,v)
