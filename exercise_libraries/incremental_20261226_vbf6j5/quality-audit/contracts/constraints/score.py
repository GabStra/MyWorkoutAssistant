"""Compare the physical constraint audit with the same candidates before that layer."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = HERE.parent
spec = spec_from_file_location('contract_scores', BASE / 'score.py')
previous = module_from_spec(spec)
spec.loader.exec_module(previous)

# The parent scorer verifies the independent reviews, including the novelty screen.
HISTORY = [
    ('Original library', '../../updated.json', 'library.json', 569,
     '4b05fa4476c30d528c29e5c9a486000f06f8c0713f00a05021f485c8717d5388'),
    ('First generation', '../holdout/source.json', 'holdout.json', 38,
     '52b47cdfbba4ae3d3e4f1a99debdf5bbd78ec41d17a653e9815a572c258cd15a'),
    ('Second generation', 'fresh/source.json', 'fresh.json', 82,
     '650032988dc015be48071e69b0b0b09e9c7b640003814c95c97ddb1e1fe1cf18'),
]


def datasets(folder):
    seen = set()
    for (_, rows, path), (title, src, filename, total, digest) in zip(
            previous.datasets(BASE), HISTORY, strict=True):
        source = previous.read(BASE / src)
        definitions = previous.index(source['exerciseDefinitions'])
        if len(definitions) != total:
            raise ValueError(f'Source size changed for {title}')
        seen.update(definitions)
        labels = previous.index([label for label, _, _ in rows])
        pairs = previous.join(source, labels, folder / filename, (BASE / path, digest))
        yield title, filename, pairs

    unseen = folder / 'unseen'
    if not (unseen / 'assessments.json').exists():
        return
    source = previous.read(unseen / 'source.json')
    library = previous.read(BASE / HISTORY[0][1])
    if any(previous.index(source[k]) != previous.index(library[k])
           for k in ('equipments', 'accessoryEquipments')):
        raise ValueError('Inventory differs from the original benchmark')
    labels = previous.index(previous.read(unseen / 'assessments.json'))
    draft_names = [r['name'] for r in previous.read(unseen / 'inventory-drafts.json')]
    novelty = previous.read(unseen / 'novelty.json')
    if [r['name'] for r in novelty] != draft_names:
        raise ValueError('Novelty screen is incomplete')
    if {r['name'] for r in novelty if r['keep']} != {r['name'] for r in labels.values()}:
        raise ValueError('Review population differs from the blind novelty screen')
    if labels.keys() & seen:
        raise ValueError('The unseen review contains previously scored definitions')
    pairs = previous.join(source, labels, unseen / 'execution.json', (unseen / 'before.json', None))
    yield 'Unseen generation', 'unseen/execution.json', pairs


def rates(rows, verdict):
    subset = [(a, b) for label, a, b in rows if label['verdict'] == verdict]
    return ' → '.join(previous.fraction(sum(pair[i]['status'] != 'PASS' for pair in subset), len(subset))
                      for i in (0, 1))


def report(folder=HERE):
    summary = ['# Physical constraint benchmark', '',
               'Each cell compares flags **before → after** the new checks on the same definitions. '
               'Both REVIEW and REJECT count as flags. A correct flag may cite the wrong reason. '
               'Cases awaiting evidence are excluded from both detection and false-alarm rates.', '',
               '| Sample | Scored | Problems detected | False alarms | Uncertain cases flagged |',
               '|---|---:|---:|---:|---:|']
    details = []
    for title, filename, rows in datasets(folder):
        counts = ' | '.join(rates(rows, key) for key in ('problem', 'valid', 'verify'))
        summary.append(f'| [{title}]({filename}) | {len(rows)} | {counts} |')
        unseen = filename.startswith('unseen/')
        description = ('All independently assessed candidates.' if unseen else
                       'Status changes, remaining misses and false alarms. Numbers refer to this sample.')
        details.extend(['', f'## {title}', '', description, ''])
        matching = []
        for label, old, new in rows:
            missed = label['verdict'] == 'problem' and new['status'] == 'PASS'
            false_alarm = label['verdict'] == 'valid' and new['status'] != 'PASS'
            if unseen or missed or false_alarm or old['status'] != new['status']:
                fields = [str(label['n']), label['name'], previous.CLASSES[label['verdict']],
                          old['status'], new['status'], label['reason'], ' · '.join(new['reasons']) or '—']
                matching.append('| ' + ' | '.join(map(previous.cell, fields)) + ' |')
        if matching:
            details += ['| # | Exercise | Assessment | Before | After | Independent reason | Validator reason |',
                        '|---:|---|---|---|---|---|---|', *matching]
        else:
            details.append('None.')
    summary += ['', 'The first three samples were available during development. '
                'Only a separately reviewed unseen generation measures performance on new candidates.']
    if (folder / 'unseen' / 'assessments.json').exists():
        summary += ['', '## Unseen results', '',
                    'The extra checks added no true positives on these 43 movements. One valid entry, '
                    'Ring Walking Plank, went to review because the contact extraction was incomplete. '
                    'All other new-sample decisions were unchanged. The other false alarms were the '
                    'vested bench hamstring bridge, ring archer row and ring inverted row hold.', '',
                    'Nine problems passed. The incline rollout lacked linked incline support, the free '
                    'bar press lacked lateral resistance, and the renegade row required a rigid bar to '
                    'support one hand while moving with the other. The standing rollout permitted a '
                    'kneeling start. The cable wrist roller lacked a spindle. The rear-lever row and '
                    'seated Arnold press had inconsistent support or movement fields. The vested row '
                    'omitted the dumbbell. The assisted sissy squat directed the knees backward.', '',
                    'Two of the nine flags addressed a different issue. The rack toe raise received a '
                    'rack-stop warning instead of a forefoot anchoring check. The kneeling shoulder '
                    'extension received a dual-cable warning instead of a primary target check. '
                    'Other matches can be partial. For example, the seated external rotation flag '
                    'identified the count mismatch but missed the direction of gravity.', '',
                    'The hand-count check cannot tell whether one rigid object must both move and remain '
                    'fixed. The observations for the missed row incorrectly described sequential contacts. '
                    'The seated press was correctly classified as supported, but the wording check missed '
                    'explicit back support. These results do not justify automatic rejection.', '',
                    '## Method', '',
                    'The report-only checks use the original cues to reconstruct concurrent hand contacts, '
                    'trunk support, active limbs and the main moving joint. The three historical runs reused '
                    'the preceding audit decisions and obtained new contact readings for each description '
                    'with a setup, execution or joint-action cue. Earlier labels were kept fixed, including '
                    'the accepted overhead leg raise whose floor support conflicts with its unsupported-trunk tag.', '',
                    'A separate generation used the same six implements and six accessories, requesting '
                    'new movements outside the original library and both previous batches. '
                    'After the generator rejected uniform bodyweight estimates, only the vest inventory '
                    'request was clarified. No validator or classification changes followed the freeze. '
                    'Of 96 drafts, 15 were removed by the initial overlap check and another 38 by '
                    'the independent novelty review. The 43 retained definitions were assessed without '
                    'validator results and cross-checked before scoring. The before column reuses the '
                    'same cached model responses with the new checks disabled.', '',
                    '[Source](unseen/source.json) · [Novelty](unseen/novelty.json) · '
                    '[Assessments](unseen/assessments.json) · [Prior decisions](unseen/before.json) · '
                    '[New decisions](unseen/execution.json). No hardware trials were performed.']
    return '\n'.join(summary + details + ['', 'Run `python score.py` here to recompute the comparison offline.', ''])


if __name__ == '__main__':
    text = report()
    (HERE / 'report.md').write_text(text, encoding='utf-8')
    print(text.split('\n\n## ')[0])
