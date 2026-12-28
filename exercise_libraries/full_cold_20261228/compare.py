from prepare import *
from collections import defaultdict
data=read(root/'mapping.json')
blind={r['n']:r for r in read(root/'blind.json')}
votes=defaultdict(list)
for i in range(3):
    batch=read(root/f'blind_{i}.json')
    labels=read(root/f'labels_{i}.json')
    assert Counter(r['n'] for r in batch)==Counter(r['n'] for r in labels)
    for r in labels:
        b=blind[r['n']]
        assert r['verdict'] in ('ok','uncertain','issue','incomplete') and (r['verdict']=='ok' or r['reason'])
        assert (r['verdict']=='incomplete')== (not (b['setup'] and b['execution'])),r
        votes[r['n']].append(r)
changed=read(root/'changed.json')+read(root/'supplement.json')
assert votes.keys()|{r['n'] for r in changed}==blind.keys()
if 'second' in sys.argv:
    flags=[k for k,v in votes.items() if v[0]['verdict'] in ('issue','uncertain') or v[0]['target']]
    rng=random.Random(286)
    controls=[k for k in votes if k not in flags and votes[k][0]['verdict']=='ok']
    flags.extend(r['n'] for r in changed)
    flags.extend(rng.sample(controls,min(35,len(controls))))
    rng.shuffle(flags)
    save(root/'second.json',[blind[k] for k in flags])
    print(len(flags))
    exit()
for r in read(root/'changed_labels.json'):
    if r['verdict']=='incomplete' and blind[r['n']]['setup'] and blind[r['n']]['execution']:r['verdict']='issue' # omitted return, both fields present
    votes[r['n']].append(r)
for i in range(2):
    labels=read(root/f'second_{i}.json')
    assert Counter(r['n'] for r in read(root/'second.json'))==Counter(r['n'] for r in labels)
    for r in labels:votes[r['n']].append(r)
for f in sorted(root.glob('supp_?.json')):
    for r in read(f):votes[r['n']].append(r)
from extra import cross
cross(root,read,save,votes,blind,sys)
def score(v):
    verdict,count=Counter(a['verdict'] for a in v).most_common(1)[0]
    if count<=len(v)//2:verdict='uncertain'
    reasons=[a['reason'] for a in v if a['verdict']==verdict and a['reason']]
    targets=[a['target'] for a in v if a['target']]
    return dict(verdict=verdict,reason=' / '.join(reasons or [a['reason'] for a in v if a['reason']]) if verdict!='ok' else '',target=' / '.join(targets) if len(targets)>len(v)//2 else '',reviews=len(v))
def key(r):return json.dumps(r['setup'])
def name(r):return r['name']+' ('+(', '.join(r['equipment']) or 'bodyweight')+')'
def tally(rs):
    return dict(total=len(rs),**Counter(r['verdict'] for r in rs),target=sum(bool(r['target']) for r in rs),clean=sum(r['verdict']=='ok' and not r['target'] for r in rs))
result={}
passed={}
for group,rs in data.items():
    for r in rs:
        r['identity']=r.pop('setup')
        r.update(blind[r['n']],**score(votes[r['n']]))
    pub=[r for r in rs if r['status']=='PASS']
    passed[group]={json.dumps(r['identity']):r for r in pub}
    result[group]={s:tally([r for r in rs if r['status']==s]) for s in sorted(set(r['status'] for r in rs))}
    result[group]['all']=tally(rs)
    result[group]['distinctPublished']=len(passed[group])
    result[group]['equipment']=Counter(items[r['identity'][2]]['name'] if r['identity'][2] else 'No primary implement' for r in pub)
    result[group]['accessories']=Counter(items[i]['name'] for r in pub for i in r['identity'][3])
    print(group,result[group])
save(root/'audit.json',data)
lines=['# Published coverage by normalized name, tracking type and linked gear','']
for group in ['saved','replay']:
    a,b=passed['cold'],passed[group]
    result[group]['retained']=len(a.keys()&b.keys())
    for label,x,y in [('added',a,b),('lost',b,a),('retained',a,b)]:
        keys=x.keys()&y.keys() if label=='retained' else x.keys()-y.keys()
        result[group][label]=len(keys)
        lines.extend([f'## {label.title()} vs {group} ({len(keys)})','',*sorted('- '+name(x[k]) for k in keys),''])
    print(group,{k:result[group][k] for k in ['added','lost','retained']})
(root/'coverage.md').write_text('\n'.join(lines))
if 'preview' in sys.argv:exit()
def receipts(path):
    stats=read(path/'stats.json')
    calls=[json.loads(line) for line in (path/'requests.jsonl').read_text().splitlines()]
    assert sorted(x['i'] for x in calls)==list(range(1,stats['requests']+1))
    assert Counter(str(x['status']) for x in calls)==stats['statuses']
    assert Counter(x['prompt'] for x in calls)==stats['prompts']
    return stats
first,combined,final=[receipts(p) for p in (root/'recovery',root,root/'final')]
assert first['model']==combined['model']==final['model']=='deepseek-v4.1-flash'
for k in ('sourceExerciseDefinitions','physicalPlans'):
    assert read(root/'recovery/checkpoint.json')[k]==read(root/'final/planning.json')[k]
elapsed=(root/'final/stats.json').stat().st_mtime-(root/'run.log').stat().st_mtime+first['seconds']
result['run']=dict(seconds=round(elapsed,2),requests=combined['requests']+final['requests'],initial=first['requests'],driftedRecovery=combined['requests']-first['requests'],fixedRecovery=final['requests'],status=Counter(combined['statuses'])+Counter(final['statuses']))
print(result['run'])
save(root/'comparison.json',result)
