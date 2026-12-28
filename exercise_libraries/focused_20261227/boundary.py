"""Diagnostic replay on selected alerts only. No recall or whole-set claims."""
from collections import Counter
import sys
from focused_benchmark import OUT, PRIOR, focus, read, reader, references, save

decode = reader(focus, int(sys.argv[1]) if len(sys.argv)>1 else None)
cases = []
for name,(defs,labels,*_) in references():
    prior = read(PRIOR/(name+'.json'))
    report = read(OUT/(name+'-report.json'))
    for row,old,new in zip(defs,prior,report,strict=True):
        key = row['id']
        assert old['id']==new['id']==key
        if new['conflicts'] and old['status']=='PASS':
            cases.append((row,new,labels[key]['verdict']))

rows = []
for i,(row,_,_) in enumerate(cases):
    facts = row['planningProfile']['inferred']
    setup = facts.get('setupCue') or ''
    execution = facts.get('executionCue') or ''
    facts = dict(facts, setupCue='Setup only (before the repetition): '+setup,
                 executionCue='Repetition begins here: '+execution)
    rows.append(dict(id=i, planningProfile=dict(inferred=facts)))

result = []
for (row,old,label),new in zip(cases,focus.audit(rows,decode,12),strict=True):
    assert old['declaration']==new['declaration']
    result.append(dict(id=row['id'],name=row['name'],label=label,before=old['conflicts'],
                       after=new['conflicts'],status=new['status'],execution=new['execution']))
save(OUT/'boundary.json',result)
print(Counter((r['label'],r['status']) for r in result))
