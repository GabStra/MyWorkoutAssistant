"""Score a frozen execution run by identity after inference, without model calls."""
from collections import Counter
import json
from pathlib import Path

from compare_extraction import load as load_baseline
from score_mechanics import OUTCOMES, cell, fraction, index

HERE = Path(__file__).resolve().parent
PROBLEMS = 'Known problems'
VALID = 'Previously confirmed false alarms'
UNCERTAIN = 'Unresolved setups'
OTHER = 'Other entries'
SIZES = {PROBLEMS: 30, VALID: 12, UNCERTAIN: 6, OTHER: 521}
LABELS = {'Correct the definition': PROBLEMS, 'False positive': VALID, 'Verify the setup': UNCERTAIN}


def load(folder=HERE):
    # The existing loader checks source SHA-256, audit names, IDs and recheck evidence.
    baseline = load_baseline(folder)
    reviewed = index(json.loads((folder / 'independent-review.json').read_bytes()))
    latest = index(json.loads((folder / 'execution-results.json').read_bytes()))
    if latest.keys() != {old['id'] for old, _, _ in baseline}:
        raise ValueError('Expected execution results for exactly the 569 source IDs')
    if reviewed.keys() != {old['id'] for old, _, previous in baseline
                            if old['status'] != 'Hold' and previous.get('repeatedReasons')}:
        raise ValueError('Independent review must cover exactly the repeated flags outside the original holds')

    groups = {label: [] for label in SIZES}
    for old, _, previous in baseline:
        key = old['id']
        now = latest[key]
        reasons = now['reasons']
        if (now['status'] not in OUTCOMES or not isinstance(reasons, list)
                or not all(isinstance(s, str) and s.strip() for s in reasons)
                or (now['status'] != 'PASS' and not reasons)):
            raise ValueError(f'Invalid execution result for {key}')
        group = PROBLEMS if old['status'] == 'Hold' else OTHER
        if key in reviewed:
            entry = reviewed[key]
            if ((entry['n'], entry['name']) != (old['n'], old['name'])
                    or entry['verdict'] not in LABELS
                    or set(entry['validatorReasons']) != set(previous['repeatedReasons'])):
                raise ValueError(f'Inconsistent independent assessment for {key}')
            group = LABELS[entry['verdict']]
        groups[group].append((old, previous, now))
    if {group: len(records) for group, records in groups.items()} != SIZES:
        raise ValueError('Unexpected benchmark class sizes')
    return groups


def flags(records):
    return sum(now['status'] != 'PASS' for _, _, now in records)


def report(groups):
    detected = flags(groups[PROBLEMS])
    alarms = flags(groups[VALID])
    lines = [
        '# Execution feasibility benchmark', '',
        f'**{fraction(detected, 30)} known problems flagged.** '
        f'Of 12 previously confirmed false alarms, {12 - alarms} now pass and {alarms} still flag. '
        f'Of six unresolved setups, {flags(groups[UNCERTAIN])} still flag. '
        f'The other 521 entries produced {flags(groups[OTHER])} flags.', '',
        '## Results by prior assessment', '',
        '| Group | Total | Prior first flags | Prior repeated flags | New flags | Reject | Review | Pass |',
        '|---|---:|---:|---:|---:|---:|---:|---:|',
    ]
    combined = [row for rows in groups.values() for row in rows]
    for label, rows in [*groups.items(), ('All', combined)]:
        counts = Counter(now['status'] for _, _, now in rows)
        first = sum(old['status'] != 'PASS' for _, old, _ in rows)
        repeated = sum(bool(old.get('repeatedReasons')) for _, old, _ in rows)
        cells = [len(rows), first, repeated, flags(rows), *(counts[s] for s in OUTCOMES)]
        lines.append(f'| {label} | ' + ' | '.join(map(str, cells)) + ' |')
    lines += [
        '', 'A flag is REVIEW or REJECT. A prior repeated flag required the same concern on two passes. '
        'The new columns use the final execution verdict. REVIEW indicates uncertainty. A flagged problem '
        'counts as detected even if the explanation differs from the original concern.', '',
        'The 30 known problems comprise the 26 original holds and four additional definition issues. '
        'The 12 known false alarms and six unresolved cases were selected because the previous validator '
        'flagged them twice. The remaining 521 lack independent labels. This retrospective comparison '
        'cannot establish a library-wide false-positive rate or performance on new exercises.', '',
        '## Missed problems', '',
    ]
    misses = [f"- #{old['n']} {cell(old['name'])}" for old, _, now in groups[PROBLEMS] if now['status'] == 'PASS']
    lines.extend(misses or ['None.'])
    for label, rows in groups.items():
        if label == OTHER:
            rows = [r for r in rows if r[2]['status'] != 'PASS']
            label = 'Other entries flagged for assessment'
        lines += ['', f'## {label} ({len(rows)})', '']
        if not rows:
            lines.append('None.')
            continue
        lines += ['| # | Exercise | Prior first | Repeated | New verdict | New evidence or reason |',
                  '|---:|---|---|---|---|---|']
        for old, before, now in rows:
            repeat = 'Yes' if before.get('repeatedReasons') else 'No'
            reason = cell(' · '.join(now['reasons'])) or 'Compatible execution found'
            lines.append(f"| {old['n']} | {cell(old['name'])} | {before['status']} | {repeat} | "
                         f"{now['status']} | {reason} |")
    lines += ['', '## Evidence', '',
              'The run reused the frozen mechanics profiles. New calls to DeepSeek V4.1 Flash extracted '
              'execution constraints, attempted alternatives for 136 entries and independently reviewed '
              'the proposed text in fresh contexts with the same model. Four rigid grip conflicts received '
              'a separate geometry check. These are model judgments and proposed executions require human '
              'review before use. The original library and publication safeguards are unchanged.', '',
              'Other flags require assessment. No safety conclusion follows from an unflagged entry. '
              'Rules and prompts were refined on these records, so this is not a held-out test.', '',
              'Run `python replay_execution.py` in this folder to recompute the decisions offline.', '',
              'Row numbers follow the [original library](../updated.json). The scorer verifies its hash '
              'and joins the [audit](audit.html), [prior profiles](mechanics-new.json), '
              '[independent review](independent-review.md) and [execution results](execution-results.json) '
              'by exercise ID. Run `python benchmark_execution.py` from this folder to regenerate the comparison.']
    return '\n'.join(lines) + '\n'


if __name__ == '__main__':
    text = report(load())
    (HERE / 'benchmark-execution.md').write_text(text, encoding='utf-8')
    print(text.splitlines()[2])
