"""Offline movement-pattern coverage before novelty screening or model selection."""
from collections import Counter

from benchmark import OUT, read, save
from plan_generate import digest
from history_replay import INCREMENTAL
from families import family
from exercise_library_generator_pkg.constraint_space import proposals
from exercise_library_generator_pkg.generator import PULLEY_POSITION_CAPABILITIES
from exercise_library_generator_pkg.plan_cues import MOTION, compile_cues
from exercise_library_generator_pkg.plan_evidence import transfer_questions
from exercise_library_generator_pkg.structured_discovery import (
    ATTACHMENTS, FIELDS, ROLES, _vocabulary, additional_plans, enumerate_plans, resources,
)
from workout_generator_pkg.library_profiles import validate_profile


def expanded_inventory(gear):
    """Probe only missing attachment, anchor and accessory capabilities in memory."""
    supports = gear['accessoryEquipments']
    present = {cap for item in supports for cap in item['capabilities']}
    missing = sorted({cap for caps in ROLES.values() for cap in caps} - present)
    probes = [dict(id=cap, name=cap, capabilities=[cap]) for cap in missing]
    cable = sorted(set(ATTACHMENTS.values()) | PULLEY_POSITION_CAPABILITIES)
    return dict(accessoryEquipments=supports + probes, equipments=[
        dict(item, capabilities=sorted(set(item.get('capabilities', [])) | set(cable)))
        if item['type'] == 'PLATELOADEDCABLE' else item for item in gear['equipments']])


def measure(gear, blind=None):
    _, supports = resources(gear, set())
    raw, plans, clear, motions = Counter(), Counter(), Counter(), Counter()
    for primary in [None, *gear['equipments']]:
        raw.update(p['pattern'] for p in proposals(primary, supports, _vocabulary(primary)))
        extra = list(additional_plans(primary, supports))
        raw.update(p['pattern'] for p in extra)
        for plan in enumerate_plans(primary, supports):
            cues = compile_cues(plan, primary, supports)
            if blind is not None and plan in extra:
                blind.append(dict(primary=primary['name'] if primary else 'Body weight', plan=plan,
                                  description=cues, supports={k: supports[k]['name'] for k in plan['supports']}))
            plans[plan['pattern']] += 1
            motions[plan['motion']] += 1
            if not transfer_questions(plan, primary and primary['type']):
                clear[plan['pattern']] += 1
    return raw, plans, clear, motions


def main():
    active = read(INCREMENTAL / 'quality-audit/active.json')
    inventory = {item['id']: item for k in ('equipments', 'accessoryEquipments') for item in active[k]}
    rows = active['exerciseDefinitions']
    broad = Counter(family(row) for row in rows)
    labels = []
    for row in rows:
        profile = row.get('planningProfile')
        if profile:
            validate_profile(profile, row, inventory)
            if profile['inferred'].get('patterns'):
                labels.append(set(profile['inferred']['patterns']))
    counts = Counter(k for group in labels for k in group)
    blind = []
    raw, plans, clear, motions = measure(active, blind)
    _, expanded, _, _ = measure(expanded_inventory(active))
    vocabulary = FIELDS['pattern'].split()
    if (set(plans) | set(counts) | set(expanded)) - set(vocabulary):
        raise ValueError('Unrecognized movement pattern')
    missing = set(vocabulary) - plans.keys()
    lines = ['# Movement pattern coverage', '',
             f'{sum(plans.values())} validated plans compiled cues across {len(plans)} of {len(vocabulary)} '
             f'pattern labels. {sum(clear.values())} cleared initial load-transfer checks before novelty screening.',
             '', '| Primary pattern | Base proposals | Valid plans | Transfer clear | Expanded gear | Active labels |',
             '|---|---:|---:|---:|---:|---:|']
    for k in vocabulary:
        lines.append(f'| {k} | {raw[k]} | {plans[k]} | {clear[k]} | {expanded[k]} | {counts[k]} |')
    lines += ['', '## Interpreting the gaps', '',
              f'{len(missing - raw.keys())} missing labels had no base proposals. The expanded inventory yielded '
              f'{sum(expanded.values())} plans and {len(expanded)} labels. '
              f'It recovered {len(missing & expanded.keys())} missing labels after adding modeled support capabilities, '
              'cable attachments and pulley positions to a temporary inventory. The probe keeps the same primary '
              'implements and does not change the active library.', '',
              f'{len(labels)} of {len(rows)} active definitions have bound reviewed pattern labels. '
              f'{len(rows) - len(labels)} are unclassified here. Labels can overlap. '
              f'{sum(bool(group & missing) for group in labels)} labeled definitions include a missing pattern, '
              f'and {sum(group <= missing for group in labels)} have only missing labels.', '',
              f'The separate benchmark family classifier flags {broad["carry"]} carry or loaded-walk entries '
              f'and {broad["trunk_rotation"]} trunk rotation or anti-rotation entries. These text-based groups '
              'are leads for investigating gaps and do not supply missing reviewed labels.', '',
              'Base proposals precede validation, deduplication and plan extensions. Valid plans include extensions '
              'and count each linked sequence once under its first stage. A vocabulary token gives no guarantee '
              'of a matching proposal or usable cues. Missing primary labels do not establish that all related '
              f'joint actions are absent. The plans include {motions["flex"]} flex and {motions["extend"]} extend '
              f'actions, and {motions["rotate"]} rotate actions. The other label is a catch-all.', '',
              'Motion tokens with no single-joint cue mapping outside the special compound, rotation, hold and cycle '
              'branches include ' + ', '.join(sorted(set(FIELDS['motion'].split()) - MOTION.keys()
                                                      - {'compound', 'rotate', 'hold', 'cycle'})) + '.', '']
    path = OUT / 'families/families.md'
    path.parent.mkdir(parents=True, exist_ok=True)
    save(path.parent / 'plans-blind.json', [dict(n=i, **r) for i, r in enumerate(sorted(blind, key=digest), 1)])
    path.write_text('\n'.join(lines))
    print(path)


if __name__ == '__main__':
    main()
