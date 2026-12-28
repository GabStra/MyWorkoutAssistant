from pathlib import Path
import json
out=Path(__file__).parent
root=out.parent
def read(f):return json.loads((root/f).read_text())
d=read('library.coverage.json')
audit=read('audited.json')
def clean(r):return r['verdict']=='ok' and not r['target'] and r['novelty']['verdict']=='distinct'
cases={r['n']:r for r in audit if clean(r)!=(r['status']=='PASS')}
if __name__=='__main__':
 print(list(d)[-27:])
 for i,r in cases.items():
  k=r['id']
  print(i,r['name'],r['verdict'],r['novelty']['verdict'],str(d['publicationHolds'].get(k,[]))[:260] or '',r['target'][:65])
