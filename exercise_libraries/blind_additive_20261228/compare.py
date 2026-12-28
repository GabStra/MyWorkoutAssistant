"""Reconcile blind evaluations with frozen generation records after voting."""
from prepare import *
from workout_generator_pkg.exercise_naming import setup_name_key
from workout_generator_pkg.training_anatomy import AGGREGATE_MUSCLE_TAGS

old=root.parent/'additive_20261228'
def index(name,expected):
    records=read(root/(name+'.json'))
    data={t['n']:t for t in records}
    assert len(data)==len(records)==len(expected) and set(data)==set(expected),name
    return data

def quality(r):
    return r['verdict']=='ok' and not r['target'] and r['novelty']['verdict']=='distinct'

def stats(rs):
    good=sum(quality(r) for r in rs)
    return dict(total=len(rs),usable=good,precision=round(100*good/len(rs),1) if rs else None,
                instructions=Counter(r['verdict'] for r in rs),targets=sum(bool(r['target']) for r in rs),
                novelty=Counter(r['novelty']['verdict'] for r in rs))

def bygroup(data):
    published=[r for r in data if r['status']=='PASS']
    held=[r for r in data if r['status']!='PASS']
    result=dict(all=stats(data),passed=stats(published),held=stats(held),status=Counter(r['status'] for r in data))
    result['recovery']=round(100*result['passed']['usable']/result['all']['usable'],1)
    return result

def paired(name):
    fields='name equipment tracking setup execution primary'.split()
    return {f:name[f] for f in fields}

def normalize(r):
    # The display map names both surfaces of the calf, with tibialis separately tracked.
    if r['target'] and set(r['primary'])<=AGGREGATE_MUSCLE_TAGS['calves'] and 'FRONT_CALVES' in r['target'] and any(
            x in r['target'].lower() for x in ('shin','anterior compartment','anterior lower','anterior leg')):
        return dict(r,target='',rawTarget=r['target'])
    return r

d=read(root/'checkpoint.coverage.json')
passed=[r for r in rows(read(root/'planning.json')) if d['publicationDecisions'][r['id']]=='PASS']
timing=read(root/'stats.json')
requests=[json.loads(line) for line in (root/'requests.jsonl').read_text().splitlines()]
assert len(requests)==timing['requests'] and Counter(str(r['status']) for r in requests)==timing['statuses']
assert timing['model']=='deepseek-v4.1-flash' and timing['provider']=='https://opencode.ai/zen/go/v1'
assert len(passed)==30 and 'safety limit' in d['error']
previous=read(old/'audited.json')
assert all(r['accepted']==(quality(r) and r['status']=='PASS') for r in previous)
prior={r['n']:r for r in previous}
base_map=read(root/'retained_mapping.json')
base_labels=index('retained_labels',range(1,len(base)+1))
base_pairs=index('retained_pairs',base_labels)
retained=[]
byid={r['id']:r for r in base}
for t in base_map:
    n=t['n']
    assert paired(base_labels[n])==entry(byid[t['id']])
    retained.append(dict(base_labels[n],id=t['id'],novelty=base_pairs[n]))
save(root/'retained_audit.json',retained)
inputs=read(root/'mapping.json')
blind=index('blind',[r['n'] for r in inputs])
links=read(root/'mixed_mapping.json')
votes=index('mixed_labels',range(1,len(links)+1))
labels={'current':{},'previous':{}}
for t in links:
    k=t['original']
    v=votes[t['n']]
    assert paired(v)==paired((blind if t['group']=='current' else prior)[k])
    labels[t['group']][k]=dict(v,n=k)
novel=index('novelty',blind)
pool=[]
for t in inputs:
    k=t['n']
    match=novel[k]
    assert match['verdict'] in ('distinct','duplicate','uncertain')
    if match['verdict']!='distinct':
        assert match['reason'] and match['peer']!=k and (match['peer'] in blind or -len(base)<=match['peer']<0)
    pool.append(dict(labels['current'][k],**t,novelty=match))
regraded=[dict(r,**labels['previous'][r['n']]) for r in previous]
save(root/'audited.json',pool)
save(root/'regraded.json',regraded)
before=[r for r in previous if r['accepted']]
after=[r for r in pool if quality(r) and r['status']=='PASS']
assert all(entry(r)==paired(next(x for x in pool if x['id']==r['id'])) for r in passed)
def setup(r):
    hardware={x['name']:x['type'] for x in items.values()}
    return (setup_name_key(r['name'],hardware.get(next(iter(r['equipment']),''))),r['tracking'],tuple(sorted(r['equipment'])))
def inventory(rs):return {setup(r):r['name'] for r in rs}
left,right=inventory(before),inventory(after)
assert len(left)==len(before) and len(right)==len(after)
def coverage(rs):
    return dict(equipment=Counter(next(iter(r['equipment']),'Bodyweight') for r in rs),
                primary=sorted(set(x for r in rs for x in r['primary'])))
summary=dict(previous=bygroup(previous),previousRegraded=bygroup(regraded),current=bygroup(pool),
             retainedRaw=stats(retained),retained=stats(list(map(normalize,retained))),
             provisionalFull=stats(list(map(normalize,retained))+[r for r in pool if r['status']=='PASS']),
             setupOverlap=sorted(right[k] for k in right.keys()&left.keys()),
             added=sorted(right[k] for k in right.keys()-left.keys()),
             absent=sorted(left[k] for k in left.keys()-right.keys()),
             previousCoverage=coverage(before),currentCoverage=coverage(after),
             costs={k:{x:m[x] for x in ('seconds','requests','statuses')} for k,m in [('previous',read(old/'stats.json')),('current',timing)]})
cross=index('cross',blind)
common={r['n']:cross[r['n']]['peer'] for r in after if cross[r['n']]['verdict']=='same'}
assert len(set(common.values()))==len(common) and set(common.values())<={r['n'] for r in before}
summary['movementOverlap']=[dict(current=blind[k]['name'],previous=prior[v]['name']) for k,v in common.items()]
summary['movementGains']=[r['name'] for r in after if r['n'] not in common]
summary['movementLosses']=[]
for r in before:
    if r['n'] in common.values():continue
    links=[x for x in pool if cross[x['n']]['peer']==r['n'] and cross[x['n']]['verdict']!='different']
    summary['movementLosses'].append(dict(name=r['name'],current=[dict(n=x['n'],name=x['name'],match=cross[x['n']]['verdict'],status=x['status'],usable=quality(x)) for x in links]))
save(root/'summary.json',summary)
for k in ('previous','previousRegraded','current','retained','provisionalFull','added','absent','setupOverlap','costs'):print(k,summary[k])
