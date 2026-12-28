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


def bind_resistance(row, items, equipment, report):
    from .movement_keys import resistance_owner

    owner = resistance_owner(row, items)
    if (row['exerciseType'] != 'BODY_WEIGHT' or not owner or row.get('equipmentId')
            or not items[owner].get('availableWeights')):
        return row
    supports = [key for key in row['requiredAccessoryEquipmentIds'] if key != owner]
    bound = g._validate_candidate(dict(row, equipmentId=owner, requiredAccessoryEquipmentIds=supports,
                                       resistanceMode='BODY_WEIGHT_PLUS_LOAD'), equipment)
    report.setdefault('loadBindings', []).append(dict(name=row['name'], equipmentId=owner))
    return bound


def canonical_inventory(rows, items, call, workers, report, *, existing=()):
    """Resolve equivalent proposals before paying for definitions and planning."""
    from .catalogue_review import _compare
    from .execution import _ask
    from .motion_evidence import Motion
    from .movement_contract import _facts
    from .movement_keys import physical_pairs, physical_setup
    from .semantic_neighbors import inventory_pairs
    from .movement_trace import _FIELDS, _READ, _valid_trace

    new_count = len(rows)
    references = [r for r in existing if _facts(r).get('setupCue') and _facts(r).get('executionCue')]
    rows = [*rows, *references]
    records = [dict(row, id=i) for i, row in enumerate(rows)]
    descriptions = {i: [r['name'], r.get('movementKey') or r['name']] for i, r in enumerate(rows)}
    prompt = _READ.replace('from setup and execution only', 'from the inventory proposal') + (
        ' Infer the conventional full repetition from name and movement key. Use unknown if ambiguous.')
    proposals = [(i, desc) for i, desc in descriptions.items() if rows[i]['exerciseType'] in ('BODY_WEIGHT', 'WEIGHT')]
    traces = _ask([(i, d) for i, d in proposals if i < new_count], call, prompt, _FIELDS, workers, 5, _valid_trace)
    motions = {i: Motion.read(t, {}) for i, t in traces.items()}
    candidates = set(physical_pairs(records, items, motions))
    semantic = {(a, b) for a, b in inventory_pairs(proposals)
                if a < new_count and physical_setup(rows[a], items) == physical_setup(rows[b], items)}

    def evidence(i):
        row = rows[i]
        owner, _, support_ids = physical_setup(row, items)
        load = items.get(owner, {}).get('name')
        supports = [items[k]['name'] for k in support_ids]
        facts = _facts(row)
        return [*descriptions[i], f'Load: {load}. Supports: {supports}.',
                *[cap for cap in row.get('requiredCapabilities', ()) if not cap.startswith('USE_EQUIPMENT:')],
                *[facts[k] for k in ('setupCue', 'executionCue') if facts.get(k)]]

    pairs = [((a, b), dict(left=evidence(a), right=evidence(b)))
             for a, b in sorted(candidates | semantic)
             if rows[a]['exerciseType'] == rows[b]['exerciseType']
             and (b >= new_count or set(rows[a]['requiredCapabilities']) == set(rows[b]['requiredCapabilities']))]
    prompt = """Compare two inventory proposals as data. The load and supports are authoritative.
Return same only for the same conventional movement with matching posture, contacts, limb use,
grip, load placement, joint task, resistance direction and range. Verify the movement key
against the title. Unprescribed programming and hypothetical variants are not differences.
Any distinguishing technique or explicit modifier must be preserved. If the task is unclear
or the title contradicts its equipment, return uncertain."""
    answers = _compare(pairs, call, prompt, 'same different', workers)
    reverse = [((a, b), dict(left=r['right'], right=r['left'])) for (a, b), r in pairs
               if answers.get((a, b), {}).get('verdict') == 'same']
    verified = _compare(reverse, call, 'Look for any distinguishing physical feature. ' + prompt,
                        'same different', workers)
    report['identitySearch'] = dict(proposals=len(proposals), traces=len(traces),
                                    physical=len(candidates), semanticOnly=len(semantic - candidates),
                                    compared=len(pairs))
    removed, retained = set(), set(range(new_count, len(rows)))
    rebound = {r['name'] for r in report.get('loadBindings', [])}
    for pair, _ in sorted(pairs, key=lambda p: p[0][1] < new_count):
        if verified.get(pair, {}).get('verdict') != 'same' or removed.intersection(pair):
            continue
        # A previously retained representative must not disappear through a chain.
        keep, drop = sorted(pair, key=lambda i: (i not in retained, rows[i]['name'] in rebound))
        if drop in retained:
            continue
        retained.add(keep)
        removed.add(drop)
        report['filtered'].append(f"{rows[drop]['name']}: equivalent movement to {rows[keep]['name']}")
        report.setdefault('canonicalMatches', []).append(dict(
            kept=rows[keep]['name'], removed=rows[drop]['name'],
            method='physical' if pair in candidates else 'embedding',
            evidence=[answers[pair], verified[pair]], traces=[traces.get(i) for i in (keep, drop)]))
    return [r for i, r in enumerate(rows[:new_count]) if i not in removed]
