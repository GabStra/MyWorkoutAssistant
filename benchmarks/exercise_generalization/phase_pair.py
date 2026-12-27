"""Re-evaluate the exact expanded sample with phase-aware blind reconstruction."""
import argparse
from shutil import copyfile

from benchmark import OUT, read, save
from cue_fresh_score import verify_cues, verify_reconstruction
from cue_replay import index
from downstream_replay import records
from plan_generate import blind_records, main as generate_sample

BASE = OUT / 'expanded/fresh'
DEST = OUT / 'phases/verified/paired'


def run():
    cache = DEST / 'cache'
    cache.mkdir(mode=0o700, parents=True, exist_ok=True)
    for path in (OUT / 'phases/final/paired/cache').iterdir():
        if path.is_file() and len(path.name) == 64 and not (cache / path.name).exists():
            copyfile(path, cache / path.name)
    generate_sample(expanded=True, downstream=DEST)


def checked(folder, phases):
    generation, selected, rows = index(folder)
    source = read(folder / 'live/source.json')
    verify_cues(generation, source)
    blind = blind_records(generation, source)
    if len(blind) != 53 or blind != read(folder / 'blind.json') or blind != read(BASE / 'blind.json'):
        raise ValueError('Different blind descriptions require independent labels')
    for record, row, case in zip(records(generation), rows.values(), blind, strict=True):
        verify_reconstruction(record, transfer=True, phases=phases)
        if any(case[k] != row[k] for k in ('plan', 'description')):
            raise ValueError('Plan identity or order changed')
        row['reconstruction'] = record['status']
    return selected, rows


def compare():
    for path in ('live/run.json', 'live/discovery-history.json', 'history.json'):
        if read(BASE / path) != read(DEST / path):
            raise ValueError(f'Original inputs changed in {path}')
    selected, before = checked(BASE, False)
    actual, after = checked(DEST, True)
    if actual != selected or before.keys() != after.keys():
        raise ValueError('Selected plans or scopes changed')
    pairs = []
    for key, case, label, old in zip(before, read(BASE / 'blind.json'), read(BASE / 'labels.json'),
                                     read(BASE / 'results.json'), strict=True):
        if (case != {k: label[k] for k in case} or label != {k: old[k] for k in label}
                or before[key]['reconstruction'] != old['reconstruction']
                or before[key]['outcome']['stage'] != old['stage']):
            raise ValueError('Original labels or decisions changed')
        pairs.append(dict(**label, before=before[key], after=after[key]))
    save(DEST / 'results.json', pairs)
    lines = ['# Paired phase reconstruction', '',
             'Both runs use identical selections, equipment, history and 53 blind descriptions. '
             'Assessments and novelty labels are reused from the original independent review. '
             'Counts are descriptions, including within-batch variants. Changed messages and downstream '
             'batch composition can change model judgments.', '',
             '| Independent assessment | Cases | Reconstruction before | Now | Audit before | Now |',
             '|---|---:|---:|---:|---:|---:|']
    for verdict in ('valid', 'problem', 'verify', 'valid and novel'):
        subset = [r for r in pairs if r['verdict'] == verdict or
                  (verdict == 'valid and novel' and r['novel'] and r['verdict'] == 'valid')]
        counts = [sum(r[t]['reconstruction'] == 'PASS' for r in subset) for t in ('before', 'after')]
        counts += [sum(r[t]['outcome']['stage'] == 'Audit PASS' for r in subset) for t in ('before', 'after')]
        lines.append(f'| {verdict} | {len(subset)} | ' + ' | '.join(map(str, counts)) + ' |')
    print(*lines[6:], sep='\n')
    lines += ['', '## All decisions', '',
              '| Case | Description | Assessment | Reconstruction before | Now | Final before | Now | New reasons |',
              '|---|---|---|---|---|---|---|---|']
    for row in pairs:
        old, new = row['before'], row['after']
        reason = ' · '.join(new['outcome']['reasons']).replace('|', '/').replace('\n', ' ')
        label = row['verdict'] + (' · novel' if row['novel'] else '')
        lines.append(f"| {row['n']} | {row['description']['name']} | {label} | {old['reconstruction']} | "
                     f"{new['reconstruction']} | {old['outcome']['stage']} | {new['outcome']['stage']} | "
                     f"{reason or '—'} |")
    lines += ['', '[Paired results](results.json) · [Blind review](../../../expanded/fresh/labels.json) · '
              '[Phase evidence](live/generation.json) · [Execution audit](live/execution.json)']
    (DEST / 'report.md').write_text('\n'.join(lines) + '\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live', action='store_true', help='Capture changed messages and verify the paired replay')
    if parser.parse_args().live:
        run()
    compare()
