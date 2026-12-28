from pathlib import Path
import json,time,httpx
from workout_generator_pkg.llm_config import build_llm_client,resolve_llm_endpoint
from exercise_library_generator_pkg import generator as g,planning_profiles as pp
from exercise_library_generator_pkg.structured_discovery import resources,compile_cues
root=Path(__file__).parent
read=lambda n:json.loads((root/n).read_text())
d=read('report.json')
inputs=read('../resume/midcheck.json')
gear={k:inputs[k] for k in ('equipments','accessoryEquipments')}
fresh={}
blind=[]
items=g._all_equipment_items(gear)
for k,r in d['physicalPlans'].items():
 c=r['candidate']
 i=c['equipmentId']
 l,s=resources(gear,[i] if i else [])
 q=compile_cues(r['plan'],l,s)
 if r['cues']!=q:
  fresh[k]=dict(r,cues=q)
  blind.append(dict(n=100+len(blind),name=c['name'],gear=[items[x]['name'] for x in [i,*c['requiredAccessoryEquipmentIds']] if x],setup=q['setupCue'],execution=q['executionCue']))
(root/'refresh_blind.json').write_text(json.dumps(blind,indent=2))
rows=[r for r in inputs['exerciseDefinitions'] if r['id'] in fresh]
for row in rows:row.pop('planningProfile')
e=resolve_llm_endpoint()
assert (e.base_url,e.model)==('https://opencode.ai/zen/go/v1','deepseek-v4.1-flash')
calls=[]
verdicts={}
start=time.monotonic()
with build_llm_client(http_client=httpx.Client(event_hooks={'request':[lambda req:calls.append(1)]},timeout=150)) as client:
 library=pp.enrich_library(dict(gear,exerciseDefinitions=rows),client=client,calls=(g.json_call_chat_max_with_loading,g._fast_review),generated=True,physical_plans=fresh,max_workers=10,isolated_reviews=True,adjudications={},review_receipts=verdicts)
(root/'refresh.json').write_text(json.dumps(dict(library=library,physicalPlans=fresh,verdicts=verdicts,calls=len(calls),seconds=time.monotonic()-start),indent=2))
print(len(calls),time.monotonic()-start)
