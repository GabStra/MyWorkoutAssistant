"""Reapply final equipment rules to the original, independently labeled candidates."""
from exercise_library_generator_pkg.movement_contract import equipment_checks
from exercise_library_generator_pkg.generator import _all_equipment_items
from prepare import read,root,save
library=read(root/'broader/library.json')
items=_all_equipment_items(library)
decisions={r['id']:r for r in read(root/'audit.json')}
flags=[]
for row in library['exerciseDefinitions']:
    reasons=equipment_checks(row,items)
    if reasons:
        label=decisions[row['id']]
        flags.append(dict(id=row['id'],name=row['name'],reasons=reasons,verdict=label['verdict']))
save(root/'grip-replay.json',flags)
print(flags)
