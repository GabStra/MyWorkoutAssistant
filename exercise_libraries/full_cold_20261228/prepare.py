"""Generate a blind, shuffled pool. Never expose source, verdict, plan or IDs to reviewers."""
import json, random, sys
from pathlib import Path
from collections import Counter
from workout_generator_pkg.exercise_naming import setup_name_key
root=Path(__file__).parent
old=root.parent/'extraction_20261228'
def read(p):return json.loads(p.read_text())
def save(p,data):p.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')
equip=read(root/'equipment.json')
items={x['id']:x for group in equip.values() for x in group}
def setup(row):
    return [setup_name_key(row['name'],items.get(row.get('equipmentId'),{}).get('type')),row['exerciseType'],
            row.get('equipmentId'),sorted(row.get('requiredAccessoryEquipmentIds',()))]
def literal(row):
    return (row['name'],*setup(row)[1:3],tuple(setup(row)[3]))
def cohort(rows,source,d):
    result=[]
    assert len({literal(r) for r in rows})==len(rows)
    reviewed={literal(r) for r in rows}
    assert set(d['publicationDecisions'])=={r['id'] for r in rows}
    for r in rows+[s for s in source if literal(s) not in reviewed]:
        k=r['id']
        status=d['publicationDecisions'].get(k,'EARLY')
        f=(r.get('planningProfile') or {}).get('inferred',{})
        raw=d.get('physicalPlans',{}).get(k,{}).get('cues',{})
        fallback=any(not f.get(field) and raw.get(field) for field in ('setupCue','executionCue'))
        if status=='PASS':assert f.get('setupCue') and f.get('executionCue')
        entry=dict(name=r['name'],equipment=[items[x]['name'] for x in [r.get('equipmentId'),*sorted(r['requiredAccessoryEquipmentIds'])] if x],
                   tracking=r['exerciseType'],setup=f.get('setupCue') or raw.get('setupCue',''),
                   execution=f.get('executionCue') or raw.get('executionCue',''),primary=sorted(r['muscleGroups']))
        result.append(dict(id=k,status=status,setup=setup(r),entry=entry,rawCue=bool(fallback)))
    assert len(result)==len(source),(len(result),len(source))
    return result
def full(path,check):
    d=read(path/'library.coverage.json')
    lib=read(path/'library.json')
    rows=lib['exerciseDefinitions']+[x['definition'] for x in d['reviewQueue']]
    present={r['id'] for r in rows}
    rows.extend(r for r in check['exerciseDefinitions'] if r['id'] not in present)
    assert all(r['id'] in d['publicationDecisions'] and d['publicationDecisions'][r['id']]=='PASS' for r in lib['exerciseDefinitions'])
    return cohort(rows,check['sourceExerciseDefinitions'],d)
def prior():
    check=read(old/'resume/midcheck.json')
    return {'saved':full(old/'resume',check),'replay':cohort(read(old/'evidence/updated_rows.json'),check['sourceExerciseDefinitions'],read(old/'evidence/updated_report.json'))}
if __name__=='__main__':
    data=prior()
    if 'pre' in sys.argv:
        d=read(root/'final/planning.json')
        data['cold']=cohort(d['exerciseDefinitions'],d['sourceExerciseDefinitions'],dict(d,publicationDecisions={r['id']:'PENDING' for r in d['exerciseDefinitions']}))
    elif 'check' not in sys.argv:data['cold']=full(root/'final',read(root/'final/planning.json'))
    pool={json.dumps(r['entry'],sort_keys=True):r['entry'] for group in data.values() for r in group}
    keys=list(pool)
    random.Random(127028).shuffle(keys)
    ids={k:i for i,k in enumerate(keys,1)}
    blind=[dict(n=ids[k],**pool[k]) for k in keys]
    for name,group in data.items():
        for r in group:r['n']=ids[json.dumps(r.pop('entry'),sort_keys=True)]
        print(name,len(group),Counter(r['status'] for r in group),'raw',sum(r['rawCue'] for r in group))
    print('distinct',len(keys),'incomplete',sum(not (r['setup'] and r['execution']) for r in blind))
    if 'check' not in sys.argv:
        save(root/'mapping.json',data)
        save(root/'blind.json',blind)
        for i in range(3):save(root/f'blind_{i}.json',blind[i::3])
