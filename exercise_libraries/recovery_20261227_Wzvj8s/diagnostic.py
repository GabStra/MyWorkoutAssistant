from pathlib import Path
from collections import Counter
import json
out=Path(__file__).parent
def read(p):return json.loads(p.read_bytes())
alignment=read(out/'alignment.json')
matches={(r['group'],r['id']):r for r in alignment}
assert len(matches)==len(alignment)
report=dict(alignment=Counter(r['match'] for r in alignment),counts={},falseAlarms=[],diagnoses=[],misses=[])
for g,folder,file in [('previous','coverage_20261227_aeUkdU','typed/independent/audit.json'),('fresh','generalization_20261227_WtAeEw','audit.json')]:
 labels={r['id']:r for r in read(out.parent/folder/file)}
 counts=report['counts'][g]={}
 for v in read(out/(g+'.json')):
  r=labels[v['id']];truth=r.get('label',r);verdict=truth['verdict']
  findings=set(v['reasons'])-set(v.get('evidenceGaps',[]))
  bucket='pass' if v['status']=='PASS' else ('multiple' if len(findings)>1 else 'single' if findings else 'gapOnly')
  counts.setdefault(verdict,Counter())[bucket]+=1
  entry=dict(group=g,id=v['id'],name=r['name'],expected=truth['reason'],status=v['status'],reasons=v['reasons'],gaps=v.get('evidenceGaps',[]))
  if verdict=='issue':
   if bucket=='pass':report['misses'].append(entry)
   else:report['diagnoses'].append(dict(entry,assessment=matches.pop((g,v['id']))))
  if verdict=='ok' and bucket!='pass':
   report['falseAlarms'].append(dict(entry,evidence={k:v.get(k) for k in ('geometry','contacts','profile','physicalModel','movementTrace')}))
assert not matches
print(report['counts'],report['alignment'])
print([(v['name'],v['status']) for v in report['falseAlarms']])
(out/'diagnosis.json').write_text(json.dumps(report,indent=2,ensure_ascii=False))
