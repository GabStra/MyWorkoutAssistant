"""Compare two frozen runs. Audit labels are joined only after extraction."""
import json
from pathlib import Path

from score_mechanics import OUTCOMES, PRIOR, cell, compare, fraction, index

HERE = Path(__file__).resolve().parent


def validate(record, key):
    reasons = record['reasons']
    if (record['id'] != key or record['status'] not in OUTCOMES
            or not isinstance(record['profile'], dict) or not isinstance(reasons, list)
            or not all(isinstance(s, str) and s.strip() for s in reasons)
            or (record['status'] == 'PASS') != (not reasons)
            or (not record['profile'] and record['status'] != 'REVIEW')):
        raise ValueError(f'Invalid verdict for {key}')


def load(folder):
    baseline = compare(folder)  # Verifies source SHA-256, audit identities and original run.
    candidate = index(json.loads((folder / 'mechanics-new.json').read_bytes()))
    if candidate.keys() != {old['id'] for old, _ in baseline}:
        raise ValueError('New run must include exactly the same 569 IDs')
    rows = []
    for old, before in baseline:
        key = old['id']
        after = candidate[key]
        for run in (before, after):
            validate(run, key)
            check = run.get('reassessment')
            if bool(run['reasons']) != (check is not None):
                raise ValueError(f'Expected exactly one recheck per first flag for {key}')
            repeated = set()
            if check is not None:
                validate(check, key)
                if run['profile'] and check['profile']:
                    repeated = set(run['reasons']).intersection(check['reasons'])
            if repeated != set(run.get('repeatedReasons', [])):
                raise ValueError(f'Repeated reasons disagree with recheck for {key}')
        rows.append((old, before, after))
    return rows


def rate(rows, column, field):
    return fraction(sum(bool(r[column].get(field)) for r in rows), len(rows))


def verdict(run):
    if not run['profile']:
        return 'Invalid profile'
    return run['status'] + (' †' if run.get('repeatedReasons') else '')


def reasons(run):
    return cell(' '.join(('† ' if s in run.get('repeatedReasons', []) else '') + s
                         for s in run['reasons'])) or '—'


def report(rows):
    holds = [r for r in rows if r[0]['status'] == 'Hold']
    others = [r for r in rows if r[0]['status'] != 'Hold']
    output = [
        '# Movement profile extraction comparison', '',
        f'**Repeated concerns on prior holds changed from {rate(holds, 1, "repeatedReasons")} '
        f'to {rate(holds, 2, "repeatedReasons")}.** For all other exercises the rate changed '
        f'from {rate(others, 1, "repeatedReasons")} to {rate(others, 2, "repeatedReasons")}.', '',
        '## What changed', '',
        'The revised extractor mixed exercise families in batches of seven. A separate set of questions '
        'covered hand spacing, torso travel, load retention, quantity and equipment contacts. '
        'The classifier received no audit verdicts. The same physical rules scored both runs.', '',
        'Smaller batches and prompt changes alone [caught 19 holds](mechanics-mixed.json) and flagged '
        '52 others on the first pass. Using [all follow-up answers](mechanics-focused.json) without '
        'checking them against the movement profile caught 24 and flagged 99 others. '
        'The final version checks compatibility with the reported trajectory and support before applying '
        'those answers. These choices were developed on this benchmark.', '',
        'The revised run reused valid live profiles from these trials and retried missing responses. '
        'The same model extracted the rechecks with a different prompt and grouping. '
        'They are consistency checks, not independent human assessments. '
        'The API may produce different profiles on another run. Frozen evidence can be replayed offline.', '',
        'A first flag means REVIEW or REJECT. A dagger (†) means the second extraction raised '
        'the same reason. Only first flags receive a second pass. A hold counts as detected '
        'even if the concern differs from the original audit. Other flags are potential false '
        'positives, since the original audit left some questions open.', '',
        '| Prior audit | Original first | Revised first | Original repeated | Revised repeated |',
        '|---|---:|---:|---:|---:|',
    ]
    for label in (*PRIOR, 'All except holds', 'All'):
        subset = others if label == 'All except holds' else [
            r for r in rows if label in ('All', r[0]['status'])]
        rates = [rate(subset, col, field) for field in ('reasons', 'repeatedReasons') for col in (1, 2)]
        output.append(f'| {label} | ' + ' | '.join(rates) + ' |')
    output += ['', '## Profile coverage', '',
               '| Run | Invalid first profiles | Invalid rechecks | First REJECT outside holds |',
               '|---|---:|---:|---:|']
    for col, label in ((1, 'Original'), (2, 'Revised')):
        first = [r[col] for r in rows]
        checks = [r['reassessment'] for r in first if 'reassessment' in r]
        values = [fraction(sum(not r['profile'] for r in group), len(group)) for group in (first, checks)]
        rejected = fraction(sum(r[col]['status'] == 'REJECT' for r in others), len(others))
        output.append(f'| {label} | {values[0]} | {values[1]} | {rejected} |')
    output += ['', '## Changes among prior holds', '']
    for field, stage in (('reasons', 'First pass'), ('repeatedReasons', 'Repeated concern')):
        for label, was, now in (('gained', False, True), ('lost', True, False), ('still missed', False, False)):
            names = [f"#{old['n']} {old['name']}" for old, before, after in holds
                     if bool(before.get(field)) == was and bool(after.get(field)) == now]
            output.append(f'- {stage} · {label} ({len(names)}) · ' + (', '.join(names) or 'None'))
    output += ['', '## All prior holds', '',
               '| # | Exercise | Original | Revised | Revised first-pass concerns |',
               '|---:|---|---|---|---|']
    for old, before, after in holds:
        output.append(f"| {old['n']} | {cell(old['name'])} | {verdict(before)} | "
                      f"{verdict(after)} | {reasons(after)} |")
    extras = [r for r in others if r[2]['reasons']]
    output += ['', f'## Other exercises flagged in the revised run ({len(extras)})', '',
               '| # | Exercise | Prior audit | Original | Revised | Revised first-pass concerns |',
               '|---:|---|---|---|---|---|']
    for old, before, after in sorted(extras, key=lambda r: not r[2].get('repeatedReasons')):
        output.append(f"| {old['n']} | {cell(old['name'])} | {old['status']} | {verdict(before)} | "
                      f"{verdict(after)} | {reasons(after)} |")
    output += ['', 'The comparison uses the [original audit](audit.html), '
               '[original profiles](mechanics-results.json) and [revised profiles](mechanics-new.json). '
               'All 569 IDs and the audited source hash are checked before scoring. '
               'This is a retrospective benchmark on the same exercises used to develop the changes.']
    return '\n'.join(output) + '\n'


if __name__ == '__main__':
    text = report(load(HERE))
    (HERE / 'extraction-comparison.md').write_text(text, encoding='utf-8')
    print(text.splitlines()[2])
