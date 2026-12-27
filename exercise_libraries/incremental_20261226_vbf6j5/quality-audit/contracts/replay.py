"""Reapply the contract layer to the unmodified historical predictions."""
from pathlib import Path
import json
import sys
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[3]))
from exercise_library_generator_pkg.movement_contract import apply_contracts


def read(name):
    return json.loads((HERE / name).read_bytes())


for key, source, baseline in [('library', '../../updated.json', '../execution-definitions.json'),
                               ('holdout', '../holdout/source.json', '../holdout/execution.json')]:
    library = read(source)
    items = {item['id']: item for item in library['equipments'] + library['accessoryEquipments']}
    output = apply_contracts(library['exerciseDefinitions'], items, read(baseline), read(key + '-contracts.json'))
    (HERE / (key + '.json')).write_text(json.dumps(output, indent=2) + '\n')

fresh = HERE / 'fresh'
if (fresh / 'before-contracts.json').exists():
    library = read('fresh/source.json')
    items = {item['id']: item for item in library['equipments'] + library['accessoryEquipments']}
    final = read('fresh/execution.json')
    evidence = {}
    for result in final:
        for field, reading in result['contract'].items():
            evidence.setdefault(field, {})[result['id']] = reading
    rerun = apply_contracts(library['exerciseDefinitions'], items, read('fresh/before-contracts.json'), evidence)
    if rerun != final:
        raise ValueError('Fresh decisions changed after the freeze')
    print(f'Verified all {len(final)} fresh decisions.')
