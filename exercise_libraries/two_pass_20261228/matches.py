from prepare import *
import sys
group=sys.argv[1]
def index(name):
    data=read(root/(group+'_'+name+'.json'))
    out={x['n']:x for x in data}
    assert len(out)==len(data)
    return out
fresh={r['n']:r for r in read(root/(group+'.json'))}
peers={**fresh,**index('comparison')}
a,b=index('novelty_a'),index('novelty_b')
assert a.keys()==b.keys()==fresh.keys()
def label(x):return x['verdict'],x.get('peer') if x['verdict']!='distinct' else None
disputed=[n for n in a if label(a[n])!=label(b[n])]
queries=[]
for n in disputed:
    alternatives=sorted({x[n]['peer'] for x in (a,b) if x[n].get('peer') is not None})
    queries.append(dict(candidate=fresh[n],alternatives=[peers[j] for j in alternatives]))
save(root/(group+'_match_disputes.json'),queries)
print('Disagreements',disputed)
if disputed and not (root/(group+'_novelty_c.json')).exists():quit()
c=index('novelty_c') if disputed else {}
assert set(c)==set(disputed)
out=[]
for k in sorted(fresh):
    votes=[x[k] for x in (a,b,c) if k in x]
    winner,count=Counter(x['verdict'] for x in votes).most_common(1)[0]
    if count==1:winner='uncertain'
    result=next(x for x in reversed(votes) if x['verdict']==winner)
    out.append(result)
save(root/(group+'_novelty.json'),out)
print(Counter(x['verdict'] for x in out))
