"""Blind, paired comparison of the shared physical representation on frozen descriptions."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json

from benchmark import OUT, generate, read, save, verify_manifest
from plan_generate import digest
from exercise_library_generator_pkg.structured_discovery import assess_physics, reconstruct

ROOT = OUT / 'structured'
FOLDER = ROOT / 'shared'
SAMPLES = {'constraints': 35, 'fresh': 17}
STATUSES = ('PASS', 'REVIEW', 'REJECT')


def inputs():
    batches = []
    for sample, expected in SAMPLES.items():
        folder = ROOT / sample
        verify_manifest(folder / 'evidence.sha256', folder)
        labels = read(folder / 'labels.json')
        scopes = read(folder / 'live/generation.json')['inventoryScopes']
        if len(labels) != expected or len(scopes) != 7:
            raise ValueError(f'Unexpected coverage in {sample}')
        index = 0
        for scope in scopes:
            records = scope.get('reconstructions', [])
            for start in range(0, len(records), 5):
                batch = []
                for record in records[start:start + 5]:
                    label = labels[index]
                    index += 1
                    if (label['n'] != index or label['description'] != record['description']
                            or label['plan'] != record['plan'] or record['status'] not in STATUSES
                            or label['verdict'] not in ('problem', 'valid', 'verify')):
                        raise ValueError(f'Unmatched record {sample}/{index}')
                    batch.append(dict(sample=sample, before=record['status'], **label))
                batches.append(batch)
        if index != expected:
            raise ValueError(f'Incomplete sample {sample}')
    return batches


def evaluate(batch, model, call=None):
    rows = {f'P{i}': r for i, r in enumerate(batch)}
    cues = {k: {field: r['description'][field] for field in ('setupCue', 'executionCue')}
            for k, r in rows.items()}
    messages_used = []

    def invoke(messages):
        payload = json.loads(messages[-1]['content'])
        slots = payload['slots']
        if not slots or any(k not in cues or data != cues[k] for k, data in slots.items()):
            raise ValueError('Blind input changed')
        signature = digest([model, messages])
        path = FOLDER / 'cache' / signature
        if not path.exists():
            if call is None:
                raise ValueError(f'Missing cached response {signature}')
            call(messages)
        response = path.read_text()
        messages_used.append([signature, digest(response)])
        return response

    observations = reconstruct(invoke, cues)
    entries = {k: dict(plan=r['plan'], description=cues[k]) for k, r in rows.items()}
    decisions = assess_physics(invoke, entries, observations)
    if decisions.keys() != rows.keys() or any(v['status'] not in STATUSES for v in decisions.values()):
        raise ValueError('Incomplete reconstruction')
    return dict(calls=messages_used, rows=[dict(**r, after=decisions[k]['status'], evidence=decisions[k])
                                          for k, r in rows.items()])


def report(rows):
    lines = ['# Shared mechanics replay', '',
             'Each description and plan was matched to its original independent assessment. '
             'Only setup and execution cues were re-extracted. Both REVIEW and REJECT withhold a case. '
             'A pass here still requires downstream checks. These are development samples. '
             'Model variation and batch composition can affect this comparison. '
             'After the first replay, additional consistency checks were developed using the same cases. '
             'The [initial readings](results.json) are preserved for comparison.', '',
             '| Sample | Blind label | Cases | Old passes | New passes | New reviews | New rejections |',
             '|---|---|---:|---:|---:|---:|---:|']
    for sample in [*SAMPLES, 'Combined']:
        group = [r for r in rows if sample in (r['sample'], 'Combined')]
        for verdict in ('valid', 'problem', 'verify'):
            subset = [r for r in group if r['verdict'] == verdict]
            counts = [sum(r['before'] == 'PASS' for r in subset)]
            counts += [sum(r['after'] == status for r in subset) for status in STATUSES]
            lines.append(f"| {sample} | {verdict} | {len(subset)} | " + ' | '.join(map(str, counts)) + ' |')
        def errors(stage, label):
            return sum(r['verdict'] == label and (r[stage] == 'PASS') == (label == 'problem') for r in group)
        print(sample, 'valid withheld', errors('before', 'valid'), '->', errors('after', 'valid'),
              'problems passed', errors('before', 'problem'), '->', errors('after', 'problem'),
              'changed', sum(r['before'] != r['after'] for r in group))
    lines += ['', '## Changed decisions', '', '| Sample | Description | Blind label | Old | New |',
              '|---|---|---|---|---|']
    for r in rows:
        if r['before'] != r['after']:
            lines.append(f"| {r['sample']}/{r['n']} | {r['description']['name']} | {r['verdict']} "
                         f"| {r['before']} | {r['after']} |")
    lines += ['', '[All observations and decisions](checked.json) · [Frozen request and response hashes](calls.json)']
    (FOLDER / 'report.md').write_text('\n'.join(lines) + '\n')


def main(live):
    batches = inputs()
    manifest = FOLDER / 'inputs.json'
    if live:
        generate.CACHE = FOLDER / 'cache'
        generate.CACHE.mkdir(parents=True, exist_ok=True)
        model = generate.resolve_llm_endpoint().model
    else:
        model = read(manifest)['model']
    identity = dict(model=model, samples=SAMPLES, digest=digest(batches))
    if live and not manifest.exists():
        save(manifest, identity)
    if read(manifest) != identity:
        raise ValueError('Stored sample or model differs')
    if live:
        call = generate.make_call(generate.build_llm_client(max_retries=0), model)
        with ThreadPoolExecutor(max_workers=4) as pool:
            captured = list(pool.map(lambda b: evaluate(b, model, call), batches))
    replay = [evaluate(batch, model) for batch in batches]
    if live and replay != captured:
        raise ValueError('Offline replay differs from live decisions')
    rows = [r for batch in replay for r in batch['rows']]
    for name, value in [('calls', [b['calls'] for b in replay]), ('checked', rows)]:
        path = FOLDER / f'{name}.json'
        if live and not path.exists():
            save(path, value)
        if digest(read(path)) != digest(value):
            raise ValueError(f'Frozen {name} changed')
    report(rows)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live', action='store_true', help='Capture missing blind readings and verify offline replay')
    main(parser.parse_args().live)
