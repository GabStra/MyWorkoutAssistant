"""Offline interventions change one inventory input and leave archived files untouched."""
from copy import deepcopy
from prepare import read,root,save
from exercise_library_generator_pkg.discovery import discover,selection_key
from exercise_library_generator_pkg.incremental import reviewed_seeds
from exercise_library_generator_pkg.generator import _all_equipment_items
gear=read(root/'equipment.json')
inventory=read(root/'inventory.json')
baseline=discover(gear)[0]
def measure(equipment):
    result={}
    seeds,origins=reviewed_seeds(inventory,equipment,discover(equipment)[0],result)
    return seeds,set(result['movementInventory']['targets'])
seeds,actual=measure(gear)
assert seeds==read(root/'preview.json')['matches']
items=_all_equipment_items(gear)
def keys(rows):return {selection_key(row,items) for row in rows}
assert len(keys(inventory['exerciseDefinitions']))==270
with_low=deepcopy(gear)
cable,=[r for r in with_low['equipments'] if r['type']=='PLATELOADEDCABLE']
assert 'LOW_PULLEY' not in cable['capabilities']
cable['capabilities'].append('LOW_PULLEY')
_,potential=measure(with_low)
data=dict(catalogue=len(baseline),approvedInCatalogue=len(keys(baseline)&keys(inventory['exerciseDefinitions'])),
          merged=len(seeds),eligible=len(actual),addedIfLowConfirmed=sorted(potential-actual))
print(data)
save(root/'controls.json',data)
