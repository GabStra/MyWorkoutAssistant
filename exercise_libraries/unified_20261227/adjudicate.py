import json, hashlib
from pathlib import Path
for group in ('solver','result'):
    folder=Path(__file__).parent/group
    def load(name):return json.loads((folder/(name+'.json')).read_text())
    rows=[]
    for x,a,b in zip(load('blind'),load('a'),load('b'),strict=True):
        n=x['n']
        assert n==a['n']==b['n']==len(rows)+1
        decision=a
        if group=='solver':
            decision=b if n not in (30,31,36,38) else a
        elif n in (6,13,16,36,56):
            decision={6:b,13:a,16:a,36:a,56:a}[n]
            if n==16: decision=dict(a,verdict='issue')
            if n==13: decision=dict(a,verdict='issue',reason='Floor describes the implement start. The standing lifter has no floor support beyond the feet.')
        rows.append(decision)
    (folder/'final.json').write_text(json.dumps(rows,indent=2))
    (folder/'freeze.json').write_text(json.dumps({f.name:hashlib.sha256(f.read_bytes()).hexdigest() for f in [folder/(key+'.json') for key in ('blind','equipment','definitions','a','b','final')]},indent=2))
