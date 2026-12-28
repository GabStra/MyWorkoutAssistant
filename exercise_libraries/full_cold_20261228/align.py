from prepare import *
pool=read(root/'original_blind.json')+[read(root/'changed.json')[0]]+read(root/'supplement.json')
def key(r):
    return json.dumps({k:v for k,v in r.items() if k!='n'},sort_keys=True)
index={key(r):r['n'] for r in pool}
data=prior()
if 'pre' in sys.argv:
    d=read(root/'final/planning.json')
    data['cold']=cohort(d['exerciseDefinitions'],d['sourceExerciseDefinitions'],dict(d,publicationDecisions={r['id']:'PENDING' for r in d['exerciseDefinitions']}))
else:
    data['cold']=full(root/'final',read(root/'final/planning.json'))
for g,rows in data.items():
    for r in rows:
        entry=r.pop('entry')
        k=key(entry)
        if k not in index:
            index[k]=len(pool)+1
            pool.append(dict(n=index[k],**entry))
        r['n']=index[k]
    print(g,Counter(x['status'] for x in rows))
print('pool',len(pool))
save(root/'mapping.json',data)
save(root/'blind.json',pool)
assert len(pool)==370
