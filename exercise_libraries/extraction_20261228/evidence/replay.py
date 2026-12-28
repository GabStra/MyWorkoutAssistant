"""Re-run publication on all 204 saved inputs. Use an isolated copy of the pre-benchmark cache."""
import sys,json, time, httpx, shutil, tempfile
from pathlib import Path
from collections import Counter
from exercise_library_generator_pkg import generator as g, movement_identity as identity, movement_cycle as cycle
from exercise_library_generator_pkg import movement_trace as trace, spatial, publication, planning_profiles as pp
from exercise_library_generator_pkg.structured_discovery import missing_evidence, bind_profiles
from exercise_library_generator_pkg.physical_requirements import issues
from exercise_library_generator_pkg.movement_contract import equipment_checks
from exercise_library_generator_pkg.plan_metadata import record_plans
from workout_generator_pkg.llm_config import build_llm_client,resolve_llm_endpoint
from workout_generator_pkg.library_profiles import validate_profile
root=Path(__file__).parent
def read(name):return json.loads((root.parent/(name+'.json')).read_text())
d=read('resume/midcheck')
base=read('resume/library.coverage')
rev=read('plan_benchmark/after')
plans=base['physicalPlans']
gear={k:d[k] for k in ('equipments','accessoryEquipments')}
items=g._all_equipment_items(gear)
replace={r['id']:r for r in rev['library']['exerciseDefinitions']}
assert replace.keys()==plans.keys()
if len(sys.argv)>1:
 refresh=read('evidence/refresh')
 plans.update(refresh['physicalPlans'])
 replace.update({r['id']:r for r in refresh['library']['exerciseDefinitions']})
rows=[replace.get(r['id'],r) for r in d['exerciseDefinitions']]
assert len(rows)==204
report=dict(physicalPlans=plans)
active=[]
for row in rows:
 k=row['id']
 pp._reconcile(row['planningProfile'],plans.get(k))
 gaps=issues(row,gear)
 conflicts=equipment_checks(row,items,pending=gaps)
 if k in plans:
  gaps+=missing_evidence(row,plans[k],gear)
 else:
  gaps += [f for f,v in base['cueReviews'][k].items() if v!='ok']
 if gaps or conflicts:
  publication.record(report,row,'REJECT' if conflicts else 'REVIEW',conflicts+gaps)
 else: active.append(row)
bind_profiles(dict(gear,exerciseDefinitions=rows),plans)
record_plans(active,plans,report)
print('eligible',len(active))
e=resolve_llm_endpoint()
assert (e.base_url,e.model)==('https://opencode.ai/zen/go/v1','deepseek-v4.1-flash')
calls=[]
def count(req):
 calls.append(json.loads(req.content)['messages'][0]['content'][:40])
 if len(calls)%25==0:print(len(calls),round(time.monotonic()-start),flush=True)
frozen=Path(tempfile.mkdtemp())/'receipts'
shutil.copytree(Path(sys.argv[1]) if len(sys.argv)>1 else root.parent/'cache',frozen)
cache=g.InventoryCache(frozen,[e.base_url,e.model])
with build_llm_client(http_client=httpx.Client(event_hooks={'request':[count]},timeout=150)) as client:
 start=time.monotonic()
 reader=trace.TraceReader(client)
 traces=cycle.collect(active,report,reader,10,cache)
 print('traces',len(traces),len(calls))
 def compare(messages):return g.json_call_chat_max_with_loading(client,messages,'Comparing movement proposals',show_loading=False)
 identity.prepare(active,[],items,report,traces,client,compare,10,cache)
 report['spatialReadings']=spatial.read(active,client,10,cache)
 report['spatialChecks']=spatial.verify(spatial.disputed(active,items,report),client,10,cache)
 publication.screen(active,[],items,report,traces,verify=lambda group:trace.collect(group,reader,10,prompt=trace._VERIFY))
 stats=dict(seconds=time.monotonic()-start,calls=len(calls),prompts=Counter(calls))
assert report['publicationDecisions'].keys()==base['publicationDecisions'].keys()
for row in rows:validate_profile(row['planningProfile'],row,items)
for name,value in [('rows',rows),('report',report),('stats',stats),('traces',traces)]:
 (root/(('updated_' if len(sys.argv)>1 else '')+name+'.json')).write_text(json.dumps(value,indent=2))
print(stats,Counter(report['publicationDecisions'].values()))
