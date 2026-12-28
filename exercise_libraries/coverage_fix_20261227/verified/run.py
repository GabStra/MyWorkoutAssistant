from pathlib import Path
import time,sys,json
if '--baseline' in sys.argv:
    import exercise_library_generator_pkg as pkg
    pkg.__path__.insert(0,str(Path(__file__).resolve().parents[1]/'before'))
from exercise_library_generator_pkg import catalogue_review
from plan_generate import generate,digest
from exercise_library_generator_pkg.generator import generate_exercise_library
out=Path(__file__).resolve().parent
generate.OUT=out
generate.CACHE=out/'cache'
generate.CACHE.mkdir(exist_ok=True,mode=0o700)
gear=generate.inputs()[2]
model=generate.resolve_llm_endpoint().model
offline='--offline' in sys.argv
revised='--revised' in sys.argv
prefix='revised-' if revised else ''
assert gear==generate.read(out.parent.parent/'adjudication_20261227_WmkuFM/live/equipment.json')
if not offline and not revised and '--resume' not in sys.argv and any(generate.CACHE.iterdir()):raise RuntimeError('Fresh cache required')
stage='generation'
usage=[]
original=catalogue_review.review_library
def capture(rows,*args,**kwargs):
    global stage
    if revised:assert rows==generate.read(out/'definitions.json')
    elif not offline:generate.save('definitions.json',rows)
    stage='review'
    if '--generate' in sys.argv: raise SystemExit(0)
    print('Independent audit input ready:',len(rows),flush=True)
    return original(rows,*args,**kwargs)
catalogue_review.review_library=capture
client=object() if offline else generate.build_llm_client(max_retries=2)
live=generate.make_call(client,model)
def invoke(client,messages,*args,**kwargs):
    key=digest([model,messages])
    cached=out.parents[1]/'canonical_movement_20261227'/'live'/'cache'/key
    if not cached.exists():cached=out.parents[1]/'canonical_movement_20261227'/'revised'/'cache'/key
    if not cached.exists():cached=out.parents[1]/'unified_20261227'/'unified'/'cache'/key
    if not cached.exists():cached=out.parents[1]/'unified_20261227'/'final'/'cache'/key
    if not cached.exists():cached=out.parents[1]/'unified_20261227'/'release'/'cache'/key
    if not cached.exists():cached=out.parents[1]/'unified_20261227'/'combined'/'cache'/key
    if not cached.exists():cached=out.parents[1]/'unified_20261227'/'result'/'cache'/key
    if not cached.exists():cached=out.parent/'broad'/'cache'/key
    if not cached.exists():cached=out.parent/'final'/'cache'/key
    if not cached.exists():cached=out.parent/'checked'/'cache'/key
    if not cached.exists():cached=out.parent/'release'/'cache'/key
    if not cached.exists():cached=generate.CACHE/key
    reply=cached.read_text() if offline or cached.exists() else live(messages)
    usage.append([stage,key,len(json.dumps(messages,ensure_ascii=False,separators=(',',':')).encode()),len(reply.encode())])
    return reply
def checkpoint(data):
    if not offline and not revised:generate.save('checkpoint.json',data)
request='Generate a varied sample of about ten distinct, practical exercises per equipment scope. Include less common movements as well as fundamental ones. Avoid cosmetic variants. Use only supplied equipment.'
report={}
if not offline and not revised:
    generate.save('equipment.json',gear)
    generate.save('settings.json',dict(model=model,request=request))
start=time.monotonic()
try:
    library=generate_exercise_library(client,gear,request,inventory_call=invoke,identity_call=invoke,reasoner_call=invoke,chat_call=invoke,
        semantic_review_call=invoke,planning_calls=(invoke,invoke),mechanics_call=invoke,
        use_catalogue=False,audit_passes=0,structured_discovery=False,max_workers=7,coverage_report=report,
        review_checkpoint_callback=checkpoint)
    if offline or revised:
        assert library==generate.read(out/'library.json')
        stages=['mechanics','execution']
        if offline:stages.append('catalogueReview')
        if 'movementPlans' in report: stages.append('movementPlans')
        for k in stages:
            if offline:generate.save('check-'+k+'.json',report[k])
            assert report[k]==generate.read(out/((prefix if k=='catalogueReview' else '')+'report.json'))[k],k
    else:generate.save('library.json',library)
    print('Completed',len(library['exerciseDefinitions']))
finally:
    if not offline:generate.save(prefix+'report.json',report);generate.save(prefix+'usage.json',usage)
    print('Elapsed',round(time.monotonic()-start,1))
