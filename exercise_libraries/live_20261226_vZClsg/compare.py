"""Reconcile one old and one new library by movement and physical setup."""
import json, sys, re
from collections import Counter, defaultdict
from pathlib import Path
here=Path(__file__).resolve().parent
sys.path.insert(0,str(here.parents[1]))
from workout_generator_pkg.exercise_naming import setup_name_key
old=json.loads((here.parent/'exercise_library_2026-10-14_163235.json').read_text())
new=json.loads((here/(sys.argv[1] if len(sys.argv)>1 else 'library.json')).read_text())
for k in ('equipments','accessoryEquipments'):
    assert old[k]==new[k], k
equipment={r['id']:r for r in old['equipments']+old['accessoryEquipments']}
def group(row):
    return equipment[row['equipmentId']]['name'] if row.get('equipmentId') else 'Accessory only'
def support(row):
    return tuple(sorted(equipment[i]['name'] for i in row['requiredAccessoryEquipmentIds']))
def label(row):
    key=setup_name_key(row['name'],equipment.get(row['equipmentId'],{}).get('type'))
    key=re.sub(r'\b(one arm|one leg)\b',lambda m:m[0].replace('one','single'),key)
    return key
def index(lib):
    rows=lib['exerciseDefinitions']
    assert len({r['name'] for r in rows})==len(rows)==len({r['id'] for r in rows})
    return {r['name']:r for r in rows}
before,after=index(old),index(new)
left,right=dict(before),dict(after)
pairs=[]
def pair(a,b,how):
    x,y=left.pop(a),right.pop(b)
    assert x['equipmentId']==y['equipmentId'], (a,b)
    pairs.append((x,y,how))
def align(key,how):
    def buckets(rows):
        out=defaultdict(list)
        for name,row in rows.items():
            out[(row['equipmentId'],key(row))].append(name)
        return out
    a,b=buckets(left),buckets(right)
    for k in a.keys() & b.keys():
        if len(a[k])==len(b[k])==1:
            pair(a[k][0],b[k][0],how)
align(lambda r:(r['name'],support(r)),'Exact')
align(lambda r:(label(r),support(r)),'Normalized')
align(lambda r:r['name'],'Exact')
align(label,'Normalized')
if (here/'matches.json').exists():
    for a,b in json.loads((here/'matches.json').read_text()).items():
        if b in right:
            pair(a,b,'Reviewed')
pairs.sort(key=lambda t:(group(t[0]),t[0]['name']))
def summary(r):
    return dict(name=r['name'],primary=group(r),supports=support(r),mode=r['exerciseType'],
                percentage=r.get('bodyWeightPercentage'),category=r.get('exerciseCategory'),
                primaryMuscles=sorted(r['muscleGroups']),secondaryMuscles=sorted(r['secondaryMuscleGroups']),id=r['id'])
def changes(x,y):
    a,b=summary(x),summary(y)
    return [k for k in a if k!='id' and a[k]!=b[k]]
def sort(rows):
    return sorted(rows.values(),key=lambda r:(group(r),r['name']))
assert len(pairs)+len(left)==306 and len(pairs)+len(right)==len(after)
data=dict(retained=[dict(before=summary(x),after=summary(y),match=h,changed=changes(x,y)) for x,y,h in pairs],
          added=list(map(summary,sort(right))),missing=list(map(summary,sort(left))))
print('Counts',len(before),len(after),len(pairs),len(right),len(left))
print('Match',Counter(h for x,y,h in pairs),'Changes',Counter(k for x,y,h in pairs for k in changes(x,y)))
print('Same ID',sum(x['id']==y['id'] for x,y,h in pairs))
for g in sorted(set(map(group,before.values()))|set(map(group,after.values()))):
    print(g,*(sum(group(x)==g for x in rows.values()) for rows in [before,after,right,left]))
    for tag,rows in [('+',right),('-',left)]:
        print(tag, ' | '.join(x['name'] for x in sort(rows) if group(x)==g))
print('Changed supports or mode')
for x,y,h in pairs:
    if {'supports','mode'} & set(changes(x,y)):
        print(x['name'],support(x),x['exerciseType'],'->',y['name'],support(y),y['exerciseType'])
if len(sys.argv)==1 or sys.argv[1]=='reviewed.json':
    (here/'comparison.json').write_text(json.dumps(data,ensure_ascii=False,indent=2))
