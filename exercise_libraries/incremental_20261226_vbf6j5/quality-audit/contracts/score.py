"""Score frozen decisions by source identity, without feeding any labels into validation."""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
AUDIT = HERE.parent
sys.path.insert(0, str(AUDIT))
from benchmark_updated import OTHER, PROBLEMS, UNCERTAIN, VALID, load
from score_mechanics import OUTCOMES, cell, fraction, index

CLASSES = {'problem': 'Needs correction', 'valid': 'Valid', 'verify': 'Needs evidence'}


def read(path, digest=None):
    raw = path.read_bytes()
    if digest and sha256(raw).hexdigest() != digest:
        raise ValueError(f'Benchmark input changed at {path}')
    return json.loads(raw)


def library_labels():
    groups = load(AUDIT)
    reviews = index(read(AUDIT / 'independent-479.json',
                         'f20173f93e621b3649020ecc763ac875a3bbc26ad719c81ce51b76d9f39c2cd4'))
    if reviews.keys() != {r['id'] for r, _, _ in groups[OTHER]}:
        raise ValueError('The remaining 479 assessments do not match the previous benchmark')
    reasons = index(read(AUDIT / 'independent-review.json') + read(AUDIT / 'independent-execution-review.json'))
    for group, verdict in [(PROBLEMS, 'problem'), (UNCERTAIN, 'verify'), (VALID, 'valid')]:
        for old, _, _ in groups[group]:
            key = old['id']
            reason = reasons[key]['reason'] if key in reasons else ' '.join(f['reason'] for f in old['findings'])
            reviews[key] = dict(id=key, n=old['n'], name=old['name'], verdict=verdict, reason=reason)
    if Counter(r['verdict'] for r in reviews.values()) != dict(problem=44, valid=469, verify=56):
        raise ValueError('Unexpected independent class counts for the library')
    return reviews


def decisions(path, source, digest=None):
    results = index(read(path, digest))
    if results.keys() != source.keys():
        raise ValueError(f'Missing or unexpected decision IDs in {path}')
    for key, result in results.items():
        reasons = result.get('reasons')
        if (result.get('status') not in OUTCOMES or not isinstance(reasons, list)
                or not all(isinstance(s, str) and s.strip() for s in reasons)
                or (result['status'] != 'PASS' and not reasons)
                or result.get('name', source[key]['name']) != source[key]['name']):
            raise ValueError(f'Invalid result for {key} in {path}')
    return results


def join(source, labels, path, baseline=None):
    definitions = index(source['exerciseDefinitions'])
    if not labels or not labels.keys() <= definitions.keys():
        raise ValueError(f'Empty or unmatched assessment set for {path}')
    current = decisions(path, definitions)
    prior = decisions(baseline[0], definitions, baseline[1]) if baseline else {}
    rows = []
    for n, (key, definition) in enumerate(definitions.items(), 1):
        if key not in labels:
            continue
        label = labels[key]
        if (label['n'] != n or label['name'] != definition['name'] or label['verdict'] not in CLASSES
                or not isinstance(label['reason'], str) or not label['reason'].strip()):
            raise ValueError(f'Stale or invalid assessment of {key} for {path}')
        rows.append((label, prior.get(key), current[key]))
    return rows


def datasets(folder):
    library = read(AUDIT.parent / 'updated.json')
    main = join(library, library_labels(), folder / 'library.json',
                (AUDIT / 'execution-definitions.json', '5fe2b2b057225375bf02bbb49a32c55feb9bcfd496c8d8a5d9937c477d3c65e6'))
    yield 'Original library', main, 'library.json'
    first = AUDIT / 'holdout'
    source = read(first / 'source.json', '2f5a4b46016f1e5fbf342d3c80b962d3526acee96ca27d6312e0505aea9fee12')
    labels = index(read(first / 'assessments.json', '58cb5fc6fcdebf40e10bd2a9347c7322d74001f76ceb2ea8e1e8d5c84bd12411'))
    previous = join(source, labels, folder / 'holdout.json',
                    (first / 'execution.json', 'e8fc7ed119bd0b5132be210692668d399857ab5105fefacb44ceded202d0a521'))
    yield 'First generation', previous, 'holdout.json'
    fresh = folder / 'fresh'
    if (fresh / 'assessments.json').exists():
        new = read(fresh / 'source.json')
        labels = index(read(fresh / 'assessments.json'))
        seen = {r['id'] for data in (source, library) for r in data['exerciseDefinitions']}
        if labels.keys() & seen:
            raise ValueError('The fresh assessment includes previously tested IDs')
        if any(index(new[k]) != index(library[k]) for k in ('equipments', 'accessoryEquipments')):
            raise ValueError('Fresh equipment differs from the original inventory')
        for line in (folder / 'fresh-results.sha256').read_text().splitlines():
            digest, name = line.split('  ', 1)
            read(folder / name, digest)
        novel = {r['name'] for r in read(fresh / 'novelty.json') if r['keep']}
        if novel != {r['name'] for r in labels.values()}:
            raise ValueError('Fresh assessment differs from blind novelty review')
        yield 'Fresh generation', join(new, labels, fresh / 'execution.json',
                                      (fresh / 'before-contracts.json', None)), 'fresh/execution.json'


def report(folder=HERE):
    lines = ['# Exercise validation benchmarks', '',
             'Review and rejection both count as flags. A flag can be correct for the wrong reason. '
             'Cases needing evidence are excluded from detection and false-alarm rates. '
             'The first two sets were available during development. Only the fresh generation tests generalization.', '',
             '| Set | Scored | Problems flagged | Valid entries flagged | Uncertain entries flagged |',
             '|---|---:|---:|---:|---:|']
    details = []
    for title, rows, link in datasets(folder):
        current = Counter(r['verdict'] for r, _, b in rows if b['status'] != 'PASS')
        totals = Counter(r['verdict'] for r, _, _ in rows)
        rates = [fraction(current[k], totals[k]) for k in CLASSES]
        lines.append(f'| [{title}]({link}) | {len(rows)} | ' + ' | '.join(rates) + ' |')
        details.extend(['', f'## {title}', '',
                        '| Independent assessment | Prior flags | New flags | Cleared | Review | Reject | Pass |',
                        '|---|---:|---:|---:|---:|---:|---:|'])
        for key, label in CLASSES.items():
            subset = [(a, b) for r, a, b in rows if r['verdict'] == key]
            counts = Counter(b['status'] for _, b in subset)
            changes = ['—'] * 3
            if rows[0][1] is not None:
                changes = [sum(a['status'] != 'PASS' for a, _ in subset),
                           sum(a['status'] == 'PASS' and b['status'] != 'PASS' for a, b in subset),
                           sum(a['status'] != 'PASS' and b['status'] == 'PASS' for a, b in subset)]
            values = [*changes, counts['REVIEW'], counts['REJECT'], counts['PASS']]
            details.append(f'| {label} | ' + ' | '.join(map(str, values)) + ' |')
        if link == 'library.json':
            details.extend(['', '### Misses, false alarms, changes and unresolved passes'])
            rows = [(r, a, b) for r, a, b in rows if a['status'] != b['status']
                    or (r['verdict'] == 'valid') != (b['status'] == 'PASS')]
        else:
            details.extend(['', '### All independently assessed entries'])
        details.extend(['', '| # | Exercise | Assessment | Prior | Current | Independent reason | Validator reason |',
                        '|---:|---|---|---|---|---|---|'])
        for r, a, b in rows:
            values = [str(r['n']), r['name'], CLASSES[r['verdict']], a['status'] if a else '—',
                      b['status'], r['reason'], ' · '.join(b['reasons']) or '—']
            details.append('| ' + ' | '.join(map(cell, values)) + ' |')
    if (folder / 'fresh' / 'assessments.json').exists():
        lines.extend(['', '## What changed on new movements', '',
            'On the same 48 entries, adding the new checks raised detection from 7/17 (41.2%) to 10/17 (58.8%). '
            'The added flags identified a missing rack, a conflict in overhead demands and a grounded stance labeled as suspended. '
            'The previous checks flagged one of 25 valid entries. The new checks flagged two. '
            'The earlier platform and handle checks remain in place. The extra layer sends conflicts to review and never clears an earlier flag.', '',
            'The seven missed definitions include two conflicting trunk-support tags, a unilateral action labeled bilateral, '
            'a shoulder movement attributed to the lower back, two ambiguous or incompatible ring and bar setups, and a blanket restriction on knee travel. '
            'The two false alarms were an incomplete profile for the rotational side plank and an unsupported identity objection to the overhead lateral raise. '
            'The single-arm push press was correctly flagged for missing rack preparation but also received an incorrect pull-up bar requirement.', '',
            '## Method and limits', '',
            'The first two runs replayed the frozen earlier checks and added new live requirements and consistency readings. '
            'The second historical set scores the original 18 novel entries out of 38. '
            'After freezing the validator, a separate DeepSeek V4.1 Flash run used the same six implements and six accessories, '
            'excluding 569 original names and all 41 earlier drafts. It generated 83 definitions. One repeat was removed before validation. '
            'The independent novelty screen retained 48 of the 82 tested definitions. '
            'The prior column for these entries comes from replaying the identical model responses with the new layer disabled.', '',
            'Reviewers assessed the source descriptions without predictions. A second review checked the novel subset. '
            'Final decisions distinguish concrete cue and metadata conflicts from missing setup evidence. '
            'Ordinary wall and floor support and a light balance grip on a rack were assumed. '
            'For the knee-travel judgment, [Fry et al.](https://pubmed.ncbi.nlm.nih.gov/14636100/) studied bilateral squats. '
            'Applying the load-distribution finding to the split-squat cue is an inference. '
            'These are small, selected samples with no physical equipment trials.', '',
            '[Fresh source](fresh/source.json) · [Novelty screen](fresh/novelty.json) · [Independent assessments](fresh/assessments.json) · [Prior checks](fresh/before-contracts.json) · [Frozen predictions](fresh/execution.json).'])
    return '\n'.join(lines + details + ['', 'Run `python score.py` here to recompute the comparison offline.', ''])


if __name__ == '__main__':
    text = report()
    (HERE / 'report.md').write_text(text, encoding='utf-8')
    print(text.split('\n\n## ')[0])
