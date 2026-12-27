from blind import read,save,root
from collections import Counter
from hashlib import sha256
rows=read('audit.json')
scores=read('scores.json')
labels=read('final.json')
assert labels==[r['label'] for r in rows]
assert sha256((root/'final.json').read_bytes()).hexdigest()==(root/'labels.sha256').read_text().strip()
decisions={r['n']:r for r in read('alignment.json')}
assert len(decisions)==len(read('alignment.json'))
assert set(decisions)=={r['n'] for r in rows if r['label']['verdict']=='issue' and r['catalogueReview']['status']!='PASS'}
for group in ('all','new','repeat','uncertain'):
 batch=[r for r in rows if group=='all' or r['novelty']['status']==group]
 m=scores[group]['catalogueReview']
 c=Counter(decisions[r['n']]['match'] for r in batch if r['n'] in decisions)
 assert set(c)<={'matched','partial','unrelated'} and c.total()==m['caught']
 n=c['matched']
 def ratio(a,b):return a/b if b else None
 m['diagnosis']=dict(matched=n,partial=c['partial'],unrelated=c['unrelated'],accuracy=ratio(n,c.total()),precision=ratio(n,m['caught']+m['falseAlarms']),recall=ratio(n,m['caught']+m['missed']))
 print(group,m)
save('scores.json',scores)
