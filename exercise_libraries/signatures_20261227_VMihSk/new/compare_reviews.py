from blind import read,save
from collections import Counter
rows={r['n']:r for r in read('blind.json')}
a,b=({r['n']:r for r in read(k+'.json')} for k in ('a','b'))
assert a.keys()==b.keys()==rows.keys()
print(Counter((a[i]['verdict'],b[i]['verdict']) for i in rows))
for i,r in rows.items():
 if a[i]['verdict']==b[i]['verdict']=='ok':continue
 print(i,r['name'],a[i]['verdict'],b[i]['verdict'])
 print(a[i]['reason'],b[i]['reason'])
 if a[i]['verdict']!=b[i]['verdict'] or a[i]['category']!=b[i]['category']:
  print(r['setupCue'],r['executionCue'],r.get('jointAction'),r.get('primaryMuscles'),r['accessories'])
