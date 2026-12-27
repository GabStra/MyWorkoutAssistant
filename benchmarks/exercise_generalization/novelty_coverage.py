"""Rebuild production coverage from cached evidence and verify every offered option."""
from collections import Counter
import json

from benchmark import read, save
from exercise_library_generator_pkg.incremental import Update
from exercise_library_generator_pkg.mechanical_novelty import compiled_task, offer, prioritize, signature, uncovered
from exercise_library_generator_pkg.structured_discovery import _ask, discover_scope, enumerate_plans, resources
from plan_generate import replay_space, cue_folder, cue_inputs, digest, discovery_history

def verify_scope(sample, scope, gear, ids, retained, history, previous, invoke, delta, bearing, orientation, evidence=False, singular=False, recover_novelty=False):
    rows = [r for r in retained if r.get('equipmentId') in (ids or {None})]
    description = scope['scope']
    if rows:
        description += ('\nPreviously reviewed movements in this scope are retained. Discover only genuinely '
                        'new movements. Do not propose spelling, grip, programming or metadata changes.\n'
                        + json.dumps([r['name'] for r in rows], ensure_ascii=False))
    receipt = {'rejected': []}
    discover_scope(gear, ids, read(sample / 'live/run.json')['request'], description, [], invoke,
                   receipt, retained=rows, history=history, references=previous, physical_novelty=delta,
                   joint_model=bearing, orientation_model=orientation, evidence_review=evidence, singular=singular,
                   recover_novelty=recover_novelty)
    fields = ('selections', 'compiledPlans', 'noveltyScreen', 'reconstructions', 'renderedPlans')
    if evidence:
        fields += ('fidelityReviews',)
    if recover_novelty:
        fields += ('aliasReviews',)
    for field in fields:
        if digest(receipt.get(field, [])) != digest(scope.get(field, [])):
            raise ValueError(f'Production replay differs for {field}')


def main(expanded=False, contrast=False, delta=False, bearing=False, orientation=False, evidence=False, isolated=False, normalized=False, recovery=False, solver=False, targeted=False):
    solver = solver or targeted
    recovery = recovery or solver
    normalized = normalized or recovery
    isolated = isolated or normalized
    evidence = evidence or isolated
    orientation = orientation or evidence
    bearing = bearing or orientation
    delta = delta or bearing
    contrast = contrast or delta
    expanded = expanded or contrast
    sample = cue_folder(novelty=True, expanded=expanded, contrast=contrast, delta=delta, bearing=bearing, orientation=orientation, evidence=evidence, isolated=isolated, normalized=normalized, recovery=recovery, solver=solver, targeted=targeted)
    root = sample.parent
    base, previous, gear, _ = cue_inputs(novelty=True, expanded=expanded, contrast=contrast, delta=delta, bearing=bearing, orientation=orientation, evidence=evidence, isolated=isolated, normalized=normalized, recovery=recovery, solver=solver, targeted=targeted)
    retained = Update(base, gear, None).retained
    history = discovery_history(gear, expanded=expanded, contrast=contrast, delta=delta, bearing=bearing, orientation=orientation, evidence=evidence, isolated=isolated, normalized=normalized, recovery=recovery, solver=solver, targeted=targeted)
    model = read(sample / 'live/run.json')['model']

    def invoke(messages):
        return (sample / 'cache' / digest([model, messages])).read_text()

    def ask(prompt, data, expected):
        return _ask(invoke, prompt, data, expected)

    generation = read(sample / 'live/generation.json')
    original = read(root / 'fresh/live/generation.json') if not expanded else None
    if not expanded and read(root / 'fresh/blind.json') != read(sample / 'blind.json'):
        raise ValueError('Descriptions differ between the two coverage runs')
    totals = Counter()
    summary = []
    if original:
        for scope, prior in zip(generation['inventoryScopes'], original['inventoryScopes'], strict=True):
            if scope['scope'] != prior['scope'] or scope['selections'] != prior['selections']:
                raise ValueError('Different inventory or selection')
    def family(plan):
        return plan['pattern'] if targeted else plan.get('extension', {}).get('kind', 'original')

    families = {}
    for scope in generation['inventoryScopes']:
        ids = {k['id'] for k in gear['equipments'] if k['id'] in scope['scope']}
        primary, supports = resources(gear, ids)
        if contrast:
            verify_scope(sample, scope, gear, ids, retained, history, previous, invoke, delta, bearing, orientation, evidence,
                         singular=evidence, recover_novelty=recovery)
        plans = enumerate_plans(primary, supports, expanded=expanded)
        replay = {}
        available = uncovered(plans, primary, supports, retained, history, ask, replay)
        coverage, = replay['mechanicalCoverage']
        if contrast:
            prior = [r['plan'] for r in history if r['equipmentId'] == (primary and primary['id'])]
            prior.extend(r['plan'] for r in coverage['covered'])
            offered = prioritize(available, prior, coverage)
        else:
            offered = offer(available, coverage)
        options = {f'C{i}': p for i, p in enumerate(offered)}
        if options:
            coverage['offeredPlans'] = options
        if [coverage] != scope['mechanicalCoverage']:
            raise ValueError('Coverage replay differs')
        selected = [options[key] for key in scope['selections'][0]['selected']]
        if selected != [record['plan'] for record in scope.get('compiledPlans', [])]:
            raise ValueError('Unselected or missing compiled plans')
        keys = [signature(p, supports) for p in options.values()]
        if len(set(keys)) != len(keys) or set(keys) & {signature(r['plan'], supports) for r in coverage['covered']}:
            raise ValueError('Covered mechanics reached selection')
        stages = [('plans', plans), ('available', available), ('offered', options.values()),
                  ('selected', selected), ('described', [r['plan'] for r in scope.get('reconstructions', [])])]
        if targeted:
            stages.extend([('clear', [p for p in plans if p not in [r['plan'] for r in coverage['transferHolds']]]),
                           ('screened', [r['plan'] for r in scope.get('noveltyScreen', [])])])
        for stage, group in stages:
            for plan in group:
                kind = family(plan)
                families.setdefault(kind, Counter())[stage] += 1
        covered = Counter(r['source'] for r in coverage['covered'])
        counts = dict(plans=len(plans), held=len(coverage['transferHolds']), variants=coverage['equivalentVariants'],
                      history=covered['history'], library=covered['library'], available=len(available),
                      offered=len(options), selected=len(selected))
        if counts['plans'] != sum(counts[k] for k in ('held', 'variants', 'history', 'library', 'available')):
            raise ValueError('Coverage accounting differs')
        totals.update(counts)
        summary.append(dict(scope=primary['name'] if primary else 'Body weight', **counts))
    save(root / 'coverage.json', summary)
    summary.append(dict(scope='Total', **totals))
    lines = ['# Mechanical coverage before selection', '',
             f"Compared {len(retained)} retained entries from the {len(base['exerciseDefinitions'])}-entry base "
             f"and {len(history)} earlier structured records. Historical records include rejected drafts. "
             "Coverage does not imply prior approval. Variants collapse equivalent signatures within the option pool.",
             '', '| Scope | Plans | Held | Variants | History | Library | Available | Offered | Selected |',
             '|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
    for row in summary:
        lines.append('| ' + ' | '.join(map(str, row.values())) + ' |')
    lines += ['', 'The selector can see up to 80 options per scope. Conflicting matches remain eligible '
              'after options without a proposed match. The alias check runs after reconstruction, before emission.',
              '']
    if delta:
        screened = read(sample / 'screen-results.json')
        checked = [r for r in screened if 'physicalReview' in r or 'recoveryReview' in r]
        reopened = [r for r in checked if not r['held']]
        lines += [f"The screen reviewed {len(screened)} descriptions and compared {len(checked)} suspected "
                  f"repeats against physical plans. It reopened {len(reopened)} for reconstruction. "
                  f"Independent review classified {sum(r['novel'] for r in reopened)} of those as novel.",
                  '', '| Screen outcome | Novel | Repeat |', '|---|---:|---:|']
        for status, held in [('Held', True), ('Sent to reconstruction', False)]:
            group = [r for r in screened if r['held'] == held]
            novel = sum(r['novel'] for r in group)
            lines.append(f'| {status} | {novel} | {len(group) - novel} |')
        lines.append('')
    if expanded:
        unique = set()
        passed = set()
        for record in read(sample / 'results.json'):
            task = (record['primary'], compiled_task(record['plan'], record['description']))
            if record['stage'] == 'Audit PASS':
                if task in passed:
                    raise ValueError('Duplicate compiled task passed the audit')
                passed.add(task)
            if record['novel'] and record['verdict'] == 'valid':
                unique.add(task)
            counts = families[family(record['plan'])]
            counts['pass'] += record['stage'] == 'Audit PASS'
            counts['novel'] += record['novel'] and record['verdict'] == 'valid'
            counts['approvedNovel'] += record['novel'] and record['verdict'] == 'valid' and record['stage'] == 'Audit PASS'
        if targeted:
            lines += ['| Pattern | Plans | Transfer clear | Available | Offered | Selected | Screened | Reconstructed | Audit passes | Valid novel passes |',
                      '|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
            columns = ('plans', 'clear', 'available', 'offered', 'selected', 'screened', 'described', 'pass', 'approvedNovel')
        else:
            lines += ['| Mechanics | Plans | Available | Offered | Selected | Described | Valid and novel | Audit passes | Valid novel passes |',
                      '|---|---:|---:|---:|---:|---:|---:|---:|---:|']
            columns = ('plans', 'available', 'offered', 'selected', 'described', 'novel', 'pass', 'approvedNovel')
        for kind, counts in families.items():
            lines.append(f"| {kind} | " + ' | '.join(str(counts[k]) for k in columns) + ' |')
        lines += ['', f'{len(unique)} distinct tasks were independently judged valid and novel after grouping '
                  'descriptions with identical setups, contacts and ordered joint actions within an implement. '
                  'Novelty is relative to the historical names available to the reviewers.', '',
                  ('[Screened cases](fresh/screen-results.json) · ' if contrast else
                   '[Offset reconstruction probe](offset-probe.json) · [Mutation checks](space-checks.json) · ') +
                  '[Final audit](fresh/report.md) · '
                  '[Detailed evidence](fresh/live/generation.json)']
    else:
        lines += ['[Historical comparison](report.md) · [Final audit](final/report.md) · '
                  '[Detailed evidence](final/live/generation.json)']
    (root / 'coverage.md').write_text('\n'.join(lines) + '\n')
    print(totals)


if __name__ == '__main__':
    import sys
    with replay_space('--families' in sys.argv):
        main('--expanded' in sys.argv, '--contrast' in sys.argv, '--delta' in sys.argv, '--bearing' in sys.argv, '--orientation' in sys.argv, '--evidence' in sys.argv, '--isolated' in sys.argv, '--normalized' in sys.argv, '--recovery' in sys.argv, '--solver' in sys.argv, '--families' in sys.argv)
