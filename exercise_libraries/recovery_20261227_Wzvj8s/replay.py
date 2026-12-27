"""Re-run the production catalogue stage on each original execution audit."""
from observe import *
from exercise_library_generator_pkg import catalogue_review
from benchmark import decisions
from collections import Counter
import json
for group,base in [('previous',out.parent/'coverage_20261227_aeUkdU'),('fresh',out.parent/'generalization_20261227_WtAeEw')]:
    if '--'+('fresh' if group=='previous' else 'previous') in sys.argv:continue
    lib=generate.read(base/('broader/library.json' if group=='previous' else 'library.json'))
    rows=lib['exerciseDefinitions']
    items={x['id']:x for k in ('equipments','accessoryEquipments') for x in lib[k]}
    if group=='previous':
        prior=generate.read(base/'typed/execution.json')
        cache=base/'typed/consistency/cache'
    else:
        prior=generate.read(out.parent/'evidence_20261227_fuS1ic/fresh-execution.json')
        cache=base/'cache'
    def invoke(messages):
        if messages[0]['content'].startswith(PREFIX):return call(messages)
        if messages[0]['content'].startswith((movement_trace._READ,movement_trace._VERIFY)):
            return trace(messages)
        return (cache/digest([model,messages])).read_text()
    sources=([m for folder in (base,base/'broader') for m in generate.read(folder/'library.coverage.json')['mechanics']]
             if group=='previous' else generate.read(base/'report.json')['mechanics'])
    start=time.monotonic()
    results=decisions(rows,catalogue_review.audit(rows,items,prior,invoke,8,sources=sources))
    print(group,len(results),Counter(r['status'] for r in results),round(time.monotonic()-start,1),flush=True)
    file=group+'.json'
    if '--verify' in sys.argv:assert results==generate.read(out/file)
    else:generate.save(file,results)
