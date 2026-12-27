"""Run controls and mutations in isolated batches using the production audit."""
import json
from pathlib import Path
import uuid

from challenges import challenges
import sys
HISTORY = Path(__file__).resolve().parents[2] / 'exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled'
sys.path.insert(0, str(HISTORY.parent))
from generate_new import generate

HERE = Path(__file__).resolve().parent
OUT = HISTORY / 'generalization'


def cases():
    cases = generate.read(HERE / 'pairs.json') + challenges()
    if len({c['key'] for c in cases}) != len(cases):
        raise ValueError('Repeated pair key')
    for case in cases:
        control, change = case['control'], case['change']
        if len(change) != 1:
            raise ValueError('Expected exactly one intervention')
        key, value = next(iter(change.items()))
        if key != 'removeCapability' and (key not in control or control[key] == value):
            raise ValueError('Empty or unknown intervention')
    return cases


def render(pairs, variant, inventory):
    items = {x['name']: x for group in inventory.values() for x in group}
    indexed = {x['id']: x for x in items.values()}
    rows = []
    for case in pairs:
        spec = dict(case['control'])
        if variant == 'mutation':
            spec.update(case['change'])
        gear = [items[name] for name in spec.pop('gear')]
        primary = [x for x in gear if x['type'] != 'ACCESSORY']
        if len(primary) > 1:
            raise ValueError('Only one primary implement allowed')
        item = primary[0] if primary else None
        if 'removeCapability' in spec:
            capability = spec.pop('removeCapability')
            caps = list(item['capabilities'])
            caps.remove(capability)
            item = dict(item, id=str(uuid.uuid5(uuid.NAMESPACE_URL, item['id'] + capability)),
                        capabilities=caps)
            indexed[item['id']] = item
        rows.append(dict(id=str(uuid.uuid5(uuid.NAMESPACE_URL, 'exercise-benchmark/' + case['key'] + '/' + variant)),
                         name=spec.pop('name'), equipmentId=item['id'] if item else None,
                         requiredAccessoryEquipmentIds=[x['id'] for x in gear if x['type'] == 'ACCESSORY'],
                         exerciseType=spec.pop('tracking'), bodyWeightPercentage=spec.pop('pct', None),
                         muscleGroups=spec.pop('primary'), secondaryMuscleGroups=[],
                         planningProfile=dict(inferred=spec)))
    return rows, indexed


def main():
    pairs = cases()
    inventory = generate.inputs()[2]
    generate.CACHE = Path('/tmp/mwa_transfer6')
    generate.CACHE.mkdir(exist_ok=True, mode=0o700)
    model = generate.resolve_llm_endpoint().model
    call = generate.make_call(generate.build_llm_client(max_retries=0), model)
    for variant in ('control', 'mutation'):
        rows, items = render(pairs, variant, inventory)
        folder = OUT / variant
        folder.mkdir(exist_ok=True, parents=True)
        generate.OUT = folder
        inputs = dict(model=model, exerciseDefinitions=rows, items=items)
        path = folder / 'source.json'
        if path.exists() and generate.read(path) != inputs:
            raise ValueError('Input drift, use a separate run folder')
        generate.save('source.json', inputs)
        for stage in ('mechanics', 'execution'):
            path = folder / (stage + '.json')
            if path.exists():
                result = generate.read(path)
            elif stage == 'mechanics':
                result = generate.mechanics.screen(rows, items, call, max_workers=5)
            else:
                result = generate.execution.audit(rows, items, prior, call, max_workers=5)
            if [x['id'] for x in result] != [x['id'] for x in rows]:
                raise ValueError('Mismatched identities')
            if not path.exists():
                generate.save(path.name, result)
            prior = result
            print(variant, stage, len(rows), flush=True)


if __name__ == '__main__':
    main()
