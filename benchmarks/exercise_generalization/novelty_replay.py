"""Measure coverage on earlier unseen descriptions without indexing their own plans."""
import argparse
from collections import Counter
import json

from benchmark import OUT, generate, read, save
from plan_generate import cue_inputs, discovery_history, digest
from exercise_library_generator_pkg.mechanical_novelty import signature, uncovered
from exercise_library_generator_pkg.structured_discovery import _ask, enumerate_plans, resources
from exercise_library_generator_pkg.incremental import Update

DEST = OUT / 'novelty'
SAMPLE = OUT / 'transfer/fresh'


def compare(live):
    base, previous, gear, _ = cue_inputs(transfer=True)
    retained = Update(base, gear, None).retained
    history = discovery_history(gear, before_transfer=True)
    original = read(SAMPLE / 'live/run.json')
    if digest([previous, gear]) != original['inputDigest']:
        raise ValueError('Historical selection inputs changed')
    generate.CACHE = DEST / 'fresh/cache'
    model = original['model']
    if live:
        if generate.resolve_llm_endpoint().model != model:
            raise ValueError('Expected the original model')
        invoke = generate.make_call(generate.build_llm_client(max_retries=0), model)
    else:
        def invoke(messages):
            return (generate.CACHE / digest([model, messages])).read_text()

    def ask(prompt, data, expected):
        return _ask(invoke, prompt, data, expected)

    labels = iter(read(SAMPLE / 'results.json'))
    rows = []
    for scope in read(SAMPLE / 'live/generation.json')['inventoryScopes']:
        if not scope.get('reconstructions'):
            continue
        ids = {k['id'] for k in gear['equipments'] if k['id'] in scope['scope']}
        primary, supports = resources(gear, ids)
        receipt = {}
        plans = enumerate_plans(primary, supports, expanded=False)
        available = uncovered(plans, primary, supports, retained, history, ask, receipt)
        covered = {signature(r['plan'], supports): r for r in receipt['mechanicalCoverage'][0]['covered']}
        eligible = {signature(p, supports) for p in available}
        for entry in scope['reconstructions']:
            label = next(labels)
            if any(label[k] != entry[k] for k in ('plan', 'description')):
                raise ValueError('Prior descriptions and independent labels differ')
            key = signature(entry['plan'], supports)
            match = covered.get(key)
            if not match and key not in eligible:
                raise ValueError('Original plan missing from solver')
            rows.append(dict(n=label['n'], name=label['description']['name'], novel=label['novel'],
                             stage=label['stage'], matched=match,
                             exactPrior=any(item['equipmentId'] == (primary and primary['id'])
                                            and item['plan'] == entry['plan'] for item in history)))
    if next(labels, None) is not None or len(rows) != 20:
        raise ValueError('Original sample changed')
    save(DEST / 'holdout.json', rows)
    print(Counter((r['novel'], r['matched'] and r['matched']['source']) for r in rows))
    lines = ['# Historical novelty check', '',
             'The previous fresh sample is excluded from the index. The comparison uses the original library '
             'and older structured plans. Decisions show eligibility before the option limit and selection. '
             'Novelty labels were independently judged from prior names.', '',
             '| Description | Judged novel | Coverage | Matched movement | Identical earlier plan |',
             '|---|---|---|---|---|']
    for row in rows:
        match = row['matched'] or {}
        lines.append(f"| {row['name']} | {row['novel']} | {match.get('source', 'eligible')} | {match.get('name', '—')} | {row['exactPrior']} |")
    (DEST / 'report.md').write_text('\n'.join(lines) + '\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live', action='store_true')
    compare(parser.parse_args().live)
