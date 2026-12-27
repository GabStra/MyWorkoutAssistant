from pathlib import Path
from plan_generate import generate
from exercise_library_generator_pkg.structured_discovery import additional_plans, reconstruct, assess_phases
from exercise_library_generator_pkg.plan_cues import compile_cues
out = Path(__file__).resolve().parent
generate.OUT = out
generate.CACHE = out / 'plan-cache'
generate.CACHE.mkdir(exist_ok=True, mode=0o700)
call = generate.make_call(generate.build_llm_client(max_retries=0), generate.resolve_llm_endpoint().model)
entries = {}
for item in generate.read(out/'equipment.json')['equipments']:
    for plan in additional_plans(item, {}):
        entries[str(len(entries)+1)] = dict(plan=plan, description=dict(name='Movement', **compile_cues(plan,item,{})), rigid=False, primaryType=item['type'])
assert len(entries)==10
observed = reconstruct(call,{k:v['description'] for k,v in entries.items()},phase_model='orientation')
results = assess_phases(call,entries,observed,evidence_review=True)
generate.save('phase-review.json',{k:dict(**v,**results[k]) for k,v in entries.items()})
for k,v in results.items():
    print(k,v['status'],v['errors'],v.get('secondErrors'))
