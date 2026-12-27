"""Offline inspection helper for a blinded movement comparison."""
import json
from pathlib import Path
import sys
from collections import Counter
root=Path(__file__).parent
def read(name):
    assert name in ['combined','blind']
    rows=json.loads((root/(name+'.json')).read_bytes())
    assert [r['n'] for r in rows]==list(range(1,len(rows)+1))
    return rows
def show(rows,indices):
    for i in indices:
        r=rows[i-1]
        print(i,r['name'],r['setupCue'],r['executionCue'])
def save(cases):
    reference=read('combined')
    fresh=read('blind')
    assert set(cases)==set(range(1,len(fresh)+1))
    output=[]
    for r in fresh:
        ref,reason=cases[r['n']]
        status='uncertain' if ref=='?' else 'new' if ref is None else 'repeat'
        if status=='repeat':
            assert 0<ref<=len(reference)
            assert reference[ref-1]['primary']==r['primary'],r['name']
        output.append(dict(n=r['n'],status=status,ref=ref if status=='repeat' else None,reason=reason))
    (root/'novelty.json').write_text(json.dumps(output,indent=2,ensure_ascii=False)+'\n')
    print(Counter(r['status'] for r in output))
if __name__=='__main__':
    rows=read(sys.argv[1])
    show(rows,list(map(int,sys.argv[2:])) or range(1,len(rows)+1))
