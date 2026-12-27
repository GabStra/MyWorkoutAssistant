"""Score the frozen live run offline. No model calls or generation changes."""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent


def read(name):
    return json.loads((HERE / (name + '.json')).read_bytes())


def unique(rows, key='id'):
    records = {r[key]: r for r in rows}
    assert len(records) == len(rows)
    return records


def main():
    for line in (HERE / 'frozen.sha256').read_text().splitlines():
        digest, filename = line.split('  ', 1)
        if filename.endswith('.json') and sha256((HERE / filename).read_bytes()).hexdigest() != digest:
            raise ValueError(f'Changed benchmark evidence {filename}')
    base, source = read('../../updated'), read('source')
    assert all(base[k] == source[k] for k in ('equipments', 'accessoryEquipments'))
    new = unique(source['exerciseDefinitions'])
    prior = unique(base['exerciseDefinitions'])
    assert not new.keys() & prior.keys() and len(prior) == 569
    drafts = unique(read('inventory-drafts'), 'name')
    novelty = unique(read('novelty'), 'name')
    assert drafts.keys() == novelty.keys()
    assert all(r['id'] == novelty[k]['id'] for k, r in drafts.items())
    results, labels = unique(read('execution')), unique(read('assessments'))
    assert new.keys() == results.keys() == unique(read('mechanics')).keys()
    assert labels.keys() == {k for k, r in new.items() if novelty[r['name']]['keep']}
    assert all(r['name'] == new[k]['name'] and source['exerciseDefinitions'][r['n']-1]['id'] == k
               for k, r in labels.items())
    counts = Counter((r['verdict'], results[k]['status']) for k, r in labels.items())
    lines = ['# Fresh exercise discovery test', '',
             'The validator passed all seven definitions judged to need correction. Five had equipment, loading or movement problems and two had planning metadata errors. The only flag in the unseen set was a useful request to check dumbbell stability.', '',
             '| Independent assessment | Pass | Review | Reject | Total |',
             '|---|---:|---:|---:|---:|']
    for group in ('problem', 'verify', 'valid'):
        values = [counts[group, s] for s in ('PASS', 'REVIEW', 'REJECT')]
        lines.append(f'| {group} | ' + ' | '.join(map(str, values + [sum(values)])) + ' |')
    lines.extend(['', '## Method', '',
        'A fresh DeepSeek V4.1 Flash incremental run used the same six implements and six accessories as the 569-entry snapshot. We requested up to twelve new conventional movements per scope, with seven scopes, no extra omission pass and no catalogue seeds. The generator selected 41 drafts. Its upstream feasibility check excluded three before planning. All 38 survivors received fresh planning, mechanics and execution checks. The validator code stayed unchanged.', '',
        'A separate reviewer screened the drafts against the full 569 by name, loading and supports, without seeing validator outcomes. Twenty of the 38 were near-duplicates or minor variants. The score covers the remaining 18. The distinction between variants and new movements involves judgment. The sample is small and deliberately favors new movements.', '',
        'Two independent reviewers assessed equipment and movement from source records, without seeing predictions. Final assessments account for ordinary setups, including wall access, and separate missing evidence from actual contradictions. The inputs and results were frozen before comparison. The report counts both REVIEW and REJECT as flags. No active definitions were changed.', '',
        '## Individual decisions', '',
        '| # | Exercise | Assessment | Validator | Evidence |', '|---:|---|---|---|---|'])
    for k, r in labels.items():
        lines.append(f"| {r['n']} | {r['name']} | {r['verdict']} · {r['category']} | {results[k]['status']} | {r['reason']} |")
    lines.extend(['','## Why the misses matter','',
        'The three cable definitions reached PASS without triggering detailed execution review. The phase check classified their actions as other. A cable station with one line, a rope and a single handle cannot supply parallel dip supports or an ankle strap. The vest check targets a primary wearable, while the lateral raise lists the vest as an accessory. The prone curl has inconsistent setup and joint-action fields. Planning demands and primary muscle tags also need their own consistency checks.', '',
        '## Excluded from scoring', '',
        'The three upstream exclusions were the band-resisted bench press, tempo bench press and cable farmer carry. Four of the twenty near-duplicates received flags. Those flags are outside the unseen score.', ''])
    for k,r in new.items():
        if k not in labels:
            lines.append(f"- {r['name']} ({results[k]['status']}) — {novelty[r['name']]['reason']}")
    lines.extend(['','## Evidence','',
        'Run `python score.py` to verify the saved data and reproduce this comparison. '
        '[Generation](generation.json) · [Novelty](novelty.json) · [Source](source.json) · [Predictions](execution.json) · [Equipment review](equipment-review.json) · [Movement review](movement-review.json) · [Final assessments](assessments.json).'])
    (HERE / 'report.md').write_text('\n'.join(lines)+'\n')
    print(len(drafts), len(new), len(labels), counts)


if __name__ == '__main__':
    main()
