"""Verify the two generations and compare exact normalized equipment setups."""
from pathlib import Path
from collections import Counter
import json
from benchmark import decisions, read
from exercise_library_generator_pkg.discovery import selection_key
from exercise_library_generator_pkg.incremental import Update
from exercise_library_generator_pkg.physical_requirements import require_supported
from workout_generator_pkg.interactive_shell import _load_exercise_library_payload

root = Path(__file__).resolve().parent
active = read(root.parent/'incremental_20261226_vbf6j5/quality-audit/active.json')
gear = read(root/'equipment.json')
items = {i['id']:i for values in gear.values() for i in values}
def save(name, value):
    (root/name).write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n')

def verify(lib):
    rows = lib['exerciseDefinitions']
    assert all(lib[k]==gear[k]==active[k] for k in gear)
    assert len({r['id'] for r in rows})==len(rows)
    require_supported(rows,gear)
    check = Update(lib,gear,None).publish([])
    assert check['exerciseDefinitions']==rows and not check['planningReview']['conflicts']
    return rows

seen = {}
flags = []
for folder in [root, root/'broader']:
    lib = read(folder/'library.json')
    report = read(folder/'library.coverage.json')
    rows = verify(lib)
    assert rows[:len(seen)] == list(seen.values())
    new = rows[len(seen):]
    assert [r['name'] for r in new] == report['published']
    decisions(new,report['mechanics'])
    for row,decision in zip(new,decisions(new,report['execution']),strict=True):
        seen[row['id']]=row
        if decision['status']!='PASS':
            flags.append({k:row[k] for k in ('id','name')} | {k:decision[k] for k in ('status','reasons')})
    print(folder.name,len(new),Counter(r['status'] for r in report['execution']),len(report['generationFailures']),len(report['semanticDiscards']))
    assert not report['generationFailures'],report['generationFailures']

blocked = {r['id'] for r in flags}
filtered = dict(lib,exerciseDefinitions=[r for r in rows if r['id'] not in blocked])
verify(filtered)
save('review.json',flags)
save('audit-passed.json',filtered)
for path in [root/'broader/library.json',root/'audit-passed.json']:
    loaded = _load_exercise_library_payload(str(path))
    assert [r['id'] for r in loaded['exerciseDefinitions']]==[r['id'] for r in read(path)['exerciseDefinitions']]
def index(library):
    return {selection_key(r,items):r['name'] for r in library['exerciseDefinitions']}
old = index(active)
for name,library in [('all',lib),('passed',filtered)]:
    current=index(library)
    print(name,len(current),len(old),len(old.keys() & current.keys()),Counter(items.get(r['equipmentId'],{}).get('name','Accessories') for r in library['exerciseDefinitions']))
    save(name+'-comparison.json',dict(freshOnly=sorted(current[k] for k in current.keys()-old.keys()),previousOnly=sorted(old[k] for k in old.keys()-current.keys()),both=sorted(current[k] for k in old.keys() & current.keys())))
extra = {r['id']:r for r in read(root/'manual-review.json')}
assert all(seen[k]['name']==v['name'] for k,v in extra.items())
shortlist=[]
for row in filtered['exerciseDefinitions']:
    key=row['id']
    reasons=[extra[key]['reason']] if key in extra else []
    cues=row['planningProfile']['inferred']
    if not all(cues.get(k) for k in ('setupCue','executionCue')):
        reasons.append('Incomplete setup or execution instructions.')
    if reasons:
        flags.append(dict(id=key,name=row['name'],status='HOLD',reasons=reasons))
    else:
        shortlist.append(row)
assert len(shortlist)+len(flags)==len(rows)
short=dict(lib,exerciseDefinitions=shortlist)
verify(short)
save('shortlist.json',short)
save('review.json',flags)
loaded=_load_exercise_library_payload(str(root/'shortlist.json'))
assert [r['id'] for r in loaded['exerciseDefinitions']]==[r['id'] for r in shortlist]
print('Shortlist',len(shortlist),Counter(items.get(r['equipmentId'],{}).get('name','Accessories') for r in shortlist))
