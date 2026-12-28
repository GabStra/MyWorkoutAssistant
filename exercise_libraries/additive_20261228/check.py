from prepare import *
from exercise_library_generator_pkg import generator as g
import sys
doc=read(root/'attempt1/checkpoint.json')
def compare(frame,event,arg):
    if event=='exception' and frame.f_code==g.generate_exercise_library.__code__ and 'selection checks' in str(arg[1]):
        d=frame.f_locals
        prior={g._candidate_key(r):r for r,p in d['frozen']['selection']}
        now={g._candidate_key(r):r for r in d['candidates']}
        print(len(prior),len(now),list(prior.keys())==list(now.keys()))
        print('lost', list(prior.keys()-now.keys())[:3],'added',list(now.keys()-prior.keys())[:3])
        diffs=[{k:(r.get(k),now[key].get(k)) for k in set(r)|set(now[key]) if r.get(k)!=now[key].get(k)} for key,r in prior.items() if key in now and r!=now[key]]
        print('diffs',len(diffs),str(diffs[:2])[:450])
    return compare
sys.settrace(compare)
def stop(*args,**kwargs):raise RuntimeError('No live calls')
try:
    g.generate_exercise_library(None,gear,base_library=read(baseline/'after/reference.json'),structured_discovery=True,previous_plans={},resume_planning_from=doc,planning_calls=(stop,stop),inventory_call=stop,chat_call=stop,reasoner_call=stop,max_workers=1)
except Exception as exc:print(str(exc)[:280])
