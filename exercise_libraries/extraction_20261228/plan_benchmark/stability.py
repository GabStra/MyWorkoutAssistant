import json,time,sys,httpx
from pathlib import Path
from collections import Counter
from exercise_library_generator_pkg import generator as g,movement_identity as identity
from workout_generator_pkg.llm_config import build_llm_client,resolve_llm_endpoint
root=Path(__file__).parent
read=lambda path:json.loads(path.read_text())
d=read(root.parent/'resume/midcheck.json')
items=g._all_equipment_items(d)
labels=read(root.parent/'blind_audit.json')['byId']
report=read(root/'revised_decisions.json')
rows=[r for r in d['exerciseDefinitions'] if r['id'] in report['movementPlans']]
e=resolve_llm_endpoint()
assert (e.base_url,e.model)==('https://opencode.ai/zen/go/v1','deepseek-v4.1-flash')
results=[]
with build_llm_client() as client:
 for trial in range(3):
  evidence=report['titleRequirements'] if not trial else identity.requirements(rows,items,report,client,10,None)
  hits={k:identity.requirement_gaps(v) for k,v in evidence.items() if identity.requirement_gaps(v)}
  print(trial,[(labels.get(k,{}).get('name'),labels.get(k,{}).get('verdict')) for k in hits])
  results.append(dict(evidence=evidence,gaps=hits))
(root/'stability.json').write_text(json.dumps(results,indent=2))
