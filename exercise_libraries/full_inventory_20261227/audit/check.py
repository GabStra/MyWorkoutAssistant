"""Structural checks only. Verdicts and duplicate links are independently assigned."""
from pathlib import Path
import json, sys
folder=Path(__file__).parent
def read(name):return json.loads((folder/(name+'.json')).read_text())
def check(part,side):
    data=read(part)
    verdicts=read(part+'-'+side)
    ids=[x['n'] for x in data]
    assert len(verdicts)==len(data) and sorted(r['n'] for r in verdicts)==ids
    for v in verdicts:
        assert set(v)=={'n','verdict','category','reason','duplicateOf'},v
        assert v['verdict'] in ('ok','uncertain','issue') and type(v['n'])==int,v
        assert v['category'] in ('none','metadata','equipment','identity','mechanics','tracking','duplicate'),v
        assert (v['category']=='none')==(v['verdict']=='ok'),v
        assert v['reason'].strip(),v
        d=v['duplicateOf']
        assert d is None or (type(d)==int and d!=v['n'] and 0<d<=max(ids) and v['verdict']!='ok'),v
        assert v['category']!='duplicate' or d,v
    print(part,side,len(verdicts),'decisions validated')
if __name__=='__main__':check(*sys.argv[1:])
