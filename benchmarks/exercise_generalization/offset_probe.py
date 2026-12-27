"""Blind reconstruction of offset options skipped by live selection. No publication."""
from collections import Counter
import argparse

from benchmark import OUT, generate, read, save
from plan_generate import digest
from exercise_library_generator_pkg.structured_discovery import (
    assess_transfer, compile_cues, reconstruct, resources, validate_plan,
)


def main(live):
    folder = OUT / 'expanded/fresh'
    model = read(folder / 'live/run.json')['model']
    gear = read(folder / 'live/source.json')
    generation = read(folder / 'live/generation.json')
    generate.CACHE = folder / 'cache'
    if live:
        if model != generate.resolve_llm_endpoint().model:
            raise ValueError('Model changed')
        invoke = generate.make_call(generate.build_llm_client(max_retries=0), model)
    else:
        def invoke(messages):
            return (generate.CACHE / digest([model, messages])).read_text()

    entries = {}
    for scope in generation['inventoryScopes']:
        primary, supports = resources(gear, {r['id'] for r in gear['equipments'] if r['id'] in scope['scope']})
        coverage, = scope['mechanicalCoverage']
        for key, plan in coverage.get('offeredPlans', {}).items():
            if plan.get('extension', {}).get('kind') != 'offset' or key in scope['selections'][0]['selected']:
                continue
            validate_plan(plan, primary, supports)
            description = dict(name='', **compile_cues(plan, primary, supports))
            entries[f'P{len(entries)}'] = dict(description=description, plan=plan,
                                             primaryType=primary['type'], rigid=False)
    if not entries:
        raise ValueError('No unselected offset plans')
    observed = reconstruct(invoke, {key: entry['description'] for key, entry in entries.items()})
    results = assess_transfer(invoke, entries, observed)
    rows = [dict(**entry, **results[key]) for key, entry in entries.items()]
    save(folder.parent / 'offset-probe.json', rows)
    print(Counter(r['status'] for r in rows), 'correct load sides',
          sum(r['baseReading'].get('loadSide') == r['plan']['extension']['loadSide'] for r in rows))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live', action='store_true')
    main(parser.parse_args().live)
