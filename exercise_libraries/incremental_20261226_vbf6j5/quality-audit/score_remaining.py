"""Join independent assessments to the frozen revised benchmark and write the review."""
import json
from collections import Counter
from benchmark_updated import HERE, OTHER, PROBLEMS, UNCERTAIN, VALID, load
from score_mechanics import cell, index


def main():
    groups = load()
    reviewed = index(json.loads((HERE / 'independent-479.json').read_bytes()))
    active = {r['id'] for r in json.loads((HERE / 'active.json').read_bytes())['exerciseDefinitions']}
    source = json.loads((HERE.parent / 'updated.json').read_bytes())['exerciseDefinitions']
    if reviewed.keys() != {r['id'] for r, _, _ in groups[OTHER]}:
        raise ValueError('Review population differs from the original remaining group')
    labels = {PROBLEMS: 'problem', VALID: 'valid', UNCERTAIN: 'verify'}
    counts = Counter()
    for group, records in groups.items():
        for old, _, result in records:
            status = result['status']
            if group == OTHER:
                r = reviewed[old['id']]
                cues = source[old['n'] - 1].get('planningProfile', {}).get('inferred', {})
                if (r['n'] != old['n'] or r['name'] != old['name'] or not r['reason'].strip()
                        or r['active'] != (old['id'] in active) or status != 'PASS'
                        or r['hasCues'] != bool(cues.get('setupCue') or cues.get('executionCue'))
                        or r['verdict'] not in labels.values()):
                    raise ValueError(f"Stale assessment for {old['id']}")
                label = r['verdict']
            else:
                label = labels[group]
            counts[label, status] += 1
    rows = sorted(reviewed.values(), key=lambda x: x['n'])
    misses = counts['problem', 'PASS']
    caught = counts['problem', 'REJECT'] + counts['problem', 'REVIEW']
    verify = counts['verify', 'PASS']
    body = [
        '# Independent assessment of the remaining 479 exercises', '',
        f'**{misses} passed definitions need correction.** Another {verify} need evidence. '
        f'The other {len(rows)-misses-verify} have a plausible execution with the listed gear.', '',
        f'{sum(r["active"] for r in rows)} entries are active in the audit snapshot. '
        'The only archived entry here is #557, which passed the independent assessment. '
        'All eight corrections and all 42 open questions affect active entries.', '',
        '## What the validator missed', '',
        'Five descriptions omit or misstate a defining action. Three describe feasible weighted holds or drills '
        'but give a misleading impression of how the vest loads the primary target. These are definition '
        'corrections, not eight claims that the exercises are unsafe or impossible.', '',
        '## Whole benchmark after review', '',
        '| Independent decision | Rejected | Review | Passed | Total |',
        '|---|---:|---:|---:|---:|']
    for label, title in [('problem', 'Correct definition'), ('verify', 'Needs evidence'), ('valid', 'Plausible')]:
        values = [counts[label, s] for s in ('REJECT', 'REVIEW', 'PASS')]
        body.append(f'| {title} | ' + ' | '.join(map(str, values + [sum(values)])) + ' |')
    body.extend(['', f'Counting both review and rejection as flags, the validator caught {caught} of '
                 f'{caught+misses} identified problems ({caught/(caught+misses):.1%}). '
                 'The 56 unresolved records are excluded from that calculation. A flag can still cite the wrong mechanism.', '',
                 '## How the review worked', '',
                 'The first review used four disjoint batches of original definitions with linked equipment, '
                 'targets, tracking and available cues. The three delegated batches excluded validator output. '
                 'A second reviewer checked the last batch for movement identity and loading. '
                 'The final comparison joins the decisions to [the benchmark](benchmark-updated.md) by ID. '
                 'The review did not use generated alternative techniques as evidence.', '',
                 'Only 99 entries have a setup or execution cue. All eight corrections came from those 99. '
                 'For the other 380, the test was whether a conventional execution works with the listed gear. '
                 'Advanced skill alone was insufficient for a flag. Equipment dimensions, retention, ratings and '
                 'individual execution were not physically tested. This was an assessment of definitions, not a duplicate search.', '',
                 'Technique references include [StrongFirst on the bent press](https://www.strongfirst.com/3-best-lifts-developing-overhead-strength/), '
                 '[CrossFit on the push jerk](https://www.crossfit.com/essentials/the-push-jerk) and '
                 '[the L-sit](https://www.crossfit.com/essentials/the-l-sit). The vest loading judgments are inferences from the recorded posture and load position.', ''])
    for label, title in [('problem', 'Correct the definition'), ('verify', 'Verify equipment, technique or metadata'),
                         ('valid', 'Plausible with the listed gear')]:
        matches = [r for r in rows if r['verdict'] == label]
        body.extend([f'## {title} ({len(matches)})', '', '| # | Exercise | Assessment |', '|---:|---|---|'])
        for r in matches:
            body.append(f"| {r['n']} | {cell(r['name'])} | {cell(r['reason'])} |")
        body.append('')
    body.append('Reproduce the comparison with `python score_remaining.py` using [the saved assessments](independent-479.json).')
    (HERE / 'independent-479.md').write_text('\n'.join(body) + '\n')
    print(counts)


if __name__ == '__main__':
    main()
