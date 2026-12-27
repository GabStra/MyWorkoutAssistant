from pathlib import Path
import json,collections,sys
q=Path(__file__).parent
def read(name):return json.loads((q/name).read_text())
lib=read('../../broader/library.json')
rows=sorted(lib['exerciseDefinitions'],key=lambda x:x['id'])
auto={v['id']:v for v in read('../execution.json')}
blind={}
for group in ('free','bar','line','support'):
 data=read(group+'.json'); checks=read(group+'-verdicts.json')
 assert len(data)==len(checks)==len({v['n'] for v in checks}) and {v['n'] for v in checks}=={v['n'] for v in data}
 for v in checks:blind[v['n']]=v
assert len(blind)==len(rows)==len(auto)==296
if __name__=='__main__':
 for i,r in enumerate(rows,1):
  a=auto[r['id']];v=blind[i]
  if sys.argv[1]=='bad' and v['verdict']!='ok' or sys.argv[1]=='ok' and a['status']!='PASS' and v['verdict']=='ok':
   print(i,a['status'][0:3],v['verdict'][0],r['name'],v['reason'] if sys.argv[1]=='bad' else '|'.join(a['reasons'])[:165])
