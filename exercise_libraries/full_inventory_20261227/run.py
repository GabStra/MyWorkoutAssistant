"""Reproduce the full isolated generation. Cache is local to this run only."""
from pathlib import Path
import sys, time, json
from plan_generate import generate, digest
from exercise_library_generator_pkg.generator import generate_exercise_library

out = Path(__file__).resolve().parent
broad = '--broader' in sys.argv
base = generate.read(out/'library.json') if broad else None
if broad:
    out = out / 'broader'
    out.mkdir(exist_ok=True)
generate.OUT = out
generate.CACHE = out / 'cache'
generate.CACHE.mkdir(exist_ok=True, mode=0o700)
offline = '--offline' in sys.argv
if not offline and '--resume' not in sys.argv and any(generate.CACHE.iterdir()):
    raise ValueError('Refusing to reuse a previous cache')
gear = generate.read(out.parent.joinpath('equipment.json') if broad else out.parent/'coverage_20261227_aeUkdU/equipment.json')
assert gear==generate.inputs()[2]
model = generate.resolve_llm_endpoint().model
if not offline: generate.save('equipment.json',gear)
client = object() if offline else generate.build_llm_client(max_retries=2)
if broad and not offline:
    # Larger response budget for full equipment scopes. Keep the same model and validation.
    create = client.chat.completions.create
    def request(**kwargs):
        kwargs['max_tokens'] = 24576
        return create(**kwargs)
    client.chat.completions.create = request
call = generate.make_call(client, model)
from exercise_library_generator_pkg import catalogue_review
from projection import project
original=catalogue_review.review_library
usage=[]
stage='generation'
def capture(rows,*args,**kwargs):
    global stage
    stage='review'
    if offline and '--check-rows' in sys.argv:
        assert rows == generate.read(out/'audit-input.json')
        print('Reproduced all',len(rows),'published rows before shadow checks')
        raise SystemExit(0)
    if not offline:
        generate.save('audit-input.json',rows)
        generate.save('blind.json',list(project(dict(gear,exerciseDefinitions=rows))))
        print('Blind input ready',len(rows),flush=True)
    return original(rows,*args,**kwargs)
catalogue_review.review_library=capture
def invoke(client, messages, *args, **kwargs):
    def fetch(prompt):
        key=digest([model,prompt])
        usage.append([stage,key])
        if offline and not (generate.CACHE/key).exists():
            (out/("missing-"+key+".json")).write_text(json.dumps(prompt))
        return (generate.CACHE/key).read_text() if offline else call(prompt)
    if broad and args and args[0].endswith(('Enumerating exercises','Auditing exercise coverage')):
        note = ('\nReturn compact JSON. Evaluate supported mass separately for each movement based on '
                'body angle, weight-bearing contacts and leverage. Exclude unsupported estimates.')
        messages=[dict(messages[0], content=messages[0]['content']+note),*messages[1:]]
    reply=fetch(messages)
    if args and args[0]=='Reviewing exercise planning metadata':
        payload=json.loads(messages[-1]['content'])
        expected=payload.get('movements',{})
        if expected and (not isinstance(json.loads(reply),dict) or set(json.loads(reply))!=set(expected)):
            print('Invalid response slots',list(expected),[r.get('name') for r in expected.values()],str(list(json.loads(reply)))[:55],flush=True)
            revised=[dict(messages[0],content=messages[0]['content']+'\nThe exact outer keys must be '+json.dumps(list(expected))+'. Do not renumber the slots. Return a JSON object with precisely these keys.'),*messages[1:]]
            reply=fetch(revised)
    return reply
def checkpoint(data):
    generate.save('checkpoint.json', data)
report = {}
start = time.monotonic()
try:
    library = generate_exercise_library(client,gear,inventory_call=invoke,reasoner_call=invoke,chat_call=invoke,
        semantic_review_call=invoke,planning_calls=(invoke,invoke),mechanics_call=invoke,
        movement_inventory=generate.read((out.parent if broad else out)/"inventory.json"),
        structured_discovery=not broad,base_library=base,max_workers=24,coverage_report=report,
        review_checkpoint_callback=checkpoint if '--offline' not in sys.argv else None)
    for k in ('generationFailures','semanticDiscards'):
        report[k]=library.pop(k,[])
    if '--offline' in sys.argv:
        assert library == generate.read(out/'library.json')
        saved=generate.read(out/'library.coverage.json')
        for k in ('published','mechanics','execution','catalogueReview','movementPlans'):
            assert report.get(k)==saved.get(k),k
    else:
        generate.save('library.json',library)
    print('Completed',len(library['exerciseDefinitions']),flush=True)
finally:
    if '--offline' not in sys.argv:
        generate.save('library.coverage.json',report)
        generate.save('usage.json',usage)
        generate.save('settings.json',dict(model=model,workers=24,structured=not broad,auditPasses=1,request='',catalogue=True))
    print('Elapsed',round(time.monotonic()-start,1),flush=True)
