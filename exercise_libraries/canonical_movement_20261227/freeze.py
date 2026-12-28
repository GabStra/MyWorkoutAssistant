from pathlib import Path
import json, hashlib
from collections import Counter
for folder in ('live','revised'):
    root=Path(__file__).parent/folder
    def read(name):return json.loads((root/(name+'.json')).read_text())
    a,b,rows=map(read,('a','b','blind'))
    for batch in (a,b,rows):assert [r['n'] for r in batch]==list(range(1,len(rows)+1))
    # Compare identical cues consistently, including contradictory plane tags and explicit attachments.
    labels=[]
    for r,x,y in zip(rows,a,b):
        n=r['n']
        v=x if n in ((5,52,57) if folder=='live' else (5,50,55,57)) else y
        if n in ((25,30) if folder=='live' else (23,28)):
            v=dict(v,verdict='issue',category='equipment',reason='The prescribed cable bar or separate handles are absent from the single-handle and rope inventory.')
        if n==(47 if folder=='live' else 45):
            v=dict(v,verdict='uncertain',category='tracking',reason='The loaded row includes bodyweight support, but the fraction used for tracking needs verification.')
        labels.append(v)
    print(folder,Counter(x['verdict'] for x in labels))
    (root/'final.json').write_text(json.dumps(labels,indent=2))
    (root/'freeze.json').write_text(json.dumps({f:hashlib.sha256((root/f).read_bytes()).hexdigest() for f in ('blind.json','definitions.json','equipment.json','a.json','b.json','final.json')},indent=2))
