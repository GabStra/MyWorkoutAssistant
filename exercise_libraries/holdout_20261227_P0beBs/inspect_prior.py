from pathlib import Path
import json
out=Path(__file__).resolve().parent
def read(p):return json.loads(p.read_bytes())
def save(f,d):(out/f).write_text(json.dumps(d,indent=2,ensure_ascii=False)+'\n')
rec=out.parent/'recovery_20261227_Wzvj8s'
old=read(rec/'diagnosis.json')
cases=old['misses']+[v for v in old['diagnoses'] if v['assessment']['match']!='matched']
data=[]
for g,folder,file in [('previous','coverage_20261227_aeUkdU','typed/independent/audit.json'),('fresh','generalization_20261227_WtAeEw','audit.json')]:
 labels={r['id']:r for r in read(out.parent/folder/file)}
 results={r['id']:r for r in read(out.parent/'claims_20261227_8OiFy4'/(g+'.json'))}
 for v in cases:
  if v['group']!=g:continue
  k=v['id'];r=labels[k];l=r.get('label',r);b=results[k];assert b['reasons']==v['reasons'] and b['status']==v['status']
  fields={k:r.get(k) for k in ('n','setupCue','executionCue','jointAction','accessories','primaryMuscles')}
  pair=next((x for x in labels.values() if x['n']==l.get('duplicateOf')),None)
  print(len(data),r['name'],l['category'],l.get('duplicateOf'),(b.get('contract')or{}).get('initial'),b.get('consistency'))
  print(' / '.join(fields[k] or '' for k in ('setupCue','executionCue','jointAction')))
  data.append(dict(**v,**fields,category=l['category'],peer=pair and pair['id'],observations={k:b.get(k) for k in ('consistency','contract','movementTrace','physicalModel','definitionEvidence','physicalClaims')}))
assert len(data)==19
save('prior.json',data)
