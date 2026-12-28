from pathlib import Path
from collections import Counter
import json, hashlib
from workout_generator_pkg.library_profiles import validate_profile
from workout_generator_pkg.interactive_shell import _load_exercise_library_payload
root=Path(__file__).parent
def read(p):return json.loads(p.read_text())
summary={}
for group in ('live','revised'):
    folder=root/group
    def load(f):return read(folder/(f+'.json'))
    for name,digest in load('freeze').items():assert hashlib.sha256((folder/name).read_bytes()).hexdigest()==digest
    data=load('library')
    rows=data['exerciseDefinitions']
    assert rows==load('definitions')
    items={x['id']:x for k in ('equipments','accessoryEquipments') for x in data[k]}
    loaded=_load_exercise_library_payload(str(folder/'library.json'))['exerciseDefinitions']
    for raw,app in zip(rows,loaded,strict=True):
        assert all(raw[k]==app[k] for k in raw if k not in ('muscleGroups','secondaryMuscleGroups','planningProfile'))
        assert set(raw['muscleGroups']+raw['secondaryMuscleGroups'])==set(app['muscleGroups']+app['secondaryMuscleGroups'])
        assert raw['planningProfile']['inferred']==app['planningProfile']['inferred']
        validate_profile(app['planningProfile'],app,items)
        validate_profile(raw['planningProfile'],raw,items)
    ordered=sorted(rows,key=lambda x:(items[x['equipmentId']]['name'] if x['equipmentId'] else '',x['name']))
    reviews={x['id']:x for x in load('report')['catalogueReview']}
    assert len(rows)==len(reviews)
    scores=Counter()
    out=['# '+group.title()+' generation','', '| # | Movement | Independent | Automated | Reason for independent decision |','|---:|---|---|---|---|']
    for r,x,v in zip(ordered,load('blind'),load('final'),strict=True):
        assert x['n']==v['n'] and x['name']==r['name']
        y=reviews[r['id']]
        scores[v['verdict'],y['status']!='PASS']+=1
        out.append(f"| {x['n']} | {x['name']} | {v['verdict']} | {y['status']} | {v['reason']} |")
    (folder/'audit.md').write_text('\n'.join(out)+'\n')
    summary[group]=dict(total=len(rows),requests=len(load('usage')),labels=Counter(x['verdict'] for x in load('final')),
                       caught=scores['issue',True],missed=scores['issue',False],falseAlarms=scores['ok',True])
    if group=='live':before={x['name'] for x in rows}
    else:
        after={x['name'] for x in rows}
        summary.update(gained=sorted(after-before),lost=sorted(before-after))
changes={}
for group in ('previous','fresh','holdout','live','blind','unseen'):
    base=root.parent/'load_roles_20261227'
    original=read(base/'live/revised-report.json')['catalogueReview'] if group=='unseen' else read(base/(group+'.json'))
    updated=read(root/(group+'.json'))
    assert [x['id'] for x in original]==[x['id'] for x in updated]
    changes[group]=dict(total=len(updated),changed=sum((x['status'],x.get('duplicateOf'))!=(y['status'],y.get('duplicateOf')) for x,y in zip(original,updated)))
summary['frozen']=changes
print(summary)
(root/'results.json').write_text(json.dumps(summary,indent=2))
