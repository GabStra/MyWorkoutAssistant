from pairs import *
from exercise_library_generator_pkg.structured_relations import stroke,stroke_differences
from collections import Counter
cnt=Counter()
for name,path in sets.items():
 if name=='states' or not (out/('previous-'+name+'-results.json')).exists():continue
 cases=json.loads(path.read_text())
 if name=='prior':cases=cases['triplets']
 try:readings=rr.grounded((rr.describe(row[k]) for row in cases for k in ('original','equivalent','foil')),call,8,states=True)
 except RuntimeError:break
 prev=json.loads((out/('previous-'+name+'-results.json')).read_text())
 for row in cases:
  states=[stroke(readings[rr.describe(v)] or {},' '.join(v[k] for k in ('setupCue','executionCue') if v.get(k))) for v in (row['original'],row['equivalent'],row['foil'])]
  for m,i,k in [('falseVeto',0,1),('detected',0,2),('transferred',1,2)]:
   ds=stroke_differences(states[i],states[k])
   if not ds:continue
   cnt[m]+=1
   if m=='falseVeto' or not (prev['structured'][row['id']][m] or prev['baseline'][row['id']][m]):
    print(row['id'],m,[d['reason'] for d in ds])
print(cnt)
