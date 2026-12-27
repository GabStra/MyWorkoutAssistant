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
  if len(sys.argv)>1 and r['name'] not in sys.argv[1:] and 'all' not in sys.argv:continue
  t=(v.get('movementTrace') or {}).get('trace') or {}
  m=(v.get('physicalModel') or {}).get('phase') or {}
  print(g,r['name'],l['verdict'],r.get('patterns'),r.get('laterality'),r.get('bench'),r.get('support'))
  print(t.get('position'),t.get('contacts'), [(s['position'],s['action'],s['elbows']) for s in t.get('phases',[])],m.get('torso'),m.get('joint'),m.get('mode'),(v.get('profile')or{}).get('location'),(v.get('contract') or {}).get('geometry'))
  print(r.get('setupCue'),r.get('executionCue'),r.get('jointAction'))
