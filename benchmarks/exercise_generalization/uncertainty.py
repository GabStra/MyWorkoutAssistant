"""Recheck the same observations and descriptions. Never send labels to the provider."""
from collections import Counter
import json
import sys
from benchmark import OUT, generate, read, save
from exercise_library_generator_pkg.structured_discovery import assess_reconstructions

ROOT = OUT / 'structured/endpoints'
FOLDER = ROOT / 'uncertainty'


def prior(live):
    plans = {}
    for run in ('final', 'holdout'):
        plans.update(read(ROOT.parent / run / 'live/generation.json')['physicalPlans'])
    rows = read(ROOT / 'results.json')
    if live:
        generate.CACHE = FOLDER / 'cache'
        generate.CACHE.mkdir(exist_ok=True)
        model = generate.resolve_llm_endpoint().model
        call = generate.make_call(generate.build_llm_client(max_retries=0), model)

    def invoke(messages):
        path = FOLDER / 'prior-response.json'
        if live and not path.exists():
            save(path, dict(messages=messages, model=model, response=call(messages)))
        data = read(path)
        if data['messages'] != messages:
            raise ValueError('Prior input changed')
        return data['response']

    entries, observed = {}, {}
    for i, row in enumerate(rows):
        record = plans[row['id']]
        if record['candidate']['name'] != row['name']:
            raise ValueError('Identity mismatch')
        entries[str(i)] = dict(plan=record['plan'], description=record['cues'])
        observed[str(i)] = row['observed']
    results = assess_reconstructions(invoke, entries, observed, legacy_prompt=True)
    for i, row in enumerate(rows):
        result = results[str(i)]
        if row['errors'] != result['errors']:
            raise ValueError('Prior decision changed')
        yield dict(sample='Earlier', name=row['name'], verdict=row['verdict'], **result)


def recent():
    def records(path):
        return [r for s in read(path)['inventoryScopes'] for r in s.get('reconstructions', [])]

    old = records(ROOT / 'replay/live/generation.json')
    new = records(FOLDER / 'checked/live/generation.json')
    labels = read(ROOT / 'blind-reviews.json')
    for i, (a, b, label) in enumerate(zip(old, new, labels, strict=True), 1):
        if (dict(n=i, **a['description'], plan=a['plan']) != label['candidate']
                or any(a[k] != b[k] for k in ('plan', 'description', 'observed', 'errors'))):
            raise ValueError('Same-candidate replay failed')
        def invoke(messages):
            return json.dumps(dict(slot=b['second']))
        result = assess_reconstructions(invoke, {'slot': a}, {'slot': a['observed']})['slot']
        if json.loads(json.dumps(result)) != {k: b[k] for k in result}:
            raise ValueError('Production replay differs')
        yield dict(sample='Recent', name=a['description']['name'], verdict=label['verdict'], **result)


def main(live):
    FOLDER.mkdir(exist_ok=True)
    rows = list(prior(live))
    save(FOLDER / 'earlier.json', rows)
    rows.extend(recent())
    save(FOLDER / 'results.json', rows)
    lines = ['# Reconstruction decisions', '',
             'Same-candidate comparison on two development samples. REVIEW and REJECT both '
             'withhold the description. PASS still requires the separate fidelity and downstream reviews. '
             'The second reading uses the same provider with a different prompt. Agreement does not prove safety.', '',
             '| Sample | Description | Blind label | Original | Revised |',
             '|---|---|---|---|---|']
    for row in rows:
        old = 'Withheld' if row['errors'] else 'PASS'
        lines.append(f"| {row['sample']} | {row['name']} | {row['verdict']} | {old} | {row['status']} |")
    folder = FOLDER / 'checked/live'
    generation = read(folder / 'generation.json')
    source = read(folder / 'source.json')['exerciseDefinitions']
    audit = read(folder / 'execution.json')
    if not read(folder / 'stages.json')['replayVerified']:
        raise ValueError('Downstream replay incomplete')
    lines += ['', '## Downstream results for the recent sample', '',
              'The table above stops at reconstruction. Support questions, duplicate checks and '
              'planning review still apply. The isolated run made no changes to the library.', '']
    for scope in generation['inventoryScopes']:
        for reason in scope.get('needsReview', []):
            lines.append('- Held for review — ' + reason)
    for match in generation['update']['matched']:
        lines.append('- Already present — ' + match['name'])
    for row, decision in zip(source, audit, strict=True):
        if row['id'] != decision['id']:
            raise ValueError('Execution audit identity mismatch')
        lines.append(f"- {decision['status']} — {row['name']}")
    lines += ['', '[Both readings](results.json) · [Production scopes](checked/live/generation.json)']
    (FOLDER / 'report.md').write_text('\n'.join(lines) + '\n')
    print(Counter((r['verdict'], r['status']) for r in rows))


if __name__ == '__main__':
    main('--live' in sys.argv)
