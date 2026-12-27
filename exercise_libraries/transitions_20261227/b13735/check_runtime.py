"""Smoke test constrained decoding on the staged runtime, with a grammar negative control."""
from transition_benchmark import tr, OUT, read, cached
from concurrent.futures import ThreadPoolExecutor
from urllib.request import Request, urlopen
import json
import sys
port = int(sys.argv[1])
payload = dict(messages=[dict(role='user', content='Return 123')], temperature=0,
               grammar='root ::= "789"', max_tokens=8, stream=False)
req = Request(f'http://127.0.0.1:{port}/v1/chat/completions',
              json.dumps(payload).encode(),{'Content-Type':'application/json'})
with urlopen(req, timeout=100) as response:
    result = json.load(response)['choices'][0]['message']['content']
assert result == '789', result
print('Grammar override verified',flush=True)
rows = read(OUT/'blind.json')
selected = [r[k] for r in rows[:4] for k in ('valid','invalid')]
keys=list(dict.fromkeys((k,v) for r in selected for k,v in tr.channels(r).items() if v))
def one(pair):
    old=tr.parse(cached(*pair))
    fresh=tr.parse(tr.request(port,*pair))
    return dict(same=old==fresh,rows=len(fresh),raw=[vars(r) for r in fresh])
with ThreadPoolExecutor(2) as pool:
    records=list(pool.map(one,keys))
print(len(records), 'schema-valid replies, identical',sum(r['same'] for r in records))
(OUT/'b13735'/f'smoke-{port}.json').write_text(json.dumps(records,indent=2))
