from observe import *
from collections import Counter
import json
for group,path in [('previous','coverage_20261227_aeUkdU/broader'),('fresh','generalization_20261227_WtAeEw')]:
    if not (out/(group+'-traces.json')).exists():continue
    lib=generate.read(out.parent/path/'library.json')
    items={x['id']:x for k in ('equipments','accessoryEquipments') for x in lib[k]}
    traces=generate.read(out/(group+'-traces.json'))
    c=Counter()
    for r in lib['exerciseDefinitions']:
        v=traces.get(r['id'])
        if not v: print('missing',r['name']); continue
        issues=list(movement_trace.conflicts(r,items,v))
        if issues:
            print(r['name'],*[s.replace('Linked equipment does not establish ','').replace(' only stabilizes the reconstructed movement.','') for s in issues])
            c.update(issues)
    print(group,len(traces),sum(c.values()))
