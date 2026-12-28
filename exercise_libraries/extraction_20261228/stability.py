"""Same-row stability and counterfactuals using two frozen phase captures."""
from collections import Counter
import json
from pathlib import Path
import sys
import physical_publication as bench

root = Path(__file__).resolve().parent
old = root.parent/'spatial_replay_20261228'
read = bench.read
first, second = [read(root/(k+'_cases.json')) for k in ('fixed','fresh')]
assert all(a['n']==b['n'] for a,b in zip(first,second,strict=True))
pairs = list(zip(first,second))
a,b = [read(p/'verified_traces.json') for p in (old,root)]
assert a['inputs'] == b['inputs'] and a['schema']==b['schema']
recoverable = set(a['traces']) - set(b['traces'])
for key in recoverable:
    b['traces'][key]=a['traces'][key]
    if key in a['verificationIds']:
        b['verificationIds'].append(key)
    if key in a['checks']:
        b['checks'][key]=a['checks'][key]
saved = {}
bench.read=lambda path: b if path==root/'verified_traces.json' else read(path)
bench.save=lambda name,data:saved.update({name:data})
sys.argv=['replay','--extraction','fresh']
bench.main()
retry=saved['fresh_cases.json']
def score(fn):
    return Counter(x['verdict'] for x,y in pairs if fn(x['decision']=='PASS',y['decision']=='PASS'))
summary=dict(changed=Counter(x['verdict'] for x,y in pairs if x['decision']!=y['decision']),
             passBoth=score(lambda a,b:a and b), passEither=score(lambda a,b:a or b),
             passFirst=score(lambda a,b:a), passSecond=score(lambda a,b:b),
             recoveredTraces=len(recoverable), retryMissing=saved['fresh_summary.json']['decisions'],
             retryChanges=[dict(n=x['n'],before=x['decision'],after=y['decision'],verdict=x['verdict'])
                           for x,y in zip(second,retry) if x['decision']!=y['decision']],
             stableMisses=[x['n'] for x,y in pairs if x['verdict']=='issue' and x['decision']==y['decision']=='PASS'])
(root/'stability.json').write_text(json.dumps(summary,indent=2)+'\n')
