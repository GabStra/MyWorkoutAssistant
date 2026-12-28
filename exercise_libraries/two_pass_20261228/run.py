"""Measure the production CLI without changing its prompts, routing or responses."""
import sys,json,time,threading,httpx
from pathlib import Path
from unittest.mock import patch
from collections import Counter
from exercise_library_generator_pkg import generator as g
from workout_generator_pkg.llm_config import resolve_llm_endpoint
folder=Path(__file__).parent.resolve()
assert sys.argv[1] in ('one','two')
root=folder/sys.argv[1]
from exercise_library_generator_pkg import planning_profiles as pp
response=pp._response
def retry(*args,**kwargs):
    for attempt in range(3):
        try:return response(*args,**kwargs)
        except ValueError as exc:
            if attempt==2 or 'Planning review must cover' not in str(exc):raise
            print('Retrying malformed planning slots',flush=True)
pp._response=retry
e=resolve_llm_endpoint()
assert (e.base_url,e.model)==('https://opencode.ai/zen/go/v1','deepseek-v4.1-flash')
gear=json.loads((folder/'equipment.json').read_text())
assert all(gear[k]==json.loads((folder.parent/'extraction_20261228/resume/midcheck.json').read_text())[k] for k in gear)
assert not any((root/k).exists() for k in ('cache','library.json','requests.jsonl','checkpoint.json'))
base=folder.parent/'full_cold_20261228/architecture/after/reference.json'
reference=json.loads(base.read_text())['exerciseDefinitions']
if root.name=='two':
    base=folder/'one/library.json'
    if not base.exists():base=folder/'carry/base.json'
prior=json.loads(base.read_text())
assert len(reference)==145 and prior['exerciseDefinitions'][:145]==reference
assert all(prior[k]==gear[k] for k in gear)
from exercise_library_generator_pkg.incremental import Update
assert len(Update(prior,gear).retained)==len(prior['exerciseDefinitions'])
sys.argv=['exercise_library_generator.py','--base-library',str(base),'--equipment-file',str(folder/'equipment.json'),'--skip-capabilities','--structured-discovery','--output-file',str(root/'library.json'),'--review-checkpoint-file',str(root/'checkpoint.json'),'--inventory-cache-dir',str(root/'cache'),'--max-workers','7','--audit-passes','1']
for source in (('full_cold_20261228/final/library.json','extraction_20261228/resume/library.json') if root.name=='one' else ()):
    sys.argv.extend(['--discovery-archive',str(folder.parent/source)])
send=httpx.Client.send
save=g._save_library_atomic
lock=threading.Lock()
calls=Counter()
statuses=Counter()
start=time.monotonic()
def elapsed():return round(time.monotonic()-start,3)
def measured(self,request,*args,**kwargs):
    if not request.url.path.endswith('/chat/completions'):
        return send(self,request,*args,**kwargs)
    data=json.loads(request.content)
    assert str(request.url).startswith(e.base_url+'/') and data['model']==e.model
    prompt=str(data['messages'][0]['content'])[:48]
    with lock:
        calls[prompt]+=1
        i=sum(calls.values())
        if i%50==0:print('Requests',i,'seconds',elapsed(),flush=True)
    t=elapsed()
    status='error'
    try:
        result=send(self,request,*args,**kwargs)
        status=result.status_code
        return result
    finally:
        with lock:
            statuses[str(status)]+=1
            with (root/'requests.jsonl').open('a') as f:
                print(json.dumps(dict(i=i,prompt=prompt,start=t,end=elapsed(),status=status)),file=f)
best=0
def snapshot(payload,path):
    global best
    result=save(payload,path)
    if Path(path).name=='checkpoint.json':
        if payload.get('discoverySnapshot') and not (root/'selection.json').exists():
            save(payload['discoverySnapshot'],root/'selection.json')
        if payload.get('sourceExerciseDefinitions') and payload.get('reviewStatus')=='PENDING':
            save(payload,root/'source.json')
        rows=payload.get('exerciseDefinitions',[])
        count=sum(bool((r.get('planningProfile') or {}).get('inferred')) for r in rows)
        if count and count>=best and payload.get('reviewStatus')=='PENDING':
            best=count
            save(payload,root/'planning.json')
    return result
try:
    with patch.object(httpx.Client,'send',measured),patch.object(g,'_save_library_atomic',snapshot):
        g.main()
finally:
    save(dict(seconds=elapsed(),requests=sum(calls.values()),prompts=calls,statuses=statuses,model=e.model,provider=e.base_url,argv=sys.argv),root/'stats.json')
