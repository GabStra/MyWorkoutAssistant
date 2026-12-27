from pathlib import Path
import json,sys,collections
read=lambda p: json.loads(Path(p).read_text())
root=Path(__file__).parent.parent
def records():
 for g,folder,file in [('previous','coverage_20261227_aeUkdU','typed/independent/audit.json'),('fresh','generalization_20261227_WtAeEw','audit.json')]:
  labels={r['id']:r for r in read(root/folder/file)}
  for v in read(root/'shared_20261227_cBG7vh'/(g+'.json')):
   r=labels[v['id']];verdict=r.get('label',r)['verdict']
   if v['reasons']:yield g,r,verdict,v
if __name__=='__main__':
 c=collections.defaultdict(collections.Counter)
 for g,r,v,x in records():
  for s in x['reasons']:c[s][v]+=1
 for k,v in sorted(c.items(),key=lambda x:-sum(x[1].values())):
  if not k.startswith('Possible duplicate'):print(v['ok'],v['issue'],v['uncertain'],k[:100])
