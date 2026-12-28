"""Score frozen generation coverage, advisory review quality and logical model traffic."""
import argparse
import json
from pathlib import Path

from benchmark import decisions
from plan_generate import digest
from score_four import references, read


def measure(folder, costs, generation, cohorts):
    def pairs(rows, field):
        return {frozenset((r['id'], peer)) for r in rows for peer in r.get(field, {})}

    result = {}
    for group, (rows, labels, expected, *_) in cohorts.items():
        reviewed = decisions(rows, read(folder / (group + '.json')))
        valid = {k for k, v in labels.items() if v['verdict'] == 'ok'}
        issues = {k for k, v in labels.items() if v['verdict'] == 'issue'}
        flagged = {r['id'] for r in reviewed if r['status'] != 'PASS'}
        truth = {frozenset(pair) for pair in expected}
        linked = {frozenset((r['id'], r['duplicateOf'])) for r in reviewed if r.get('duplicateOf')}
        review = pairs(reviewed, 'equivalenceReview') - linked
        if any(len(pair) != 2 or not pair <= labels.keys() for pair in linked | review):
            raise ValueError(f'Invalid peer in {group}')
        published = generation.get(group)
        if published and (published['definitionsDigest'] != digest(rows) or published['published'] != len(rows)):
            raise ValueError(f'Generated definitions changed in {group}')
        result[group] = dict(total=len(rows), knownIssues=len(issues), detected=len(issues & flagged),
                             valid=len(valid), cleared=len(valid - flagged), falseAlarms=len(valid & flagged),
                             expected=len(truth), linked=len(truth & linked), unmatched=len(linked - truth),
                             reviewOnly=len(truth & review), extraReviews=len(review - truth),
                             missedPairs=len(truth - linked - review),
                             **{k: costs[group][k] + (published or {}).get(k, 0)
                                for k in ('requests', 'requestBytes', 'responseBytes')})
    return result


def total(groups):
    return {k: sum(row[k] for row in groups) for k in groups[0]}


def score(previous, current):
    generation = read(current / 'generation.json')
    cohorts = dict(references())
    if not generation or not generation.keys() <= cohorts.keys():
        raise ValueError('Missing or unknown generation cohorts')
    report = {}
    for name, folder, filename in [('before', previous, 'previous-cost.json'), ('after', current, 'cost.json')]:
        groups = measure(folder, read(current / filename), generation, cohorts)
        report[name] = dict(cohorts=groups, allReviews=total(list(groups.values())),
                            endToEnd=total([groups[k] for k in generation]))
    report['generation'] = {k: sum(r[k] for r in generation.values()) for k in
                            ('selected', 'published', 'semanticDiscards', 'generationFailures', 'requests')}
    report['generation']['primaryScopes'] = len(set().union(*(r['primaryEquipment'] for r in generation.values())))
    report['generation']['familyLabels'] = len(set().union(*(r['families'] for r in generation.values())) - {'unspecified'})
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('previous', type=Path)
    parser.add_argument('current', type=Path)
    args = parser.parse_args()
    print(json.dumps(score(args.previous, args.current), indent=2))
