import json
from pathlib import Path
import sys
root=Path(__file__).parent.parent
last=root/'adjudication_20261227_WmkuFM'
def read(p):return json.loads(p.read_bytes())
for g,p in [('previous',root/'coverage_20261227_aeUkdU/typed/independent'),('fresh',root/'generalization_20261227_WtAeEw'),('holdout',root/'holdout_20261227_P0beBs'),('live',last/'live')]:
 a={v['id']:v for v in read(p/'audit.json')}
 b=read(last/(g+'.json')) if g!='live' else read(p/'report.json')['catalogueReview']
 for v in b:
  r=a[v['id']];l=r.get('label',r)
  if l['verdict']=='uncertain':continue
  if l['verdict']=='ok' and v['status']!='PASS':print('FP',r['name'],v['reasons'][0][:90])
  if l['verdict']=='issue' and v['status']=='PASS':print('FN',r['name'],l['reason'][:105])
