from pathlib import Path
import json, hashlib, re
root=Path(__file__).parent
def read(folder,name):return json.loads((folder/(name+'.json')).read_text())
for name in ['verified','fresh']:
 folder=root/name
 audit=root/'release' if name=='verified' else folder
 source=read(audit,'blind')
 assert read(folder,'equipment')==read(audit,'equipment')
 inputs=read(folder,'blind')
 mapping={x['n']:row['n'] for x in source for row in inputs if dict(x,n=row['n'])==row}
 assert len(mapping)==len(inputs)
 decisions=[]
 for side in ['a','b']:
    labels=[]
    for row,v in zip(source,read(audit,side),strict=True):
        assert row['n']==v['n']
        if v['n'] not in mapping:continue
        reason=re.sub(r'\b(\d+)\b',lambda m:str(mapping.get(int(m[1]),m[1])),v['reason']) if name=='verified' and v['verdict']=='uncertain' else v['reason']
        labels.append(dict(v,n=mapping[v['n']],reason=reason))
    assert [v['n'] for v in labels]==list(range(1,len(inputs)+1))
    if name=='verified': (folder/(side+'.json')).write_text(json.dumps(labels,indent=2))
    decisions.append(labels)
 final=[a if a['verdict']!='ok' else b for a,b in zip(*decisions,strict=True)]
 (folder/'final.json').write_text(json.dumps(final,indent=2))
 (folder/'freeze.json').write_text(json.dumps({f.name:hashlib.sha256(f.read_bytes()).hexdigest() for f in [folder/(key+'.json') for key in ('blind','equipment','definitions','a','b','final')]},indent=2))
