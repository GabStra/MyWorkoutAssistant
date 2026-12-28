"""Majority vote, with a separate blind reading on disagreements."""
from prepare import *
import sys
group=sys.argv[1]
def data(suffix):
    return read(root/(group+suffix+'.json'))
pool=data('_blind' if group=='retained' else '')
def get(suffix, keys):
    records=data(suffix)
    votes={r['n']:r for r in records}
    assert len(records)==len(votes) and votes.keys()=={r['n'] for r in keys}
    for r in records:
        assert r['verdict'] in ('ok','uncertain','issue','incomplete') and isinstance(r['target'],str)
        assert r['verdict']=='ok' or r['reason']
    return votes
a,b=get('_a',pool),get('_b',pool)
def decision(r):return r['verdict'],bool(r['target'])
disputes=[r for r in pool if decision(a[r['n']])!=decision(b[r['n']])]
save(root/(group+'_disputes.json'),disputes)
print('Rows',len(pool),'disagreements',len(disputes))
if disputes and not (root/(group+'_c.json')).exists():sys.exit()
c=get('_c',disputes) if disputes else {}
results=[]
for r in pool:
    k=r['n']
    votes=[v[k] for v in (a,b,c) if k in v]
    q,count=Counter(v['verdict'] for v in votes).most_common(1)[0]
    if count<2:q='uncertain'
    reasons=list(dict.fromkeys(v['reason'] for v in votes if v['verdict']==q and v['reason']))
    targets=[v['target'] for v in votes if v['target']]
    results.append(dict(**r,verdict=q,reason=' / '.join(reasons),target=targets[0] if len(targets)>=2 else ''))
save(root/(group+'_labels.json'),results)
print(Counter(r['verdict'] for r in results),'targets',sum(bool(r['target']) for r in results))
