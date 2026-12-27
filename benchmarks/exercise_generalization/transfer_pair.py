"""Re-run the same selections, checking exact inventory, plans and blind labels."""
import argparse
from collections import Counter
from pathlib import Path
from shutil import copyfile

from benchmark import OUT, read, save
from cue_fresh_score import verify_cues, verify_reconstruction
from cue_replay import index
from downstream_replay import records
from plan_generate import blind_records, main as generate_sample

BASE = OUT / 'cues/paired'
FIRST = OUT / 'transfer/paired'
DEST = OUT / 'transfer/checked'


def run():
    cache = DEST / 'cache'
    cache.mkdir(mode=0o700, parents=True, exist_ok=True)
    for path in (FIRST / 'cache').iterdir():
        if path.is_file() and len(path.name) == 64 and not (cache / path.name).exists():
            copyfile(path, cache / path.name)
    generate_sample(kinematics=True, downstream=DEST)


def compare(path):
    if read(BASE / 'live/run.json') != read(DEST / 'live/run.json'):
        raise ValueError('Different model, inventory or request')
    _, selected, before = index(BASE)
    generation, actual, after = index(DEST)
    if actual != selected:
        raise ValueError('Plan selections differ')
    source = read(DEST / 'live/source.json')
    verify_cues(generation, source)
    blind = blind_records(generation, source)
    if blind != read(FIRST / 'blind.json'):
        raise ValueError('Changed descriptions require independent labels')
    label_path = DEST / 'labels.json'
    answers = read(path or label_path)
    labels = []
    for case, record, row, answer in zip(blind, records(generation), after.values(), answers, strict=True):
        verify_reconstruction(record, transfer=True)
        if (case['n'] != answer['n'] or answer['verdict'] not in ('problem', 'valid', 'verify')
                or not answer['reason'].strip() or row['plan'] != case['plan']
                or row['description'] != case['description']):
            raise ValueError('Invalid assessment')
        row.update(n=case['n'], verdict=answer['verdict'], reason=answer['reason'])
        labels.append(dict(case, verdict=row['verdict'], reason=row['reason']))
    if label_path.exists() and labels != read(label_path):
        raise ValueError('Recorded labels changed')
    save(label_path, labels)
    pairs = [dict(before=before.get(k), after=after.get(k)) for k in dict.fromkeys([*before, *after])]
    save(DEST / 'results.json', pairs)
    lines = ['# Live comparison with identical plan selections', '',
             'The same 43 selections were evaluated across seven scopes. The naming model can omit a plan. '
             'Reconstruction and downstream judgments can change with the descriptions and batch composition.', '',
             '| Sample | Descriptions | Audit passes | Valid passes | Problem passes | Uncertain passes |',
             '|---|---:|---:|---:|---:|---:|']
    for title, sample, rows in [('Previous', BASE, before), ('Current', DEST, after)]:
        counts = Counter()
        for row, label in zip(rows.values(), read(sample / 'labels.json'), strict=True):
            if any(row[k] != label[k] for k in ('plan', 'description')):
                raise ValueError('Different descriptions')
            if row['outcome']['stage'] == 'Audit PASS':
                counts[label['verdict']] += 1
        lines.append(f"| {title} | {len(rows)} | {sum(counts.values())} | {counts['valid']} | "
                     f"{counts['problem']} | {counts['verify']} |")
    lines += ['', '## Current descriptions', '', '| Name | Independent assessment | Stage | Reason |',
              '|---|---|---|---|']
    for row in after.values():
        outcome = row['outcome']
        reason = ' · '.join(outcome['reasons']).replace('|', '/').replace('\n', ' ')
        lines.append(f"| {row['description']['name']} | {row['verdict']} | {outcome['stage']} | {reason or '—'} |")
    lines += ['', '[All plan matches](results.json) · [Independent reviews](labels.json) · '
              '[Generation evidence](live/generation.json)']
    (DEST / 'report.md').write_text('\n'.join(lines) + '\n')
    print(*lines[6:8], sep='\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live', action='store_true')
    parser.add_argument('--labels', type=Path)
    args = parser.parse_args()
    if args.live:
        run()
    compare(args.labels)
