"""Publish only observable exercise fields. Keep audit numbers stable across batches."""
import hashlib, json
from pathlib import Path
from projection import project
root=Path(__file__).parent
def read(p):return json.loads(p.read_text())
def save(path,data):
    if path.exists():
        assert read(path)==data,path
    else:
        path.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')

def main():
    out=root/'audit'
    gear=read(root/'equipment.json')
    save(out/'gear.json',{i['name']:{k:i[k] for k in ('type','capabilities') if k in i} for v in gear.values() for i in v})
    total=[]
    for group,folder in [('one',root),('two',root/'broader')]:
        if not (folder/'audit-input.json').exists():break
        drafts=read(folder/'audit-input.json')
        data=list(project(dict(gear,exerciseDefinitions=drafts)))
        assert len(data)==len(drafts) and all(x.get('setupCue') and x.get('executionCue') for x in data)
        data=[dict(r,n=i) for i,r in enumerate(data,len(total)+1)]
        total.extend(data)
        save(out/(group+'.json'),data)
        print(group,len(data),'entries')
        if group=='two':
            save(out/'all.json',total)
            save(out/'manifest.json',{f:hashlib.sha256((out/f).read_bytes()).hexdigest() for f in ('gear.json','one.json','two.json','all.json')})
    final=root/'broader/library.json'
    if final.exists():
        lib=read(final)
        assert all(lib[k]==gear[k] for k in gear)
        assert len(total)==len(lib['exerciseDefinitions'])
        assert sorted([{**r,'n':0} for r in total],key=lambda x:x['name'])==sorted([{**r,'n':0} for r in project(lib)],key=lambda x:x['name'])
        print('All audited projections match final publication.')
if __name__=='__main__':main()
