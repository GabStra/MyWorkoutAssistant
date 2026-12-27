"""Reconsider the exact frozen screen decisions with only contemporaneous physical history."""
from collections import Counter
import sys
from benchmark import OUT, generate, read, save
from cue_fresh_score import attach_labels
from plan_generate import digest
from exercise_library_generator_pkg.mechanical_novelty import reconsider, screen
from exercise_library_generator_pkg.structured_discovery import _ask


def original(path, model):
    if path.name == 'fresh' and path.parent.name == 'contrast':
        return read(path / 'screen-results.json')
    labels = attach_labels(read(path / 'blind.json'), read(path / 'labels.json'))
    def cached(messages):
        return (OUT / 'contrast/paired/cache' / digest([model, messages])).read_text()

    def ask(prompt, data, expected):
        return _ask(cached, prompt, data, expected)

    rows = []
    for start in range(0, len(labels), 6):
        group = labels[start:start + 6]
        slots = {f'P{i}': dict(plan=r['plan'], description=r['description']) for i, r in enumerate(group)}
        receipt = {}
        screen(slots, read(path / 'history.json'), ask, receipt)
        for row in group:
            item, = [v for v in receipt['noveltyScreen'] if v['description'] == row['description'] and v['plan'] == row['plan']]
            rows.append(dict(row, **item))
    return rows


def main(live):
    folder = OUT / 'delta/paired'
    generate.CACHE = folder / 'cache'
    generate.CACHE.mkdir(parents=True, exist_ok=True)
    model = read(OUT / 'contrast/fresh/live/run.json')['model']
    if live:
        if model != generate.resolve_llm_endpoint().model:
            raise ValueError('Model changed')
        invoke = generate.make_call(generate.build_llm_client(max_retries=0), model)
    else:
        def invoke(messages):
            return (generate.CACHE / digest([model, messages])).read_text()

    def ask(prompt, data, expected):
        return _ask(invoke, prompt, data, expected)

    results = []
    for sample in ['expanded/fresh', 'phases/verified/fresh', 'contrast/fresh']:
        path = OUT / sample
        names = read(path / 'history.json')
        gear = read(path / 'live/source.json')
        history = read(path / 'live/discovery-history.json')
        scopes = read(path / 'live/generation.json')['inventoryScopes']
        for row in original(path, model):
            primary = row['primary']
            equipment = {g['name']: g['id'] for g in gear['equipments']}
            eid = None if primary == 'Body weight' else equipment[primary]
            scope, = [s for s in scopes if (eid or 'equipmentId must be null') in s['scope']]
            prior = [r for r in history if r['equipmentId'] == eid]
            prior.extend(r for r in scope['mechanicalCoverage'][0]['covered'] if r['source'] != 'history')
            record = dict(row, sample=sample, before=row['held'])
            reconsider(record, names, prior, ask, history)
            results.append(record)
    save(folder / 'verified.json', results)
    lines = ['# Paired novelty decisions', '',
             'The same earlier descriptions and first-pass judgments were used in both columns. '
             'These cases informed development. They are not an independent test of generalization.', '',
             '| Classification | Cases | Kept before | Kept now |', '|---|---:|---:|---:|']
    for novel in (True, False):
        group = [r for r in results if r['novel'] == novel]
        lines.append(f"| {'Novel' if novel else 'Repeat'} | {len(group)} | "
                     f"{sum(not r['before'] for r in group)} | {sum(not r['held'] for r in group)} |")
    lines += ['', '## Reopened for reconstruction', '']
    for row in results:
        if row['before'] and not row['held']:
            lines.append(f"- {row['description']['name']} ({row['difference']})")
    lines += ['', 'Reopening does not establish physical validity or final approval. '
              '[Decision evidence](verified.json) · [Fresh generation](../verified/coverage.md)']
    (folder / 'report.md').write_text('\n'.join(lines) + '\n')
    print(Counter((r['novel'], r['before'], r['held']) for r in results))
    for r in results:
        if r['before'] != r['held']:
            print(r['sample'], r['description']['name'], r['novel'], r['difference'])


if __name__ == '__main__':
    main('--live' in sys.argv)
