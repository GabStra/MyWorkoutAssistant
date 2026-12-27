"""Rebuild every option, validate the actual choices, and mutate the whole space."""
from benchmark import OUT, read, save
from plan_mutations import evaluate, run
from exercise_library_generator_pkg.plan_cues import compile_cues
from exercise_library_generator_pkg.structured_discovery import (
    diverse, enumerate_plans, resources, validate_plan,
)


def main(kinematics=False):
    folder = OUT / ('structured/kinematics' if kinematics else 'structured/constraints')
    source = read(folder / 'live/source.json')
    scopes = read(folder / 'live/generation.json')['inventoryScopes']
    controls, plans = [], {}
    for i, (scope, item) in enumerate(zip(scopes, [None, *source['equipments']], strict=True)):
        primary, supports = resources(source, {item['id']} if item else set())
        options = enumerate_plans(primary, supports, expanded=False, legacy_contacts=not kinematics)
        offered = {f'C{n}': p for n, p in enumerate(diverse(options))}
        selection, = scope['selections']
        keys = selection['selected']
        if (len(options) != scope['enumeratedPlans'] or len(offered) != selection['offered']
                or len(set(keys)) != len(keys) or len(keys) != scope['validatedPlans']):
            raise ValueError(f'Option counts changed for scope {i}')
        selected = [offered[key] for key in keys]
        for record in scope.get('reconstructions', []):
            if record['plan'] not in selected:
                raise ValueError('Unselected plan reached reconstruction')
        for n, plan in enumerate(options):
            if kinematics:
                cues = compile_cues(plan, primary, supports)
                renamed = dict(primary, name='Unrelated') if primary else None
                if cues != compile_cues(plan, renamed, supports):
                    raise ValueError('Cue generation depends on equipment display name')
            key = f'{i}/{n}'
            controls.append(dict(id=key, **validate_plan(plan, primary, supports)))
            plans[key] = dict(plan=plan)
    data = evaluate(dict(source, exerciseDefinitions=controls), plans)
    data.pop('decisions')
    save(folder / 'space-checks.json', data)
    print(data['controls'], 'options,', data['rejected'], 'rejected of', data['attempted'])
    if data['attempted'] != data['rejected']:
        raise ValueError('A deliberately invalid plan was accepted')
    run(folder)


if __name__ == '__main__':
    import sys
    main('--kinematics' in sys.argv)
