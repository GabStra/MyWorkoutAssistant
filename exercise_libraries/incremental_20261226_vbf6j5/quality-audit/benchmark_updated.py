"""Score a revised execution run offline against the same frozen labels as the baseline."""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path

from benchmark_execution import OTHER, PROBLEMS, UNCERTAIN, VALID, load as load_previous
from score_mechanics import OUTCOMES, cell, fraction, index

HERE = Path(__file__).resolve().parent
SIZES = {PROBLEMS: 36, VALID: 40, UNCERTAIN: 14, OTHER: 479}
LABELS = {'Correct definition': PROBLEMS, 'False positive': VALID, 'Verify setup': UNCERTAIN}
FROZEN = {
    'audit.json': '4e55fc761503a5ad016d103b9e78b7818a25b2cc65b7f04560216f82b965b5d7',
    'independent-review.json': '9584ca456bf06e86858af3c207e47bc75ce7e1c948fee4637fac31b3439b07bd',
    'independent-execution-review.json': 'c5430ae4ee8aaba7198e567098cbc45fbe331dc4551aec1695c93ccb41313c55',
    'execution-results.json': 'b3dae7f8e3b5c83fbf4e9b129255ab8e9679820975c592b4ab45e9358a5ef734',
}


def load(folder=HERE):
    for filename, digest in FROZEN.items():
        if sha256((folder / filename).read_bytes()).hexdigest() != digest:
            raise ValueError(f'Benchmark input changed: {filename}')
    # Also verifies the library hash, source order, names, prior runs and first review.
    previous = load_previous(folder)
    review = index(json.loads((folder / 'independent-execution-review.json').read_bytes()))
    flagged = {old['id'] for old, _, prior in previous[OTHER] if prior['status'] != 'PASS'}
    if len(flagged) != 42 or review.keys() != flagged:
        raise ValueError('Expected the 42 reviewed flags from the previously unassessed group')
    revised = index(json.loads((folder / 'execution-revised.json').read_bytes()))
    if revised.keys() != {old['id'] for rows in previous.values() for old, _, _ in rows}:
        raise ValueError('Expected the same 569 source IDs in the revised run')

    groups = {label: [] for label in SIZES}
    for label, rows in previous.items():
        for old, _, prior in rows:
            key = old['id']
            group = label
            if key in review:
                entry = review[key]
                if (entry['n'] != old['n'] or entry['name'] != old['name']
                        or entry['verdict'] not in LABELS or entry['originalReasons'] != prior['reasons']):
                    raise ValueError(f'Independent review disagrees with source or prior result for {key}')
                group = LABELS[entry['verdict']]
            now = revised[key]
            reasons = now['reasons']
            if (now.get('name', old['name']) != old['name'] or now.get('n', old['n']) != old['n']
                    or now['status'] not in OUTCOMES or not isinstance(reasons, list)
                    or not all(isinstance(s, str) and s.strip() for s in reasons)
                    or (now['status'] != 'PASS' and not reasons)):
                raise ValueError(f'Invalid revised result for {key}')
            groups[group].append((old, prior, now))
    if {group: len(rows) for group, rows in groups.items()} != SIZES:
        raise ValueError('Unexpected updated benchmark class sizes')
    for rows in groups.values():
        rows.sort(key=lambda triple: triple[0]['n'])
    return groups


def flagged(rows, column=2):
    return sum(row[column]['status'] != 'PASS' for row in rows)


def report(groups):
    hits = flagged(groups[PROBLEMS])
    alarms = flagged(groups[VALID])
    lines = [
        '# Updated execution benchmark', '',
        f'**{fraction(hits, 36)} known problems flagged.** The revised validator flagged '
        f'{alarms} of 40 previously confirmed false alarms and {flagged(groups[UNCERTAIN])} of 14 '
        f'unresolved setups. It also flagged {flagged(groups[OTHER])} of 479 unassessed entries.', '',
        '## Same 569 definitions, same assessment groups', '',
        '| Group | Total | Prior flags | Revised flags | Cleared | New | Reject | Review | Pass |',
        '|---|---:|---:|---:|---:|---:|---:|---:|---:|',
    ]
    combined = [row for rows in groups.values() for row in rows]
    for label, rows in [*groups.items(), ('All', combined)]:
        counts = Counter(now['status'] for _, _, now in rows)
        cleared = sum(prior['status'] != 'PASS' and now['status'] == 'PASS' for _, prior, now in rows)
        new = sum(prior['status'] == 'PASS' and now['status'] != 'PASS' for _, prior, now in rows)
        values = [len(rows), flagged(rows, 1), flagged(rows), cleared, new, *(counts[x] for x in OUTCOMES)]
        lines.append(f"| {label} | " + ' | '.join(map(str, values)) + ' |')
    lines += [
        '', 'REVIEW and REJECT both count as flags. A flag can identify a known problem for the wrong '
        'reason. Cleared means a previous flag now passes. New means a previous pass now flags. '
        'A pass does not resolve missing hardware evidence.', '',
        'The two reviews selected previously flagged entries. The 40 known false alarms measure '
        'recurrence in this subset. They cannot establish a library-wide false-positive rate. '
        'This retrospective benchmark includes archived and quarantined definitions.', '',
    ]

    def detail(title, records):
        lines.extend([f'## {title} ({len(records)})', ''])
        if not records:
            lines.extend(['None.', ''])
            return
        lines.extend(['| # | Exercise | Prior | Revised | Reason |', '|---:|---|---|---|---|'])
        for old, prior, now in records:
            reason = cell(' · '.join(now['reasons']))
            if not reason:
                reason = 'Prior concern · ' + cell(' · '.join(prior['reasons']))
            lines.append(f"| {old['n']} | {cell(old['name'])} | {prior['status']} | {now['status']} | {reason} |")
        lines.append('')

    detail('Known problems missed', [r for r in groups[PROBLEMS] if r[2]['status'] == 'PASS'])
    detail('Unresolved setups now passing', [r for r in groups[UNCERTAIN] if r[2]['status'] == 'PASS'])
    detail('Remaining known false alarms', [r for r in groups[VALID] if r[2]['status'] != 'PASS'])
    detail('New flags on unassessed entries', [r for r in groups[OTHER] if r[2]['status'] != 'PASS'])
    detail('Changes between review and rejection', [r for r in combined
            if {r[1]['status'], r[2]['status']} == {'REVIEW', 'REJECT'}])
    detail('Known problems still flagged', [r for r in groups[PROBLEMS] if r[2]['status'] != 'PASS'])
    detail('Setups still requiring evidence', [r for r in groups[UNCERTAIN] if r[2]['status'] != 'PASS'])
    detail('False alarms cleared in this revision', [r for r in groups[VALID]
            if r[1]['status'] != 'PASS' and r[2]['status'] == 'PASS'])
    lines += ['## Previously valid entries that still pass', '',
              ', '.join(f"#{old['n']} {cell(old['name'])}" for old, prior, now in groups[VALID]
                        if prior['status'] == now['status'] == 'PASS') or 'None.', '',
              '## Evidence', '',
              'The scorer checks the [original snapshot](../updated.json), [audit](audit.html), '
              '[first review](independent-review.md), [second review](independent-execution-review.md) '
              'and [prior verdicts](execution-results.json) before joining [revised verdicts](execution-revised.json) '
              'by ID. The replay holds the earlier extraction and proposals fixed. New [readings](contact-readings.json) '
              'cover 136 detailed contact checks and 40 stance comparisons. Five rejected interpretations '
              'without explicit cues received one new proposal and a separate review. Three passed all checks. '
              'Run `python replay_revised.py` then `python benchmark_updated.py` here to reproduce this report offline.']
    return '\n'.join(lines) + '\n'


if __name__ == '__main__':
    text = report(load())
    (HERE / 'benchmark-updated.md').write_text(text, encoding='utf-8')
    print(text.splitlines()[2])
