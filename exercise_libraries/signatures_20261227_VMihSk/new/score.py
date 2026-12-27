"""Join classifications to frozen definitions only after independent review."""
from blind import read,save,project,root
from benchmark import decisions
from collections import Counter
from workout_generator_pkg.interactive_shell import _load_exercise_library_payload
from workout_generator_pkg.library_profiles import validate_profile
from exercise_library_generator_pkg.discovery import selection_key
library=read('library.json')
rows=library['exerciseDefinitions']
items={x['id']:x for k in ('equipments','accessoryEquipments') for x in library[k]}
assert [r['id'] for r in _load_exercise_library_payload(str(root/'library.json'))['exerciseDefinitions']]==[r['id'] for r in rows]
for r in rows:validate_profile(r['planningProfile'],r,items)
report=read('report.json')
inputs=read('blind.json')
assert inputs==list(project(library))
prior=read('../../coverage_20261227_aeUkdU/broader/library.json')
second=read('../../generalization_20261227_WtAeEw/library.json')
third=read('../../holdout_20261227_P0beBs/library.json')
fourth=read('../../adjudication_20261227_WmkuFM/live/library.json')
refs=list(project(prior))+list(project(second))+list(project(third))+list(project(fourth))
assert [dict(r,n=i) for i,r in enumerate(refs,1)]==read('combined.json')
keys={selection_key(r,items) for r in prior['exerciseDefinitions']+second['exerciseDefinitions']+third['exerciseDefinitions']+fourth['exerciseDefinitions']}
ordered=sorted(rows,key=lambda x:(items[x['equipmentId']]['name'] if x['equipmentId'] else '',x['name']))
numbers={r['id']:i for i,r in enumerate(ordered,1)}
def indexed(file):
    values=read(file+'.json')
    result={r['n']:r for r in values}
    assert len(result)==len(values)==len(rows) and set(result)==set(numbers.values()),file
    return result
labels=indexed('final')
novel=indexed('novelty')
for a in labels.values():
    assert a['verdict'] in ('ok','issue','uncertain') and a['reason']
    if a.get('duplicateOf'):assert a['duplicateOf'] in labels and a['duplicateOf']!=a['n']
for a in novel.values():
    assert a['status'] in ('new','repeat','uncertain')
    if a['status']=='repeat':assert 1<=a['ref']<=len(read('combined.json'))
stages={k:{numbers[x['id']]:x for x in decisions(rows,report[k])} for k in ('execution','catalogueReview')}
audit=[]
for r,b in zip(ordered,inputs,strict=True):
    i=b['n']
    audit.append(dict(**b,id=r['id'],label=labels[i],novelty=novel[i],sameSetupKey=selection_key(r,items) in keys,
        **{k:dict(status=t[i]['status'],reasons=t[i]['reasons'],duplicateOf=numbers.get(t[i].get('duplicateOf'))) for k,t in stages.items()}))
def metrics(batch,key):
    c=Counter((r['label']['verdict'],r[key]['status']!='PASS') for r in batch)
    tp,fn,fp,tn=[c[x,y] for x in ['issue','ok'] for y in [True,False]]
    return dict(n=len(batch),caught=tp,missed=fn,falseAlarms=fp,cleared=tn,uncertainFlagged=c['uncertain',True],
        uncertainPassed=c['uncertain',False],recall=tp/(tp+fn) if tp+fn else None,precision=tp/(tp+fp) if tp+fp else None)
summary={g:{k:metrics([r for r in audit if g=='all' or r['novelty']['status']==g],k) for k in stages}
    for g in ['all','new','repeat','uncertain']}
summary['sameSetupKey']=sum(r['sameSetupKey'] for r in audit)
summary['statuses']=Counter(r['catalogueReview']['status'] for r in audit)
summary['missed']=[r['name'] for r in audit if r['label']['verdict']=='issue' and r['catalogueReview']['status']=='PASS']
summary['falseAlarms']=[r['name'] for r in audit if r['label']['verdict']=='ok' and r['catalogueReview']['status']!='PASS']
save('audit.json',audit)
save('scores.json',summary)
print(summary)
