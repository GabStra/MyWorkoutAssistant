from pathlib import Path
import json
root=Path(__file__).resolve().parent
def read(name):return json.loads((root/name).read_text())
def save(name,data):(root/name).write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')
def project(lib):
    items={x['id']:x['name'] for k in ('equipments','accessoryEquipments') for x in lib[k]}
    rows=sorted(lib['exerciseDefinitions'],key=lambda x:(items.get(x['equipmentId'],''),x['name']))
    for i,r in enumerate(rows,1):
        f=r['planningProfile']['inferred']
        yield dict(n=i,primary=items.get(r['equipmentId']),name=r['name'],tracking=r['exerciseType'],
            accessories=[items[x] for x in r['requiredAccessoryEquipmentIds']],primaryMuscles=r['muscleGroups'],
            secondary=r['secondaryMuscleGroups'],percentage=r['bodyWeightPercentage'],
            **{k:f[k] for k in ('setupCue','executionCue','jointAction','laterality','demands','support','preparation','bench','patterns','planes') if k in f})
if __name__=='__main__':
    old=read('../../coverage_20261227_aeUkdU/broader/library.json')
    save('reference.json',list(project(old)))
    lib=read('library.json')
    assert all(read('equipment.json')[k]==old[k]==lib[k] for k in ('equipments','accessoryEquipments'))
    fresh=list(project(lib))
    assert all(r.get('executionCue') and r.get('setupCue') for r in fresh)
    save('blind.json',fresh)
    print(len(fresh))
