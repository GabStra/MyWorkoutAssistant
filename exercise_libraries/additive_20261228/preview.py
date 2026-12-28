from prepare import _candidate_key
from prepare import *
selection=read(root/'selection.json')['selection']
data=read(root/'planning.json')
bykey={_candidate_key(r):r for r in rows(data)}
pool=[entry(bykey[_candidate_key(c)],(plan or {}).get('cues')) for c,plan in selection]
random.Random(77941).shuffle(pool)
save(root/'review_input.json',[dict(n=i,**r) for i,r in enumerate(pool,1)])
save(root/'comparison_set.json',[dict(n=-i,**entry(r)) for i,r in enumerate(base,1)])
print(len(pool),sum(not (x['setup'] and x['execution']) for x in pool))
