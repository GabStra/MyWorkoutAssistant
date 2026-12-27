"""Measure incremental support reviews on historical holds with contemporaneous inventories."""
from collections import Counter
import sys
from benchmark import OUT, generate, read, save
from plan_generate import digest
from exercise_library_generator_pkg.mechanical_novelty import comparisons, support_review, _tokens
from exercise_library_generator_pkg.structured_discovery import _ask


def main(live):
    folder = OUT / 'orientation/controls'
    generate.CACHE = folder / 'cache'
    generate.CACHE.mkdir(parents=True, exist_ok=True)
    model = read(OUT / 'bearing/fresh/live/run.json')['model']
    if live:
        if model != generate.resolve_llm_endpoint().model:
            raise ValueError('Model changed')
        invoke = generate.make_call(generate.build_llm_client(max_retries=0), model)
    else:
        def invoke(messages):
            return (generate.CACHE / digest([model, messages])).read_text()

    def ask(prompt, data, expected):
        return _ask(invoke, prompt, data, expected)

    rows = read(OUT / 'delta/paired/verified.json')
    rows.extend(dict(r, sample='delta/verified/fresh') for r in read(OUT / 'delta/verified/fresh/screen-results.json'))
    results = []
    for row in rows:
        path = OUT / row['sample']
        if not row['held'] or not row['closest'] or _tokens(row['closest']) == _tokens(row['description']['name']):
            continue
        gear = read(path / 'live/source.json')['equipments']
        equipment = {g['name']: g['id'] for g in gear}
        eid = None if row['primary'] == 'Body weight' else equipment[row['primary']]
        scopes = read(path / 'live/generation.json')['inventoryScopes']
        scope, = [s for s in scopes if (eid or 'equipmentId must be null') in s['scope']]
        history = read(path / 'live/discovery-history.json')
        prior = [r for r in history if r['equipmentId'] == eid]
        prior.extend(r for r in scope['mechanicalCoverage'][0]['covered'] if r['source'] != 'history')
        matches = comparisons(row['plan'], prior, bearing=True)
        if not matches or row.get('physicalReview'):
            continue
        support_review(row, read(path / 'history.json'), matches, history,
                       (eid, {g['id']: g['type'] for g in gear}), ask)
        if 'physicalReview' in row:
            results.append(row)
    save(folder / 'results.json', results)
    print(len(rows), 'historical cases', Counter((r['novel'], r['held']) for r in results))
    for r in results:
        print(r['description']['name'], r['novel'], r['physicalReview']['decision'])


if __name__ == '__main__':
    main('--live' in sys.argv)
