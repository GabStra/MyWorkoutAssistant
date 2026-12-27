"""Re-run the same plan selections with compiled cues and compare by scope and plan."""
import argparse
from collections import Counter
from shutil import copyfile

from benchmark import OUT, read, save, verify_manifest
from downstream_replay import BASE, DEST as PRIOR, identity, outcomes, records
from plan_generate import blind_records, digest, main as generate_sample
from cue_fresh_score import verify_cues, verify_reconstruction
from exercise_library_generator_pkg.planning_profiles import _matching_review

DEST = OUT / 'cues/paired'


def index(folder):
    generation, stages = outcomes(folder)
    receipts = read(folder / 'live/cue-reviews.json')
    reviewed = read(folder / 'live/reviewed.json')['exerciseDefinitions']
    if len(reviewed) != len(receipts) or {r['id'] for r in reviewed} != set(receipts):
        raise ValueError('Missing cue review receipts')
    for row in reviewed:
        key = row['id']
        if not _matching_review(row['planningProfile'], generation['physicalPlans'][key], receipts[key]):
            raise ValueError('Retained cues differ from the approved originals')
    selected, rendered = {}, {}
    for scope in generation['inventoryScopes']:
        name = scope['scope']
        if name in selected:
            raise ValueError('Scope repeated')
        selected[name] = scope['selections']
        for entry in scope.get('reconstructions', []):
            plan, description = entry['plan'], entry['description']
            key = digest([name, plan])
            if key in rendered:
                raise ValueError('Ambiguous plan in scope')
            result = stages[identity(description['name'], plan)]
            if result['stage'] == 'Planning hold':
                review = receipts[result['id']]
                result['reasons'] = [review.get(k, k) for k in result['reasons']]
            rendered[key] = dict(scope=name, description=description, plan=plan, outcome=result)
    return generation, selected, rendered


def original():
    verify_manifest(BASE / 'evidence.sha256', BASE)
    generation, selected, before = index(PRIOR)
    if read(BASE / 'live/run.json') != read(PRIOR / 'live/run.json'):
        raise ValueError('Baseline inputs changed')
    if records(generation) != records(read(BASE / 'live/generation.json')):
        raise ValueError('Baseline reconstructions changed')
    for row, label in zip(before.values(), read(BASE / 'labels.json'), strict=True):
        if any(row[k] != label[k] for k in ('plan', 'description')):
            raise ValueError('Unmatched original label')
        row.update(n=label['n'], verdict=label['verdict'], novel=label['novel'])
    return selected, before


def compare(selected, before):
    if read(PRIOR / 'live/run.json') != read(DEST / 'live/run.json'):
        raise ValueError('Model, inventory or request changed')
    generation, actual, after = index(DEST)
    gear = read(DEST / 'live/source.json')
    verify_cues(generation, gear, archived=True)
    blind = blind_records(generation, gear)
    if blind != read(DEST / 'blind.json'):
        raise ValueError('Blind descriptions changed')
    labels = read(DEST / 'labels.json')
    for row, record, case, label in zip(after.values(), records(generation), blind, labels, strict=True):
        verify_reconstruction(record)
        if (case != {k: label[k] for k in case} or row['description'] != case['description']
                or row['plan'] != case['plan'] or label['verdict'] not in ('valid', 'problem', 'verify')
                or not label['reason'].strip()):
            raise ValueError('Invalid independent judgment')
        row.update(n=label['n'], verdict=label['verdict'], reason=label['reason'])
    if selected != actual:
        raise ValueError('Selection differs across runs')
    paired = []
    for key in dict.fromkeys([*before, *after]):
        old, new = before.get(key), after.get(key)
        change = ('new rendering' if not old else 'missing rendering' if not new else
                  'renamed' if old['description']['name'] != new['description']['name'] else
                  'changed cues' if old['description'] != new['description'] else 'unchanged')
        paired.append(dict(change=change, before=old, after=new))
    save(DEST / 'results.json', paired)
    selected_count = sum(len(batch['selected']) for batches in selected.values() for batch in batches)
    lines = ['# Plan-based cue replay', '',
             f'{selected_count} selections across {len(selected)} identical inventory scopes. '
             'Rows match on scope and full physical plan. Names and movement details can change. '
             'Each set of descriptions was assessed independently without validator outcomes. '
             'Model judgments can vary across batches.', '',
             '| Stage | Previous | Compiled |', '|---|---:|---:|']
    counts = [Counter(r['outcome']['stage'] for r in rows.values()) for rows in (before, after)]
    for stage in sorted(counts[0].keys() | counts[1].keys()):
        lines.append(f'| {stage} | {counts[0][stage]} | {counts[1][stage]} |')
    shared = [p for p in paired if p['before'] and p['after']]
    passed = {k for k, r in after.items() if r['outcome']['stage'] == 'Audit PASS'}
    prior = {k for k, r in before.items() if r['outcome']['stage'] == 'Audit PASS'}
    lines += ['', f'Of {len(shared)} plans described in both runs, {len(prior & passed)} passed both audits, '
              f'{len(prior - passed)} earlier passes were lost and {len((passed - prior) & before.keys())} '
              f'previously withheld plans passed. Another {len(passed - before.keys())} passes came from newly described plans.',
              '', '## Independent assessment of current audit passes', '',
              '| Case | Name | Assessment | Reason |', '|---|---|---|---|']
    for key, row in after.items():
        if key in passed:
            lines.append(f"| {row['n']} | {row['description']['name']} | {row['verdict']} | {row['reason']} |")
    lines += ['', '[All independent assessments](labels.json)', '', '## Plan matches', '',
              '| Original case | Original label | Prior name | Current name | Change | Previous | Current |',
              '|---|---|---|---|---|---|---|']
    for pair in paired:
        old, new = pair['before'] or {}, pair['after'] or {}
        cells = [old.get('n'), old.get('verdict', '') + (' · novel' if old.get('novel') else ''),
                 old.get('description', {}).get('name'), new.get('description', {}).get('name'), pair['change'],
                 old.get('outcome', {}).get('stage'), new.get('outcome', {}).get('stage')]
        lines.append('| ' + ' | '.join(str(v or '—').replace('|', '/').replace('\n', ' ') for v in cells) + ' |')
    lines += ['', '[Full cues and decisions](results.json) · [Cue reviews](live/cue-reviews.json) · '
              '[Generation evidence](live/generation.json)']
    (DEST / 'report.md').write_text('\n'.join(lines) + '\n')
    print('Previous and compiled', *counts)
    print('Plan matches', Counter(r['change'] for r in paired))


def main(live):
    selected, before = original()
    if live:
        cache = DEST / 'cache'
        cache.mkdir(mode=0o700, parents=True, exist_ok=True)
        for path in (PRIOR / 'cache').iterdir():
            if path.is_file() and len(path.name) == 64 and not (cache / path.name).exists():
                copyfile(path, cache / path.name)
        generate_sample(kinematics=True, downstream=DEST)
    compare(selected, before)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live', action='store_true', help='Resume the isolated generation before scoring')
    main(parser.parse_args().live)
