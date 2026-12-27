from pathlib import Path
import json, random
out=Path(__file__).resolve().parent
lib=json.loads((out.parents[1]/'broader/library.json').read_text())
items={i['id']:i['name'] for k in ('equipments','accessoryEquipments') for i in lib[k]}
rows=sorted(lib['exerciseDefinitions'],key=lambda x:x['id'])
groups={'free':['Dumbbell','Dumbbell Pair'],'bar':['Barbell','Spin Bike'],'support':['Weight Vest',None],'line':['Cable']}
for group,names in groups.items():
    data=[]
    for i,r in enumerate(rows,1):
        name=items.get(r['equipmentId'])
        if name not in names:continue
        f=r['planningProfile']['inferred']
        data.append(dict(n=i,primary=name,name=r['name'],tracking=r['exerciseType'],accessories=[items[k] for k in r['requiredAccessoryEquipmentIds']],primaryMuscles=r['muscleGroups'],secondary=r['secondaryMuscleGroups'],percentage=r['bodyWeightPercentage'],**{k:f[k] for k in ('setupCue','executionCue','jointAction','laterality','demands','support','preparation','bench','patterns','planes') if k in f}))
    data.sort(key=lambda r:(str(r['primary']),r['name']))
    (out/(group+'.json')).write_text(json.dumps(data,indent=2))
