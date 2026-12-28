"""Combine independent decisions using only frozen blinded exercise evidence."""
from pathlib import Path
import json, sys, hashlib
from collections import Counter
from audit.check import read,check,folder
def save(name,x):
    (folder/(name+'.json')).write_text(json.dumps(x,indent=2,ensure_ascii=False)+'\n')
def decisions(part):
    data=read(part)
    for side in 'ab':check(part,side)
    a,b=({r['n']:r for r in read(part+'-'+side)} for side in 'ab')
    return [(x,a[x['n']],b[x['n']]) for x in data]

def inspect(parts):
    disputes=[]
    for part in parts:
        rows=decisions(part)
        print(part,Counter((a['verdict'],b['verdict']) for x,a,b in rows))
        for x,a,b in rows:
            if (a['verdict'],a['category'],a['duplicateOf'])!=(b['verdict'],b['category'],b['duplicateOf']):
                disputes.append(dict(row=x,a=a,b=b))
    save('disputes',disputes)
    print(len(disputes),'disagreements')
def freeze():
    overrides=read('resolution')
    by_id={x['n']:x for x in overrides}
    assert len(by_id)==len(overrides)
    final=[]
    for part in ('one','two'):
        for x,a,b in decisions(part):
            if x['n'] in by_id:
                label=by_id.pop(x['n'])
            else:
                assert all(a[k]==b[k] for k in ('verdict','category','duplicateOf')),x['n']
                label=a
            final.append(label)
    assert not by_id
    assert [v['n'] for v in final]==list(range(1,len(read('all'))+1))
    for label in final:
        if label['duplicateOf']:
            assert final[label['duplicateOf']-1]['duplicateOf'] is None,label
    save('all-final',final)
    check('all','final')
    save('labels',final)
    keys=['all','labels','resolution','gear','one-a','two-a','one-b','two-b','duplicates']
    save('freeze',{k+'.json':hashlib.sha256((folder/(k+'.json')).read_bytes()).hexdigest() for k in keys})
    print(Counter(r['verdict'] for r in final))
if __name__=='__main__':
    if '--freeze' in sys.argv:freeze()
    else:inspect(sys.argv[1:] or ['one','two'])
