from blind import read,save,root
from hashlib import sha256
a,b=({r['n']:r for r in read(k+'.json')} for k in ('a','b'))
assert a.keys()==b.keys()==set(range(1,65))
assert {i for i in a if a[i]['verdict']!=b[i]['verdict']}=={4,22,33,34,35,50}
final=a.copy()
# Bench setting is explicit (4). Grip width and exact plane are ambiguous (33 and 22).
# Preserve uncertainty on phase wording and percentage tracking (34 and 35).
# Row 50 prescribes the same task as 55.
for i in [22,33]:final[i]=b[i]
save('final.json',[final[i] for i in sorted(final)])
(root/'labels.sha256').write_text(sha256((root/'final.json').read_bytes()).hexdigest()+'\n')
