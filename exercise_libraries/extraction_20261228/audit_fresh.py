from collections import Counter
import json
from pathlib import Path
root=Path(__file__).parent
def read(name):return json.loads((root/(name+'.json')).read_text())
def cue(row):return tuple(row['gear']),row['setup'],row['execution']
source={cue(r):r['key'] for r in read('resume/blind_cues')}
labels={r['n']:r for t in ['solver','other'] for r in read(t+'_labels')}
rows=read('solver_blind')+read('other_blind')
assert len(rows)==len(labels)==200
records={source[cue(r)]:dict(**labels[r['n']],name=r['name']) for r in rows if cue(r) in source}
assert records.keys()==set(source.values())
report=read('resume/library.coverage')
published=read('resume/library')['exerciseDefinitions']
for r in published:
    f=r['planningProfile']['inferred']
    assert next(k for k,v in source.items() if v==r['id'])[1:]==(f['setupCue'],f['executionCue'])
for k,r in records.items(): r['decision']=report['publicationDecisions'][k]
out={d:Counter(r['verdict'] for r in records.values() if r['decision']==d) for d in ['PASS','REVIEW','REJECT']}
assert sum(out['PASS'].values())==len(published)
print(out)
for x in records.values():
    if x['verdict']=='issue':print(x['name'],x['decision'])
(root/'blind_audit.json').write_text(json.dumps(dict(counts=out,byId=records),indent=2)+'\n')
