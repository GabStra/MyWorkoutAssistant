"""Reconstruct prior structured cues blind, then compare to plans and frozen labels."""
from collections import Counter
import sys
from benchmark import OUT, generate, read, save
from exercise_library_generator_pkg.structured_discovery import reconstruct, reconstruction_errors

ROOT = OUT / 'structured'


def score_fresh(folder):
    def records(path):
        return [r for s in read(path)['inventoryScopes'] for r in s.get('reconstructions', [])]

    original = records(folder / 'live/generation.json')
    replay = records(folder / 'replay/live/generation.json')
    reviews = read(folder / 'blind-reviews.json')
    scores = Counter()
    lines = ['# Blind reconstruction replay', '',
             'These nine fresh descriptions were assessed before publication filtering. '
             'The first run rejected all nine. A change to when limb geometry applies was '
             'tested against the same inputs and observations. This is a development sample.', '',
             '| Description | Blind review | Reconstruction | Reason |',
             '|---|---|---|---|']
    for i, (before, after, label) in enumerate(zip(original, replay, reviews, strict=True), 1):
        candidate = dict(n=i, **after['description'], plan=after['plan'])
        if candidate != label['candidate'] or any(before[k] != after[k] for k in ('plan', 'description', 'observed')):
            raise ValueError(f'Candidate or reconstruction changed at {i}')
        errors = reconstruction_errors(after['plan'], after['observed'])
        if errors != after['errors']:
            raise ValueError(f'Production decision changed at {i}')
        scores[label['verdict'], bool(errors)] += 1
        status = 'Withheld' if errors else 'Passed'
        lines.append(f"| {candidate['name']} | {label['verdict']} | {status} | {' · '.join(errors) or '—'} |")
    lines += ['', '## Counts', '']
    for category in ('problem', 'valid', 'verify'):
        held = scores[category, True]
        lines.append(f'- Withheld {held} of {held + scores[category, False]} classified as {category}.')
    lines += ['', 'A rejection can reflect missing evidence or extraction error. '
              'The blind labels are model-assisted. They do not establish hardware safety or novelty.', '',
              '[Independent reasons](blind-reviews.json) · [Production receipts](replay/live/generation.json) · '
              '[Earlier seven cases](results.json)']
    (folder / 'report.md').write_text('\n'.join(lines) + '\n')
    print('Fresh:', scores)


def main(live):
    folder = ROOT / 'endpoints'
    folder.mkdir(exist_ok=True)
    records = []
    for sample in ['final', 'holdout']:
        base = ROOT / sample / 'live'
        plans = read(base / 'generation.json')['physicalPlans']
        labels = read(base / 'blind-reviews.json')
        for label in labels:
            record = plans[label['id']]
            assert record['candidate']['name'] == label['name']
            records.append((label, record))
    if live:
        generate.CACHE = folder / 'cache'
        generate.CACHE.mkdir(exist_ok=True)
        model = generate.resolve_llm_endpoint().model
        invoke = generate.make_call(generate.build_llm_client(max_retries=0), model)
    results = []
    for start in range(0, len(records), 4):
        batch = {f'P{i}': row for i, row in enumerate(records[start:start+4])}
        path = folder / f'batch-{start}.json'
        def replay(messages):
            if live and not path.exists():
                save(path, dict(messages=messages, response=invoke(messages), model=model))
            data = read(path)
            if data['messages'] != messages:
                raise ValueError('Reconstruction inputs changed')
            return data['response']
        observations = reconstruct(replay, {k: record['cues'] for k, (_, record) in batch.items()}, legacy_prompt=True)
        for key, (label, record) in batch.items():
            errors = reconstruction_errors(record['plan'], observations[key])
            results.append(dict(**label, errors=errors, observed=observations[key]))
            print(label['name'], label['verdict'], errors)
    save(folder / 'results.json', results)
    if (folder / 'blind-reviews.json').exists():
        score_fresh(folder)
    print(Counter((r['verdict'], bool(r['errors'])) for r in results))


if __name__ == '__main__':
    main('--live' in sys.argv)
