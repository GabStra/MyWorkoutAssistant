from pathlib import Path
import json
from collections import Counter
out=Path(__file__).parent
def read(p):return json.loads(p.read_bytes())
def owner(v,r):
 if r in v.get('evidenceGaps',[]):return 'gap'
 for k in ('unresolved','definitionConcerns','contractReasons','contactConflicts','physicalConflicts','initialReasons'):
  if r in v.get(k,[]):return k
 for k in ('reconciliation','resistance','movementTrace'):
  if r in v.get(k,{}).get('findings',[]):return k
 if r.startswith('Possible duplicate'):return 'duplicate'
 if r==((v.get('consistency')or{}).get('verification')or{}).get('reason'):return 'consistency'
 return 'other'
for g,folder,file in [('previous','coverage_20261227_aeUkdU','typed/independent/audit.json'),('fresh','generalization_20261227_WtAeEw','audit.json')]:
 labels={r['id']:r for r in read(out.parent/folder/file)}
 c=Counter();solo=Counter();decisions=Counter()
 for v in read(out/(g+'.json')):
  r=labels[v['id']];verdict=r.get('label',r)['verdict']
  if v['status']=='PASS':continue
  os={owner(v,k) for k in v['reasons']}-{'gap'}
  decisions[verdict,len(os)]+=1
  if len(os)==1:solo[next(iter(os)),verdict]+=1
  for k in os:c[k,verdict]+=1
  if verdict=='ok':print(g,r['name'],os,v['reasons'][0][:90])
 print(g,decisions,solo)
