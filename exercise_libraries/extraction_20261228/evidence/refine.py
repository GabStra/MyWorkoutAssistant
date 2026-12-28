"""Re-evaluate disputed metadata with saved traces, identities and alternate readings fixed."""
import sys,json,time,httpx
from pathlib import Path
from collections import Counter
from exercise_library_generator_pkg import generator as g,movement_identity as identity,publication
from workout_generator_pkg.llm_config import build_llm_client,resolve_llm_endpoint
root=Path(__file__).parent/'initial'
read=lambda n:json.loads((root/(n+'.json')).read_text())
rows=read('rows')
d=read('report')
gear=json.loads((root.parent.parent/'resume/midcheck.json').read_text())
items=g._all_equipment_items(gear)
active=[r for r in rows if r['id'] in d['movementPlans']]
e=resolve_llm_endpoint()
assert (e.base_url,e.model)==('https://opencode.ai/zen/go/v1','deepseek-v4.1-flash')
calls=[]
cache=g.InventoryCache(Path(sys.argv[1]),[e.base_url,e.model])
start=time.monotonic()
with build_llm_client(http_client=httpx.Client(event_hooks={'request':[lambda req:calls.append(1)]},timeout=150)) as client:
 def compare(messages):return g.json_call_chat_max_with_loading(client,messages,'Comparing movement proposals',show_loading=False)
 d['metadataChecks']=identity.audit(active,d['movementPlans'],d['physicalIdentities'],compare,10,cache)
for field in ('publicationDecisions','publicationHolds'):
 d[field]={k:v for k,v in d[field].items() if k not in d['movementPlans']}
d['reviewQueue']=[x for x in d['reviewQueue'] if x['definition']['id'] not in d['movementPlans']]
publication.screen(active,[],items,d,read('traces'),verify=lambda _:d['cycleVerification'])
print(len(calls),time.monotonic()-start,Counter(d['publicationDecisions'].values()))
(root/'resolved.json').write_text(json.dumps(d,indent=2))
