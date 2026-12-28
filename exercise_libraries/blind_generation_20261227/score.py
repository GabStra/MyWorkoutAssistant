from blind import read,save,root,project
from collections import Counter
import hashlib
from benchmark import decisions
from workout_generator_pkg.interactive_shell import _load_exercise_library_payload
from workout_generator_pkg.library_profiles import validate_profile
for p,h in read('freeze.json').items():assert hashlib.sha256((root/p).read_bytes()).hexdigest()==h
prev='../adjudication_20261227_WmkuFM/live/'
assert read(prev+'settings.json')==read('settings.json')
lib=read('library.json')
rows=lib['exerciseDefinitions']
assert rows==read('definitions.json')
loaded=_load_exercise_library_payload(str(root/'library.json'))['exerciseDefinitions']
for raw,loaded_row in zip(rows,loaded,strict=True):
    assert raw.items()<=loaded_row.items() and loaded_row.keys()-raw.keys() <= {'trainingMuscles','reviewedExerciseFamily','programmingDemands'}
items={x['id']:x for k in ('equipments','accessoryEquipments') for x in lib[k]}
for r in rows: validate_profile(r['planningProfile'],r,items)
assert list(project(lib))==read('blind.json')
old=read(prev+'audit.json')
assert [{k:x[k] for k in y} for x,y in zip(old,read('reference.json'),strict=True)]==read('reference.json')
report=read('report.json')
def join(batch,results):
    byid={r['id']:r for r in results}
    assert len(batch)==len(results)==len(byid)
    for r in batch:
        v=byid[r['id']]
        r['review']={k:v[k] for k in ['status','reasons']}
join(old,read('../linkage_20261227/live.json'))
ordered=sorted(rows,key=lambda x:(items[x['equipmentId']]['name'] if x['equipmentId'] else '',x['name']))
audit=[dict(x,id=r['id'],label=v,match=m) for x,r,v,m in zip(read('blind.json'),ordered,read('final.json'),read('overlap.json'),strict=True)]
join(audit,decisions(rows,report['catalogueReview']))
def stats(batch):
    c=Counter((r['label']['verdict'],r['review']['status']!='PASS') for r in batch)
    tp,fn,fp,tn=[c[x,y] for x in ('issue','ok') for y in (True,False)]
    return dict(total=len(batch),ok=tn+fp,issue=tp+fn,uncertain=c['uncertain',True]+c['uncertain',False],caught=tp,missed=fn,falseAlarms=fp,cleared=tn,uncertainFlagged=c['uncertain',True],precision=tp/(tp+fp) if tp+fp else None,recall=tp/(tp+fn) if tp+fn else None)
refs={m['ref'] for m in read('overlap.json') if m['status']=='repeat'}
possible={m['ref'] for m in read('overlap.json') if m['status']=='uncertain'}-refs
lost=[r for r in old if r['n'] not in refs|possible]
usage=read('usage.json')
summary=dict(previous=stats(old),fresh=stats(audit),byMatch={s:stats([x for x in audit if x['match']['status']==s]) for s in ['new','repeat','uncertain']},
    retained=len(refs),possible=len(possible),lost=len(lost),lostOk=sum(r['label']['verdict']=='ok' for r in lost),
    agreement=sum(x['verdict']==y['verdict'] for x,y in zip(read('a.json'),read('b.json'))),
    requests=Counter(u[0] for u in usage),unique=len({u[1] for u in usage}),previousRequests=read('../linkage_20261227/generation.json')['live']['requests']+read('../linkage_20261227/cost.json')['live']['requests'])
save('audit.json',audit)
save('summary.json',summary)
print(summary)
for x in audit:
    if x['review']['status']!='PASS':print(x['n'],x['name'],x['label']['verdict'],str(x['review']['reasons'])[:170])
