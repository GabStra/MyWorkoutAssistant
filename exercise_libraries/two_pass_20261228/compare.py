"""Reconcile blind evaluations with frozen generation records after voting."""
from prepare import *
from workout_generator_pkg.exercise_naming import setup_name_key
from workout_generator_pkg.training_anatomy import AGGREGATE_MUSCLE_TAGS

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

def paired(r):
    fields='name equipment tracking setup execution primary'.split()
    return {f:r[f] for f in fields}

def setup(r):
    hardware={x['name']:x['type'] for x in items.values()}
    return (setup_name_key(r['name'],hardware.get(next(iter(r['equipment']),''))),r['tracking'],tuple(sorted(r['equipment'])))

def audit(group):
    inputs=read(root/(group+'_mapping.json'))
    ids=[r['n'] for r in inputs]
    labels=index(group+'_labels',ids)
    novelty=index(group+('_pairs' if group=='retained' else '_novelty'),ids)
    audit=[]
    for row in inputs:
        n=row['n']
        r=dict(labels[n],**row,novelty=novelty[n])
        if group=='retained':
            assert paired(r)==entry(next(x for x in base if x['id']==r['id']))
        else:
            assert paired(r)==paired(next(x for x in read(root/(group+'.json')) if x['n']==n))
            r['accepted']=r['status']=='PASS' and quality(r)
        audit.append(r)
    save(root/(group+'_audit.json'),audit)
    return audit

def split():
    links=read(root/'mixed_mapping.json')
    votes=index('mixed_labels',{r['n'] for r in links})
    for group in ('previous','one'):
        labels={x['original']:dict(votes[x['n']],n=x['original']) for x in links if x['group']==group}
        assert all(paired(labels[x['n']])==paired(x) for x in read(root/(group+'.json')))
        save(root/(group+'_labels.json'),list(labels.values()))
    old=read(previous/'audited.json')
    regraded=[dict(r,**labels_old) for r in old for labels_old in read(root/'previous_labels.json') if labels_old['n']==r['n']+2000]
    assert len(old)==len(regraded)==73
    for r in regraded:r['accepted']=r['status']=='PASS' and quality(r)
    save(root/'previous_audit.json',regraded)
    return regraded

def costs(folder):
    timing=read(folder/'stats.json')
    calls=[json.loads(line) for line in (folder/'requests.jsonl').read_text().splitlines()]
    assert len(calls)==timing['requests'] and Counter(str(r['status']) for r in calls)==timing['statuses']
    assert timing['model']=='deepseek-v4.1-flash' and timing['provider']=='https://opencode.ai/zen/go/v1'
    return {k:timing[k] for k in ('seconds','requests','statuses')}

def registry(group,prior):
    from exercise_library_generator_pkg.mechanical_novelty import TaskIndex
    folder=root/group
    d=coverage(folder)
    idx=TaskIndex(gear,())
    offers=Counter(idx.record_offers(d['inventoryScopes'])['offers'])
    current=Counter(d['movementRegistry']['offers'])
    assert current==prior+offers
    assert current==Counter(read(folder/'selection.json')['movementRegistry']['offers'])
    replay=read(folder/'replay.json')
    scopes=[p for s in d['inventoryScopes'] for p in s.get('mechanicalCoverage',())]
    metrics=dict(published=(folder/'library.json').exists(),error=d.get('error'),bound=len(d['retainedPlans']),
        restored=len(d['retainedMovementPlans']),pages=len(scopes),offers=sum(offers.values()),unique=len(offers),
        new=len(offers.keys()-prior.keys()),overlap=len(offers.keys()&prior.keys()),cumulative=len(current),
        offlineOrderedReplay=replay['identical'],offlineOptions=sum(map(len,replay['original']['offers'].values())))
    return metrics,current

def overlap(left,right):
    a,b=[{setup(r):r for r in group} for group in (left,right)]
    common=a.keys()&b.keys()
    return dict(shared=len(common),union=len(a.keys()|b.keys()),exactCues=sum(
        (a[k]['setup'],a[k]['execution'])==(b[k]['setup'],b[k]['execution']) for k in common),
        jaccard=round(100*len(common)/len(a.keys()|b.keys()),1))
