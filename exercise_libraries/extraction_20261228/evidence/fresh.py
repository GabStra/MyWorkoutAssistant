"""One discovery page per equipment scope. No previous catalogue or response cache."""
import httpx, json, time
from pathlib import Path
from unittest.mock import patch
from functools import partial
from collections import Counter
from exercise_library_generator_pkg import generator as g, structured_discovery as sd
from exercise_library_generator_pkg.movement_trace import TraceReader
from workout_generator_pkg.llm_config import build_llm_client,resolve_llm_endpoint
root=Path(__file__).parent
gear=json.loads((root.parent.parent/'full_inventory_20261227/equipment.json').read_text())
ep=resolve_llm_endpoint()
assert (ep.base_url,ep.model)==('https://opencode.ai/zen/go/v1','deepseek-v4.1-flash')
out=root/'recheck'
out.mkdir(exist_ok=True)
calls=[]
start=time.monotonic()
def count(req):
    calls.append(json.loads(req.content)['messages'][0]['content'][:40])
    if len(calls)%25==0:print('Requests',len(calls),round(time.monotonic()-start),flush=True)
def save(snapshot):
    g._save_library_atomic(snapshot,out/'checkpoint.json')
report={}
with build_llm_client(http_client=httpx.Client(event_hooks={'request':[count]},timeout=180)) as client, patch.object(sd,'prioritize',partial(sd.prioritize,limit=10)):
    try:
        library=g.generate_exercise_library(client,gear,structured_discovery=True,use_catalogue=False,max_workers=12,
            coverage_report=report,inventory_cache=g.InventoryCache(out/'cache',[ep.base_url,ep.model]),audit_passes=0,
            trace_call=TraceReader(client),identity_call=g.json_call_chat_max_with_loading,
            semantic_review_call=g.json_call_chat_max_with_loading,review_checkpoint_callback=save,
            planning_calls=(g.json_call_chat_max_with_loading,g._fast_review))
        g._save_library_atomic(library,out/'library.json')
        print('Published',len(library['exerciseDefinitions']))
    finally:
        g._save_library_atomic(report,out/'coverage.json')
        (out/'stats.json').write_text(json.dumps(dict(seconds=time.monotonic()-start,requests=len(calls),prompts=Counter(calls)),indent=2))
