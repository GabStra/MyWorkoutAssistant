"""Blind physical transfer tests, paired by input and by validator version."""
from pathlib import Path
from unittest.mock import patch
import hashlib
import json
import sys

from benchmark import generate, read, save, decisions, render, record, tasks, grade, metrics, paired, OUT
from exercise_library_generator_pkg import resistance

FOLDER = OUT / 'force'


def run(live):
    tests = read(FOLDER / 'transfer.json')
    if len(set(t['key'] for t in tests)) != len(tests) or any(
            len(t['change']) != 1 or not t['change'].keys() <= t['control'].keys() for t in tests):
        raise ValueError('Each test needs a unique identity and one changed field')
    generate.CACHE = Path('/tmp/mwa_force_transfer7')
    generate.CACHE.mkdir(exist_ok=True, mode=0o700)
    groups = {'before': [], 'after': []}
    for arm in ('control', 'mutation'):
        folder = FOLDER / 'transfer' / arm
        folder.mkdir(parents=True, exist_ok=True)
        rows, items = render(tests, arm, generate.inputs()[2])
        source = dict(rows=rows, items=items)
        if live:
            model = generate.resolve_llm_endpoint().model
            call = generate.make_call(generate.build_llm_client(max_retries=0), model)
            if (folder / 'source.json').exists() and source != read(folder / 'source.json'):
                raise ValueError('Input changed')
            save(folder / 'source.json', source)
            initial = generate.mechanics.screen(rows, items, call, max_workers=4)
            after = generate.execution.audit(rows, items, initial, call, max_workers=4)

            def offline(messages):
                key = hashlib.sha256(json.dumps([model, messages], sort_keys=True).encode()).hexdigest()
                return (generate.CACHE / key).read_text()

            with patch.object(resistance, 'apply', side_effect=lambda rows, items, results: results):
                before = generate.execution.audit(rows, items, initial, offline, max_workers=4)
            save(folder / 'before.json', before)
            save(folder / 'after.json', after)
            print('Completed', arm, len(rows), flush=True)
        if source != read(folder / 'source.json'):
            raise ValueError('Fixture drift')
        before, after = [decisions(rows, read(folder / (k + '.json'))) for k in groups]
        if resistance.apply(rows, items, before) != after:
            raise ValueError('Live and replayed decisions disagree')
        for t, row, a, z in zip(tests, rows, before, after, strict=True):
            for version, decision in [('before', a), ('after', z)]:
                label = dict(name=row['name'], verdict='valid' if arm == 'control' else 'problem',
                             reason='Unchanged control' if arm == 'control' else t['reason'])
                groups[version].append(record(version + '/' + arm + '/' + t['key'], t['principle'],
                                              label, decision, pair=t['key'], arm=arm))
    all_rows = groups['before'] + groups['after']
    path = FOLDER / 'transfer'
    if (path / 'grades.json').exists():
        if read(path / 'reason-tasks.json') != tasks(all_rows):
            raise ValueError('Grade inputs changed')
        grade(all_rows, read(path / 'grades.json'))
        exclusions = read(path / 'exclusions.json')
        summary = {}
        lines = ['# Blind resistance transfer', '',
                 'Each definition was scored before and after the force layer on identical upstream evidence. '
                 'The author had no access to the implementation or previous tests. '
                 'Two pairs required attachments missing from the control inventory. '
                 'The raw decisions retain both. The clean comparison excludes both arms of each invalid pair.', '',
                 '| Test | Control before → after | Mutation before → after | Expected defect | New reasons |',
                 '|---|---|---|---|---|']
        for k, v in groups.items():
            clean = [r for r in v if r['pair'] not in exclusions]
            summary[k] = dict(metrics(clean), paired=paired(clean), raw=metrics(v))
        def cell(x):
            return x.replace('|', '/').replace('\n', ' ')
        for i, t in enumerate(tests):
            j = i + len(tests)
            old, new = groups['before'], groups['after']
            label = t['control']['name'] + (' (excluded)' if t['key'] in exclusions else '')
            lines.append('| ' + ' | '.join(map(cell, [label, old[i]['status'] + ' → ' + new[i]['status'],
                         old[j]['status'] + ' → ' + new[j]['status'], t['reason'],
                         ' · '.join(new[j]['actual']) or '—'])) + ' |')
        lines.extend(['', *exclusions.values(), ''])
        save(path / 'metrics.json', summary)
        (path / 'report.md').write_text('\n'.join(lines))
    else:
        save(path / 'reason-tasks.json', tasks(all_rows))
    save(path / 'decisions.json', groups)


if __name__ == '__main__':
    run('--live' in sys.argv)
