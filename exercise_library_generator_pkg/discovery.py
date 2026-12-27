"""Equipment-bound catalogue discovery and publication checks."""
from itertools import product

from workout_generator_pkg.exercise_naming import setup_name_key
from . import generator as g
from .movement_catalogue import MOVEMENTS
from .physical_requirements import issues, require_supported


def discover(equipment):
    """Match each requirement to one physical item, including implied capabilities."""
    primary_ids, accessory_ids = g._equipment_ids(equipment)
    items = g._all_equipment_items(equipment)
    if len(items) != sum(len(equipment.get(k, [])) for k in ('equipments', 'accessoryEquipments')):
        raise ValueError('Missing or ambiguous equipment identity')
    available = {key: g._capabilities_for_equipment_ids(equipment, {key}) for key in items}
    candidates, exclusions = [], []
    for rule in MOVEMENTS:
        kind = rule['primary']
        primaries = [key for key in sorted(primary_ids) if items[key].get('type') == kind] if kind else [None]
        eligible = [key for key in primaries if set(rule['capabilities']) <= available.get(key, set())]
        supports = [[key for key in sorted(accessory_ids) if set(group) <= available[key]]
                    for group in rule['supports']]
        missing = []
        if not primaries:
            missing.append(kind)
        elif not eligible:
            missing.append(f"{kind} with {' + '.join(rule['capabilities'])}")
        missing.extend(' + '.join(group) for group, matches in zip(rule['supports'], supports) if not matches)
        setups = [(key, ids) for key in eligible for ids in product(*supports) if len(set(ids)) == len(ids)]
        if not setups:
            exclusions.append(dict(name=rule['name'], primary=kind, missing=missing or ['distinct supports']))
            continue
        for key, ids in setups:
            bodyweight = rule['percentage'] is not None
            requirements = [*rule['capabilities'], *(cap for group in rule['supports'] for cap in group)]
            candidate = dict(
                name=rule['name'], exerciseType='BODY_WEIGHT' if bodyweight else 'WEIGHT',
                equipmentId=key, requiredAccessoryEquipmentIds=list(ids),
                requiredCapabilities=list(dict.fromkeys(requirements)),
                bodyWeightPercentage=rule['percentage'], exerciseCategory=rule['category'],
            )
            if bodyweight and key:
                candidate['resistanceMode'] = 'BODY_WEIGHT_PLUS_LOAD'
            reasons = issues(candidate, equipment)
            if reasons:
                exclusions.append(dict(name=rule['name'], primary=kind, missing=reasons))
            else:
                candidates.append(g._validate_candidate(candidate, equipment))
    return candidates, exclusions


def configuration(item, equipment_by_id):
    primary = item.get('equipmentId')
    label = setup_name_key(item['name'], equipment_by_id.get(primary, {}).get('type'))
    return label, primary, tuple(sorted(item.get('requiredAccessoryEquipmentIds', [])))


def check_publication(candidates, definitions, equipment):
    """Review may exclude movements or correct muscles, never substitute setups."""
    items = g._all_equipment_items(equipment)
    source = {g._candidate_key(row): row for row in candidates}
    require_supported(definitions, equipment)
    published = {}
    for row in definitions:
        original = source.get(g._candidate_key(row))
        if original is None or original.get('bodyWeightPercentage') != row.get('bodyWeightPercentage'):
            raise ValueError(f"{row['name']}: published setup differs from validated inventory")
        key = selection_key(row, items)
        if key in published:
            raise ValueError(f"Conflicting exercise configurations: {published[key]} and {row['name']}")
        published[key] = row['name']


# Only unqualified labels on the same implement and supports are alternatives.
# Keep historical IDs, tracking modes, and explicit technique variants distinct.
_ALTERNATIVES = {
    ("BARBELL", "barbell push jerk"): "barbell power jerk",
    ("WEIGHTVEST", "weighted vest romanian deadlift"): "weighted vest good morning",
    ("WEIGHTVEST", "weighted vest scissor kick"): "weighted vest flutter kick",
    ("DUMBBELL", "dumbbell plank pull through"): "dumbbell plank drag",
    ("DUMBBELLS", "dumbbell devil press"): "dumbbell devil s press",
    ("DUMBBELL", "dumbbell bottom up carry"): "single arm dumbbell bottoms up carry",
}


def selection_key(row, items):
    label, primary, supports = configuration(row, items)
    kind = items.get(primary, {}).get("type")
    canonical = _ALTERNATIVES.get((kind, label), label)
    return canonical, primary, supports
