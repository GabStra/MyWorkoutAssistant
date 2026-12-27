import json
from observe import *
def log(messages):
    raw=call(messages)
    data=json.loads(messages[1]['content'])['slots']
    if len(data)==1 and not movement_trace._valid_trace(json.loads(raw).get('M0')):print(str(data)[:74],str(raw)[:405])
    return raw
rows=generate.read(out.parent/'coverage_20261227_aeUkdU/broader/library.json')['exerciseDefinitions']
movement_trace.collect(rows,log,6)
