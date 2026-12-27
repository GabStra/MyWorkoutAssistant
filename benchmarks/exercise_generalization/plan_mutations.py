"""Offline one-change checks of the physical plan contract before language rendering."""
from collections import Counter

from benchmark import OUT, read, save
from exercise_library_generator_pkg.structured_discovery import ATTACHMENTS, resources, validate_plan


FOLDER = OUT / 'structured/holdout'
REVERSE = {'up': 'down', 'down': 'up', 'forward': 'back', 'back': 'forward',
           'left': 'right', 'right': 'left'}
CHECKS = ('Hand capacity', 'Support permission', 'Cable attachment', 'Cable direction',
          'Effort travel', 'Single-joint moment arm', 'Wearable load transfer', 'Static contact')


def mutations(plan, primary, supports):
    """Change one field in one plan or one permission in its scoped resources."""
    if plan['gripHands'] or plan['supportHands']:
        field, other = (('supportHands', 'gripHands') if plan['gripHands']
                        else ('gripHands', 'supportHands'))
        yield 'Hand capacity', field, dict(plan, **{field: 3 - plan[other]}), primary, supports
    for slot, role in plan['supports'].items():
        # Leave IDs and slot assignments in place, including every other device's permissions.
        reduced = dict(supports)
        permissions = dict(supports[slot]['roles'])
        del permissions[role]
        reduced[slot] = dict(supports[slot], roles=permissions)
        yield 'Support permission', f'{slot}.{role}', plan, primary, reduced
    if primary and primary['type'] == 'PLATELOADEDCABLE':
        cap = ATTACHMENTS[plan['contact']]
        reduced = dict(primary, capabilities=[x for x in primary['capabilities'] if x != cap])
        yield 'Cable attachment', cap, plan, reduced, supports
        if plan['mode'] in ('effort', 'eccentric'):
            yield 'Cable direction', 'anchor', dict(plan, anchor=REVERSE[plan['anchor']]), primary, supports
    if plan['mode'] in ('effort', 'eccentric'):
        yield 'Effort travel', 'travel', dict(plan, travel=REVERSE[plan['travel']]), primary, supports
    if plan['joint'] != 'multiple':
        yield 'Single-joint moment arm', 'lever', dict(plan, lever='through_pivot'), primary, supports
    if primary and primary['type'] == 'WEIGHTVEST':
        yield 'Wearable load transfer', 'torso', dict(plan, torso='resting'), primary, supports
    if plan['mode'] == 'brace':
        yield 'Static contact', 'travel', dict(plan, travel='up'), primary, supports


def evaluate(source, records):
    decisions = []
    rows = source['exerciseDefinitions']
    if len({r['id'] for r in rows}) != len(rows):
        raise ValueError('Duplicate control identity')
    for row in rows:
        key = row['id']
        plan = records[key]['plan']
        primary, supports = resources(source, {row['equipmentId']} if row['equipmentId'] else set())
        compiled = validate_plan(plan, primary, supports)
        for field in ('equipmentId', 'requiredAccessoryEquipmentIds', 'exerciseType', 'bodyWeightPercentage'):
            if compiled[field] != row[field]:
                raise ValueError(f'Control {key} has drifted at {field}')
        for check, change, candidate, item, slots in mutations(plan, primary, supports):
            if (candidate, item, slots) == (plan, primary, supports):
                raise ValueError(f'Ineffective mutation for {key} at {change}')
            try:
                validate_plan(candidate, item, slots)
            except ValueError as exc:
                reason = str(exc)
            else:
                reason = None
            decisions.append(dict(id=key, check=check, change=change, reason=reason))

    counts = {}
    for check in CHECKS:
        group = [d for d in decisions if d['check'] == check]
        reasons = Counter(d['reason'] for d in group if d['reason'] is not None)
        counts[check] = dict(attempted=len(group), rejected=sum(reasons.values()), reasons=dict(reasons))
    return dict(controls=len(rows), attempted=len(decisions),
                rejected=sum(c['rejected'] for c in counts.values()), checks=counts, decisions=decisions)


def run(folder=FOLDER):
    data = evaluate(read(folder / 'live/source.json'), read(folder / 'live/generation.json')['physicalPlans'])
    save(folder / 'plan-mutations.json', data)
    lines = ['# Physical plan contract checks', '',
             f"Revalidated {data['controls']} unmodified plans from the scored definitions. "
             f"The solver rejected {data['rejected']} of {data['attempted']} one-change tests.",
             '', 'Each eligible control contributes one test per applicable check, with one support '
             'test per linked role. Each test starts from the original plan. A dash means no eligible case. '
             'These are deterministic invariant checks. They do not measure novelty, rendering fidelity '
             'or detection on unseen movements.', '',
             '| Check | Rejected / tested | Rejection reasons |', '|---|---:|---|']
    for name, result in data['checks'].items():
        ratio = f"{result['rejected']}/{result['attempted']}" if result['attempted'] else '—'
        reasons = ' · '.join(f'{reason} ({n})' for reason, n in result['reasons'].items())
        lines.append(f"| {name} | {ratio} | {reasons or '—'} |")
    lines += ['', '[Per-case results](plan-mutations.json)', '']
    (folder / 'plan-mutations.md').write_text('\n'.join(lines))
    return data


if __name__ == '__main__':
    report = run()
    print(f"{report['controls']} controls, {report['rejected']}/{report['attempted']} mutations rejected")
    if report['attempted'] != report['rejected']:
        raise SystemExit('A structural mutation passed validation')
