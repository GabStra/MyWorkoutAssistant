"""Revalidate all solver options including the extensions, independently of selection."""
from collections import Counter
from copy import deepcopy

from benchmark import OUT, generate, save
from plan_mutations import evaluate
from exercise_library_generator_pkg.structured_discovery import compile_cues, enumerate_plans, resources, validate_plan


def corrupt(extra):
    changed = deepcopy(extra)
    if extra['kind'] == 'sequence':
        changed['handoff'] = 'thigh' if extra['handoff'] == 'shoulder' else 'shoulder'
        yield changed
        changed = deepcopy(extra)
        changed['following']['travel'] = 'down'
    elif extra['kind'] == 'diagonal':
        changed['travel'][1] = changed['anchor'][1]
        yield changed
        changed = deepcopy(extra)
        changed['anchor'] = changed['anchor'][:1]
    elif extra['kind'] == 'base':
        changed['support'] = 'unsupported_surface'
    else:
        changed['loadSide'] = 'unassigned'
    yield changed


def main():
    gear = generate.inputs()[2]
    rows, plans = [], {}
    counts, rejected = Counter(), Counter()
    for i, item in enumerate([None, *gear['equipments']]):
        primary, supports = resources(gear, {item['id']} if item else set())
        old = enumerate_plans(primary, supports, expanded=False)
        options = enumerate_plans(primary, supports)
        if options[:len(old)] != old:
            raise ValueError('Original plan set changed')
        for n, plan in enumerate(options):
            key = f'{i}/{n}'
            rows.append(dict(id=key, **validate_plan(plan, primary, supports)))
            plans[key] = dict(plan=plan)
            cues = compile_cues(plan, primary, supports)
            renamed = dict(primary, name='Unrelated') if primary else None
            if compile_cues(plan, renamed, supports) != cues:
                raise ValueError('Cue generation depends on display name')
            if 'extension' not in plan:
                counts['original'] += 1
                continue
            extra = plan['extension']
            counts[extra['kind']] += 1
            for invalid in corrupt(extra):
                try:
                    validate_plan(dict(plan, extension=invalid), primary, supports)
                except ValueError:
                    rejected[extra['kind']] += 1
                else:
                    raise ValueError(f'Corrupted extension accepted for {key}')
    data = evaluate(dict(gear, exerciseDefinitions=rows), plans)
    if data['attempted'] != data['rejected']:
        raise ValueError('Existing invariant failed on the expanded space')
    data.pop('decisions')
    data.update(options=counts, extensionMutationsRejected=rejected)
    (OUT / 'expanded').mkdir(exist_ok=True)
    save(OUT / 'expanded/space-checks.json', data)
    print(counts, data['rejected'], 'standard mutations rejected,', sum(rejected.values()), 'extension mutations rejected')


if __name__ == '__main__':
    main()
