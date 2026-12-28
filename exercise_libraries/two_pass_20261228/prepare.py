"""Generate shuffled audit inputs from the output, review queue and pre-publication drafts."""
import json, random
from collections import Counter
from pathlib import Path
from exercise_library_generator_pkg.generator import _candidate_key
root=Path(__file__).parent
baseline=root.parent/'full_cold_20261228/architecture'
def read(p):return json.loads(p.read_text())
def save(p,data):p.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')
def rows(lib):return lib['exerciseDefinitions']
gear=read(root/'equipment.json')
items={x['id']:x for group in gear.values() for x in group}
base=rows(read(baseline/'after/reference.json'))
assert [r['id'] for r in base]==read(baseline/'candidate_ids.json')
def entry(row,cues=None):
    f=(row.get('planningProfile') or {}).get('inferred',{})
    cues=cues or {}
    return dict(name=row['name'],equipment=[items[x]['name'] for x in [row.get('equipmentId'),*row['requiredAccessoryEquipmentIds']] if x],
                tracking=row['exerciseType'],setup=f.get('setupCue') or cues.get('setupCue',''),
                execution=f.get('executionCue') or cues.get('executionCue',''),primary=sorted(row.get('muscleGroups',[])))

previous=root.parent/'blind_additive_20261228'
def coverage(folder):
    return read(folder/('library.coverage.json' if (folder/'library.json').exists() else 'checkpoint.coverage.json'))

def carry(d):
    from exercise_library_generator_pkg.incremental import persist_plans,retained_plans
    reference=read(baseline/'after/reference.json')
    keys={r['id'] for r in base}
    report=dict(movementRegistry=dict(version=1,offers=d['movementRegistry']['offers']),rejectionHistory=d['rejectionHistory'])
    for k in ('retainedMovementPlans','physicalPlans'):
        report[k]={i:v for i,v in d[k].items() if i in keys}
    persist_plans(reference,report)
    assert len(retained_plans(base,[report]))==len(base)
    folder=root/'carry'
    folder.mkdir(exist_ok=True)
    save(folder/'base.json',reference)
    save(folder/'base.coverage.json',report)

def prepare(group):
    folder=root/group
    d=coverage(folder)
    published=(folder/'library.json').exists()
    prior=rows(read(root/'one/library.json')) if group=='two' and (root/'one/library.json').exists() else base
    if published:
        library=rows(read(folder/'library.json'))
        assert library[:len(prior)]==prior
    else:
        assert read(folder/'checkpoint.json')['reviewStatus']=='FAILED'
        assert '50%' in (folder/'run.log').read_text()[-2000:]
        if group=='one':carry(d)
    selected=read(folder/'selection.json')['selection']
    assert [r['name'] for r,_ in selected]==d['selected']
    decisions=d['publicationDecisions']
    observed={}
    for file in ('source.json','planning.json'):
        doc=read(folder/file)
        for r in doc['sourceExerciseDefinitions']+rows(doc):
            observed[_candidate_key(r)]=r
    for r in [x['definition'] for x in d.get('reviewQueue',[])]+(library[len(prior):] if published else []):
        observed[_candidate_key(r)]=r
    pool=[]
    for c,plan in selected:
        r=observed[_candidate_key(c)]
        key=r['id']
        status=decisions.get(key,'EARLY')
        data=entry(r,(plan or {}).get('cues',{}))
        fallback=data!=entry(r)
        assert not (status=='PASS' and fallback)
        pool.append(dict(id=key,status=status,usedDraft=fallback,entry=data))
    assert set(decisions)<={r['id'] for r in pool}
    if published: assert {r['id'] for r in library[len(prior):]}=={k for k,v in decisions.items() if v=='PASS'}
    random.Random(28794+len(pool)).shuffle(pool)
    blind=[]
    for i,r in enumerate(pool,1 if group=='one' else 1001):
        r['n']=i
        blind.append(dict(n=i,**r.pop('entry')))
    save(root/(group+'.json'),blind)
    save(root/(group+'_mapping.json'),pool)
    save(root/(group+'_comparison.json'),[dict(n=-i,**entry(r)) for i,r in enumerate(prior,1)])
    print(group,len(prior),len(pool),published,Counter(r['status'] for r in pool),'drafts',sum(r['usedDraft'] for r in pool))

def mix(groups,label):
    unique={}
    mapping=[]
    for group in groups:
        for record in read(root/(group+'.json')):
            orig=record.pop('n')
            key=json.dumps(record,sort_keys=True)
            unique[key]=record
            mapping.append((group,orig,key))
    keys=list(unique)
    random.Random(7391).shuffle(keys)
    save(root/(label+'.json'),[dict(n=i,**unique[key]) for i,key in enumerate(keys,1)])
    save(root/(label+'_mapping.json'),[dict(n=keys.index(key)+1,group=g,original=n) for g,n,key in mapping])

if __name__=='__main__':
    import sys
    group=sys.argv[1]
    prepare(group)
    if group=='one':
        save(root/'previous.json',[dict(r,n=r['n']+2000) for r in read(previous/'blind.json')])
        mix(['previous','one'],'mixed')
