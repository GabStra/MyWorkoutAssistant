from observe import *
from collections import Counter
import json
for group,path in [('previous','coverage_20261227_aeUkdU/broader'),('fresh','generalization_20261227_WtAeEw')]:
    rows=generate.read(out.parent/path/'library.json')['exerciseDefinitions']
    results=generate.read(out/(group+'.json'))
    c=Counter()
    for r,v in zip(rows,results):
        e=v.get('movementTrace',{})
        if not e.get('trace'): print('NO TRACE',r['name'])
        for reason in e.get('findings',[]):
            c[reason]+=1
            if reason.startswith('Incomplete'):print(r['name'],reason)
    print(group,len(results),sum('verification' in r.get('movementTrace',{}) for r in results),c)
