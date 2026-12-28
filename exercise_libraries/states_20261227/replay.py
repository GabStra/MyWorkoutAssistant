"""Replay frozen inputs. Reuse exact prompts only. Keep all new reads in a separate cache."""
from pathlib import Path
import sys,time,json
from collections import Counter
from plan_generate import generate,digest
from benchmark import decisions
from exercise_library_generator_pkg import catalogue_review,execution,mechanics

out=Path(__file__).resolve().parent
root=out.parent
generate.OUT=out
generate.CACHE=out/'cache'
generate.CACHE.mkdir(exist_ok=True,mode=0o700)
model=generate.resolve_llm_endpoint().model
if '--live' in sys.argv:live=generate.make_call(generate.build_llm_client(max_retries=2),model)
for group,folder in [('previous','coverage_20261227_aeUkdU'),('fresh','generalization_20261227_WtAeEw'),('holdout','holdout_20261227_P0beBs'),('live','adjudication_20261227_WmkuFM/live')]:
    start=time.monotonic()
    base=root/folder
    lib=generate.read(base/('broader/library.json' if group=='previous' else 'library.json'))
    rows=lib['exerciseDefinitions']
    items={x['id']:x for k in ('equipments','accessoryEquipments') for x in lib[k]}
    folders=[root/'spatial_20261227/cache',root/'properties_20261227/cache',root/'working_20261227/cache',root/'frames_20261227/cache',root/'aligned_20261227/cache',root/'phase_signatures_20261227/cache',root/'events_20261227/cache',root/'structured_pairs_20261227/cache',root/'ownership_20261227/cache',root/'relations_20261227/cache',root/'semantic_20261227/cache',root/'consistency_20261227/historical/cache',root/'signatures_20261227_VMihSk/cache',base/'cache',root/'adjudication_20261227_WmkuFM/cache']
    if group=='previous':
        full=root/'full_20261227_VkC2By'
        folders.extend([base/'broader/cache',full/'cache',full/'broader/cache',base/'typed/cache',base/'typed/consistency/cache'])
    if group in ('previous','fresh'):
        folders.extend([root/'shared_20261227_cBG7vh/cache',root/'recovery_20261227_Wzvj8s/cache'])
    counts=Counter()
    def invoke(messages):
        key=digest([model,messages])
        for cache in folders+[generate.CACHE]:
            path=cache/key
            if path.exists():
                counts['saved' if cache==generate.CACHE else 'original']+=1
                return path.read_text()
        if '--live' not in sys.argv:raise RuntimeError('Missing response: '+messages[0]['content'][:70])
        counts['new']+=1
        return live(messages)
    batches=[rows]
    if group=='previous':
        split=len(generate.read(base/'library.coverage.json')['execution'])
        batches=[rows[:split],rows[split:]]
    prior=[];sources=[]
    for batch in batches:
        isolated=len(batches)>1 and batch is batches[0]
        source=mechanics.screen(batch,items,invoke,5,isolated_reviews=isolated)
        sources.extend(source)
        prior.extend(execution.audit(batch,items,source,invoke,max_workers=5,isolated_reviews=isolated))
        print(group,'execution',len(prior),counts,flush=True)
    results=decisions(rows,catalogue_review.audit(rows,items,prior,invoke,5,sources=sources))
    print(group,len(results),Counter(r['status'] for r in results),counts,round(time.monotonic()-start,1),flush=True)
    for name,value in [(group,results),(group+'-execution',prior),(group+'-mechanics',sources)]:
        if '--verify' in sys.argv:assert value==generate.read(out/(name+'.json')),name
        else:generate.save(name+'.json',value)
