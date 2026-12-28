"""Measure the production CLI without changing its prompts, routing or responses."""
import sys,json,time,threading,httpx
from pathlib import Path
from unittest.mock import patch
from collections import Counter
from exercise_library_generator_pkg import generator as g
from workout_generator_pkg.llm_config import resolve_llm_endpoint
root=Path(__file__).parent.resolve()
e=resolve_llm_endpoint()
assert (e.base_url,e.model)==('https://opencode.ai/zen/go/v1','deepseek-v4.1-flash')
gear=json.loads((root/'equipment.json').read_text())
assert all(gear[k]==json.loads((root.parent/'extraction_20261228/resume/midcheck.json').read_text())[k] for k in gear)
assert not (root/'library.json').exists()
prior=json.loads((root/'recovery/stats.json').read_text())
from exercise_library_generator_pkg import planning_profiles as pp
response=pp._response
def retry(*args,**kwargs):
    for attempt in range(3):
        try:return response(*args,**kwargs)
        except ValueError as exc:
            if attempt==2 or 'Planning review must cover' not in str(exc):raise
            print('Retrying malformed planning slots',flush=True)
pp._response=retry
sys.argv=['exercise_library_generator.py','--equipment-file',str(root/'equipment.json'),'--skip-capabilities','--structured-discovery','--output-file',str(root/'library.json'),'--review-checkpoint-file',str(root/'checkpoint.json'),'--inventory-cache-dir',str(root/'cache'),'--max-workers','12','--audit-passes','1']
send=httpx.Client.send
save=g._save_library_atomic
lock=threading.Lock()
calls=Counter(prior["prompts"])
statuses=Counter(prior["statuses"])
start=time.monotonic()-(time.time()-(root/"stats.json").stat().st_mtime+prior["seconds"])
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
best=118
def snapshot(payload,path):
    global best
    result=save(payload,path)
    if Path(path).name=='checkpoint.json':
        rows=payload.get('exerciseDefinitions',[])
        count=sum(bool((r.get('planningProfile') or {}).get('inferred')) for r in rows)
        if count and count>=best and payload.get('reviewStatus')=='PENDING':
            best=count
            save(payload,root/'planning.json')
    return result
try:
    with patch.object(httpx.Client,'send',measured),patch.object(g,'_save_library_atomic',snapshot):
        sys.argv+=['--resume-planning-from',str(root/'recovery/planning.json')]
        g.main()
finally:
    save(dict(seconds=elapsed(),requests=sum(calls.values()),prompts=calls,statuses=statuses,model=e.model,provider=e.base_url,argv=sys.argv),root/'stats.json')
