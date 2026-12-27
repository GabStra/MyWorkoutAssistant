"""Compare two complete two-pass generations offline, using the same historical setups."""
import argparse
from collections import Counter
import json
from pathlib import Path

from benchmark import decisions, read
from history_replay import INCREMENTAL
from exercise_library_generator_pkg.discovery import selection_key
from exercise_library_generator_pkg.mechanical_novelty import signature
from exercise_library_generator_pkg.structured_discovery import resources


def exposure(report, gear):
    """Count each physical signature once per implement across all selection rounds."""
    _, supports = resources(gear, set())
    scopes = {}
    totals = Counter()
    for primary, scope in zip([None, *gear['equipments']], report['inventoryScopes'], strict=True):
        if primary and primary['id'] not in scope['scope']:
            raise ValueError('Unexpected equipment scope order')
        offered, selected, slots = set(), set(), 0
        for coverage, choice in zip(scope['mechanicalCoverage'], scope['selections'], strict=True):
            options = {k: signature(p, supports) for k, p in coverage.get('offeredPlans', {}).items()}
            if len(options) != choice['offered']:
                raise ValueError('Offered plan count differs from the selection receipt')
            slots += len(options)
            offered.update(options.values())
            selected.update(options[k] for k in choice['selected'])
        rendered = {signature(x['plan'], supports) for x in scope.get('renderedPlans', [])}
        if not rendered <= selected:
            raise ValueError('Rendered plan absent from selections')
        counts = dict(slots=slots, offered=len(offered), repeated=slots - len(offered),
                      selected=len(selected), rendered=len(rendered))
        scopes[primary['name'] if primary else 'Accessories'] = counts
        totals.update(counts)
    return dict(total=totals, scopes=scopes)


def score(folder, active, key, cohorts):
    prior, summary, setups = [], {}, {}
    for stage, path in [('structured', folder), ('broader', folder / 'broader')]:
        library = read(path / 'library.json')
        report = read(path / 'library.coverage.json')
        rows = library['exerciseDefinitions']
        if any(library[k] != active[k] for k in ('equipments', 'accessoryEquipments')):
            raise ValueError(f'Equipment changed in {path}')
        if rows[:len(prior)] != prior or len({r['id'] for r in rows}) != len(rows):
            raise ValueError(f'Changed prior rows or repeated IDs in {path}')
        added = rows[len(prior):]
        if report['generationFailures'] or report['published'] != [r['name'] for r in added]:
            raise ValueError(f'Incomplete generation or publication mismatch in {path}')
        if stage == 'structured':
            summary['plans'] = exposure(report, library)
        decisions(added, report['mechanics'])
        counts = Counter(selected=len(report['selected']), published=len(added), complete=0,
                         passed=0, review=0, rejected=0, passedComplete=0)
        for row, result in zip(added, decisions(added, report['execution']), strict=True):
            k = key(row)
            if k in setups:
                raise ValueError(f"Duplicate selection key for {row['name']}")
            cues = row['planningProfile']['inferred']
            complete = all(cues.get(field, '').strip() for field in ('setupCue', 'executionCue'))
            passed = result['status'] == 'PASS'
            counts['complete'] += complete
            counts['passed'] += passed
            counts['review'] += result['status'] == 'REVIEW'
            counts['rejected'] += result['status'] == 'REJECT'
            counts['passedComplete'] += passed and complete
            setups[k] = dict(name=row['name'], complete=complete, passed=passed, ready=passed and complete)
        summary[stage] = counts
        prior = rows
    summary['combined'] = {k: summary['structured'][k] + summary['broader'][k] for k in counts}
    summary['historical'] = {group: dict(total=len(keys), matched=len(keys & setups.keys()),
                                         passedComplete=sum(setups[k]['ready'] for k in keys & setups.keys()))
                             for group, keys in cohorts.items()}
    return summary, setups


def compare(baseline, candidate):
    active = read(INCREMENTAL / 'quality-audit/active.json')
    original = set(read(INCREMENTAL / 'merged.coverage.json')['retained'])
    items = {x['id']: x for k in ('equipments', 'accessoryEquipments') for x in active[k]}

    def key(row):
        return selection_key(row, items)

    historical = active['exerciseDefinitions']
    all_keys = set(map(key, historical))
    if len(all_keys) != len(historical):
        raise ValueError('Ambiguous historical selection keys')
    first = {key(r) for r in historical if r['id'] in original}
    cohorts = dict(all=all_keys, original=first, later=all_keys - first)
    before, old = score(baseline, active, key, cohorts)
    after, new = score(candidate, active, key, cohorts)
    shared = new.keys() & old.keys()
    paired = {field: dict(gained=sum(new[k][field] and not old[k][field] for k in shared),
                          lost=sum(old[k][field] and not new[k][field] for k in shared))
              for field in ('complete', 'passed', 'ready')}
    return dict(baseline=before, candidate=after, sharedSetups=len(shared), onSharedSetups=paired,
                gained=sorted(new[k]['name'] for k in new.keys() - old.keys()),
                lost=sorted(old[k]['name'] for k in old.keys() - new.keys()))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('baseline', type=Path)
    parser.add_argument('candidate', type=Path)
    args = parser.parse_args()
    print(json.dumps(compare(args.baseline, args.candidate), indent=2))
