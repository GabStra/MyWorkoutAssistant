from blind import read,save,root
import hashlib
from collections import Counter
a,b,rows=map(read,('a.json','b.json','blind.json'))
for records in (a,b,rows):
    assert [r['n'] for r in records]==list(range(1,113))
print('agreement',sum(x['verdict']==y['verdict'] for x,y in zip(a,b)))
# Explicitly missing bar, unlike an integrated overhead support of unknown specification.
b[18]=a[18]
b[25]=dict(n=26,verdict='uncertain',category='tracking',duplicateOf=None,
           reason='The vest is only an accessory, but countdown tracking does not establish a need for adjustable resistance.')
for n in (74,75):
    b[n-1]=dict(n=n,verdict='issue',category='equipment',duplicateOf=None,
                reason='The preparation field requires a physical rack under the planning contract. No rack is linked or used in the setup.')
for r in b:
    if r.get('duplicateOf'):assert b[r['duplicateOf']-1]['verdict']=='ok'
save('final.json',b)
save('freeze.json',{p:hashlib.sha256((root/p).read_bytes()).hexdigest() for p in ('definitions.json','equipment.json','blind.json','a.json','b.json','final.json')})
print(Counter(x['verdict'] for x in b))
