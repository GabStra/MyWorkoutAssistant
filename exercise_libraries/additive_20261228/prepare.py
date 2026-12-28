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
if __name__=='__main__':
    lib=read(root/'library.json')
    d=read(root/'library.coverage.json')
    assert rows(lib)[:len(base)]==base
    assert len({r['id'] for r in rows(lib)})==len(rows(lib))
    new=rows(lib)[len(base):]
    assert len(new)==len(d['published'])
    assert not d.get('generationFailures')
    selected=read(root/'selection.json')['selection'] if d['selected'] else []
    assert [r['name'] for r,_ in selected]==d['selected']
    decisions=d.get('publicationDecisions',{})
    observed={}
    for file in ('source.json','planning.json'):
        if (root/file).exists():
            doc=read(root/file)
            for r in doc['sourceExerciseDefinitions']+rows(doc):
                observed[_candidate_key(r)]=r
    for r in [x['definition'] for x in d.get('reviewQueue',[])]+new:
        observed[_candidate_key(r)]=r
    pool=[]
    for c,plan in selected:
        r=observed[_candidate_key(c)]
        key=r['id']
        status=decisions.get(key,'EARLY')
        assert (status=='PASS')==(r in new)
        draft=(plan or {}).get('cues',{})
        data=entry(r,draft)
        fallback=data!=entry(r)
        assert not (status=='PASS' and fallback)
        pool.append(dict(id=key,status=status,usedDraft=fallback,entry=data))
    assert set(decisions)<={r['id'] for r in pool}
    random.Random(77941).shuffle(pool)
    blind=[]
    for i,r in enumerate(pool,1):
        r['n']=i
        blind.append(dict(n=i,**r.pop('entry')))
    save(root/'blind.json',blind)
    save(root/'mapping.json',pool)
    save(root/'comparison_set.json',[dict(n=-i,**entry(r)) for i,r in enumerate(base,1)])
    print('retained',len(base),'proposed',len(pool),'published',len(new),Counter(r['status'] for r in pool),'fallback',sum(r['usedDraft'] for r in pool))
