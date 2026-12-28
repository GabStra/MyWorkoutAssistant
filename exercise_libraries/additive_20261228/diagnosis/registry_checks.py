"""Obtain only previously unasked action checks, without labels or decisions."""
from pathlib import Path
import json
import time
import httpx
from exercise_library_generator_pkg import generator, movement_identity as identity
from workout_generator_pkg.llm_config import build_llm_client, resolve_llm_endpoint

folder = Path(__file__).parent
dest = folder/'registry_checks.json'
assert not dest.exists()
endpoint = resolve_llm_endpoint()
assert (endpoint.base_url, endpoint.model) == ('https://opencode.ai/zen/go/v1', 'deepseek-v4.1-flash')
calls = []
output = {}
started = time.monotonic()
with build_llm_client(http_client=httpx.Client(timeout=150, event_hooks={'request':[lambda req:calls.append(1)]})) as client:
    def call(messages):
        return generator.json_call_chat_max_with_loading(client, messages, 'Comparing movement proposals', show_loading=False)

    for name, path, source, pool in [
            ('additive','additive_20261228','library.coverage','planning'),
            ('fresh','blind_additive_20261228','checkpoint.coverage','planning'),
            ('cold','full_cold_20261228/final','library.coverage','planning'),
            ('replay','extraction_20261228/evidence','updated_report','updated_rows')]:
        def read(stem):
            return json.loads((folder.parents[1]/path/(stem+'.json')).read_text())
        d, rows = read(source), read(pool)
        if isinstance(rows, dict):
            rows = rows['exerciseDefinitions']
        plans, evidence = d['movementPlans'], d['physicalIdentities']
        pending = []
        for row in rows:
            key = row['id']
            plan = plans.get(key, {})
            if plan.get('source') != 'solver' or not evidence.get(key):
                continue
            reasons = identity.discrepancies(row, plan, evidence[key])
            if {'actions','planes'}.intersection(reasons.keys()-d.get('metadataChecks',{}).get(key,{}).keys()):
                pending.append(row)
        print(name,len(pending),flush=True)
        checks = identity.audit(pending, plans, evidence, call, 5)
        output[name] = {k:{f:v for f,v in fields.items() if f in ('actions','planes')
                           and f not in d.get('metadataChecks',{}).get(k,{})} for k,fields in checks.items()}
dest.write_text(json.dumps(dict(model=endpoint.model, provider=endpoint.base_url, calls=len(calls),
                                seconds=time.monotonic()-started,checks=output),indent=2)+'\n')
