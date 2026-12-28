from pathlib import Path
import time,sys,json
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
assert gear==generate.read(out.parent/'adjudication_20261227_WmkuFM/live/equipment.json')
if not offline and any(generate.CACHE.iterdir()):raise RuntimeError('Fresh cache required')
stage='generation'
usage=[]
original=catalogue_review.review_library
def capture(rows,*args,**kwargs):
    global stage
    if not offline:generate.save('definitions.json',rows)
    stage='review'
    print('Independent audit input ready:',len(rows),flush=True)
    return original(rows,*args,**kwargs)
catalogue_review.review_library=capture
client=object() if offline else generate.build_llm_client(max_retries=2)
live=generate.make_call(client,model)
def invoke(client,messages,*args,**kwargs):
    key=digest([model,messages])
    reply=(generate.CACHE/key).read_text() if offline else live(messages)
    usage.append([stage,key,len(json.dumps(messages,ensure_ascii=False,separators=(',',':')).encode()),len(reply.encode())])
    return reply
def checkpoint(data):
    if not offline:generate.save('checkpoint.json',data)
request='Generate a varied sample of about ten distinct, practical exercises per equipment scope. Include less common movements as well as fundamental ones. Avoid cosmetic variants. Use only supplied equipment.'
report={}
if not offline:
    generate.save('equipment.json',gear)
    generate.save('settings.json',dict(model=model,request=request))
start=time.monotonic()
try:
    library=generate_exercise_library(client,gear,request,inventory_call=invoke,reasoner_call=invoke,chat_call=invoke,
        semantic_review_call=invoke,planning_calls=(invoke,invoke),mechanics_call=invoke,
        use_catalogue=False,audit_passes=0,structured_discovery=False,max_workers=7,coverage_report=report,
        review_checkpoint_callback=checkpoint)
    if offline:
        assert library==generate.read(out/'library.json')
        stages=['mechanics','execution']
        if '--prior-roles' not in sys.argv:stages.append('catalogueReview')
        for k in stages:assert report[k]==generate.read(out/'report.json')[k],k
    else:generate.save('library.json',library)
    print('Completed',len(library['exerciseDefinitions']))
finally:
    if not offline:generate.save('report.json',report);generate.save('usage.json',usage)
    print('Elapsed',round(time.monotonic()-start,1))
