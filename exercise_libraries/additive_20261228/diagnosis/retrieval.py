from cases import *
from exercise_library_generator_pkg import semantic_neighbors as nn, movement_identity as mi
from exercise_library_generator_pkg.movement_keys import physical_setup
from workout_generator_pkg.semantic_retrieval import cached_vectors
from unittest.mock import patch
base=read('../full_cold_20261228/architecture/after/reference.json')['exerciseDefinitions']
rows=[r for r in read('planning.json')['exerciseDefinitions'] if r['id'] in d['movementPlans']]
pool=base+rows
items={r['id']:r for g in read('equipment.json').values() for r in g}
by={r['id']:r for r in pool}
def cache(texts):
    v=cached_vectors(texts,nn.MODEL,nn.REVISION,1024,None)
    assert v is not None
    return v@v.T
with patch.object(nn,'similarities',cache):ranks=nn.shortlist(pool,limit=len(pool))
def setup(k):return physical_setup(by[k],items)
peers={r['n']:r['id'] for r in audit}
peers.update({-i:r['id'] for i,r in enumerate(base,1)})
def links(local):
    pairs=set()
    for k,rank in ranks.items():
        top=[p for p in rank if not local or setup(k)==setup(p)][:4]
        pairs.update(tuple(sorted([k,p])) for p in top if setup(k)==setup(p) and (k in d['movementPlans'] or p in d['movementPlans']))
    return pairs
results={}
for n,r in cases.items():
    if r['novelty']['verdict']=='distinct':continue
    k=r['id'];p=peers[r['novelty']['peer']]
    assert setup(k)==setup(p)
    def rank(x,y,local):return [z for z in ranks[x] if not local or setup(z)==setup(x)].index(y)+1
    results[n]=dict(globalRanks=[rank(k,p,False),rank(p,k,False)],setupRanks=[rank(k,p,True),rank(p,k,True)],
                    evidence=[d['physicalIdentities'].get(j,{}).get('loadSite') for j in (k,p)],
                    checked=p in mi.links(d).get(k,[]))
results['pairs']=[len(links(False)),len(links(True))]
print(results)
(out/'retrieval.json').write_text(json.dumps(results,indent=2)+'\n')
# Add one same-setup title neighbor per new row, for nomination only.
from workout_generator_pkg.exercise_naming import name_key
def tokens(k):return set(name_key(by[k]['name']).split())
def score(k,p):
    a,b=tokens(k),tokens(p)
    return len(a&b)/len(a|b)
extra=set()
for r in rows:
    k=r['id']
    others=[p for p in ranks[k] if setup(p)==setup(k)]
    if not others:continue
    closest=max(others,key=lambda p:score(k,p))
    if score(k,closest)>0:extra.add(tuple(sorted((k,closest))))
old=links(False)
results['supplement']=dict(extra=len(extra-old),total=len(old|extra))
for n,r in cases.items():
    if r['novelty']['verdict']!='distinct':
        pair=tuple(sorted((r['id'],peers[r['novelty']['peer']])))
        results[n]['nominated']=pair in old|extra
print(results['supplement'],[n for n in results if isinstance(n,int) and results[n]['nominated']])
(out/'retrieval.json').write_text(json.dumps(results,indent=2)+'\n')
