from prepare import *
from workout_generator_pkg.exercise_naming import setup_name_key
from workout_generator_pkg.interactive_shell import _load_exercise_library_payload
from exercise_library_generator_pkg.incremental import Update, persist_plans
def label(name):
    data=read(root/(name+'.json'))
    assert len({r['n'] for r in data})==len(data)
    for r in data:
        assert r['verdict'] in {'ok','issue','uncertain','incomplete'}
        assert r['verdict']=='ok' or r['reason']
        assert isinstance(r['target'],str)
    return {r['n']:r for r in data}
blind={r['n']:r for r in read(root/'review_input.json')}
assert read(root/'blind.json')==read(root/'review_input.json')
a,b=label('first'),label('second')
assert a.keys()==b.keys()==blind.keys()
disputes=[r for k,r in blind.items() if a[k]['verdict']!=b[k]['verdict'] or bool(a[k]['target'])!=bool(b[k]['target'])]
save(root/'disputes.json',disputes)
if disputes and not (root/'third.json').exists():
    print('Third readings needed', len(disputes));exit()
t=label('third') if disputes else {}
assert set(t)=={r['n'] for r in disputes}
lib=read(root/'library.json')
d=read(root/'library.coverage.json')
stats=read(root/'stats.json')
requests=[json.loads(line) for line in (root/'requests.jsonl').read_text().splitlines()]
assert sorted(x['i'] for x in requests)==list(range(1,stats['requests']+1))
assert Counter(str(x['status']) for x in requests)==stats['statuses']
assert Counter(x['prompt'] for x in requests)==stats['prompts']
assert len(rows(_load_exercise_library_payload(str(root/'library.json'),gear)))==len(rows(lib))
previous=read(baseline.parent/'audit.json')
seen={json.dumps(r['identity']) for g in ('saved','cold') for r in previous[g]}
selected=read(root/'selection.json')['selection']
def identity(r):
    return json.dumps([setup_name_key(r['name'],items.get(r.get('equipmentId'),{}).get('type')),r['exerciseType'],r.get('equipmentId'),sorted(r['requiredAccessoryEquipmentIds'])])
seen_by_name={r['name']:identity(r) in seen for r,_ in selected}
assert len(seen_by_name)==len(selected)
audit=[]
for r in read(root/'mapping.json'):
    k=r['n']
    votes=[a[k],b[k]]+([t[k]] if k in t else [])
    v,count=Counter(x['verdict'] for x in votes).most_common(1)[0]
    if count<2:v='uncertain'
    reasons=[x['reason'] for x in votes if x['verdict']==v and x['reason']]
    targets=[x['target'] for x in votes if x['target']]
    q=blind[k]
    audit.append(dict(**r,**{f:y for f,y in q.items() if f!='n'},seen=seen_by_name[q['name']],verdict=v,
                      reason='' if v=='ok' else ' / '.join(reasons or [x['reason'] for x in votes if x['reason']]),
                      target=targets[0] if len(targets)>=2 else '',votes=votes))
save(root/'audit.json',audit)
print('time and calls',stats['seconds'],stats['requests'],stats['statuses'])
print(Counter((r['status'],r['verdict']) for r in audit))
print('target concerns',[r['name'] for r in audit if r['target']])
print('seen',Counter((r['seen'],r['status']) for r in audit))
