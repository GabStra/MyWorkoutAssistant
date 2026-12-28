"""Measure title extraction with all cue evidence fixed and no title cache."""
import httpx,json,time
from pathlib import Path
from collections import Counter
from exercise_library_generator_pkg import generator as g,movement_identity as identity
from workout_generator_pkg.llm_config import build_llm_client,resolve_llm_endpoint
root=Path(__file__).parent
def read(n):return json.loads((root.parent/n).read_text())
d=read('resume/midcheck.json')
items=g._all_equipment_items(d)
labels=read('blind_audit.json')['byId']
report=read('plan_benchmark/revised_decisions.json')
rows=[r for r in d['exerciseDefinitions'] if r['id'] in report['movementPlans']]
e=resolve_llm_endpoint()
assert (e.base_url,e.model)==('https://opencode.ai/zen/go/v1','deepseek-v4.1-flash')
results=[]
with build_llm_client(http_client=httpx.Client(event_hooks={'request':[lambda req:calls.append(1)]},timeout=120)) as client:
 for trial in range(3):
  calls=[]; start=time.monotonic()
  evidence=identity.requirements(rows,items,report,client,8,None)
  hits={k:identity.requirement_gaps(v) for k,v in evidence.items() if identity.requirement_gaps(v)}
  print(trial,len(calls),[(labels.get(k,{}).get('name'),labels.get(k,{}).get('verdict')) for k in hits])
  results.append(dict(evidence=evidence,gaps=hits,seconds=time.monotonic()-start,calls=len(calls)))
  (root/'transfer.json').write_text(json.dumps(results,indent=2))
