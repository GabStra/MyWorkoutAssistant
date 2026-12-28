"""Offline, same-candidate replay of the December 400 and paired physical mutations."""
import argparse
import hashlib
import json
from collections import Counter, defaultdict
from copy import deepcopy
from pathlib import Path

from exercise_library_generator_pkg import generator as g, incremental, movement_cycle, movement_identity, publication
from exercise_library_generator_pkg.discovery import discover
from exercise_library_generator_pkg.movement_trace import _valid_trace
from exercise_library_generator_pkg.physical_requirements import issues
from exercise_library_generator_pkg.transitions import PATHS
from exercise_library_generator_pkg.movement_contract import equipment_checks
from exercise_library_generator_pkg.physical_frame import OPPOSITE
from exercise_library_generator_pkg.plan_metadata import choices, compile_intent
from exercise_library_generator_pkg.structured_discovery import missing_evidence, resources, validate_plan

LIBS = Path(__file__).resolve().parents[2] / 'exercise_libraries'
BASE = LIBS / 'full_inventory_20261227'
ARCHIVE = LIBS / 'path_replay_20261228'
OUT = LIBS / 'constraint_replay_20261228'


def annotate(trace, line):
    # Independently read from setup/execution only, aligned to archived phase order.
    _, grip, actor, *verbs = line.replace('?', 'unknown').split()
    owners = grip.split('>')
    if len(owners) == 1:
        owners *= len(verbs) + 1
    trace.update(actor=actor, owner=owners[0])
    for phase, verb, owner in zip(trace['phases'], verbs, owners[1:], strict=True):
        phase.update(path=verb, owner=owner)
    assert _valid_trace(trace, legacy=False), line


def read(path):
    return json.loads(path.read_text())


def save(name, value):
    OUT.mkdir(exist_ok=True)
    (OUT / name).write_text(json.dumps(value, indent=2, ensure_ascii=False) + '\n')


def inventory_replay(gear):
    inventory = read(BASE / 'inventory.json')
    archives = []
    for path in ('full_blind_20261227', 'full_blind_20261227/broader', 'coverage_20261227_aeUkdU'):
        old = read(LIBS / path / 'library.coverage.json')
        old['exerciseDefinitions'] = read(LIBS / path / 'library.json')['exerciseDefinitions']
        archives.append((path, old))
    report, intents = {}, {}
    seeds, _ = incremental.reviewed_seeds(inventory, gear, discover(gear)[0], report)
    solved = incremental.restore_plans(inventory, gear, seeds, archives, report, intents=intents)
    save('restoration.json', report['planReuse'])
    return dict(eligible=len(report['movementInventory']['targets']), solver=len(solved), proposal=len(intents))


def rejected(check, *args):
    try:
        check(*args)
    except ValueError:
        return True
    return False


def spatial_mutations(rows, items, readings):
    """Single-property interventions before cue verification. Count clean controls separately."""
    from exercise_library_generator_pkg import spatial
    totals = defaultdict(Counter)
    for row in rows:
        f = readings.get(row['id'])
        if not f:
            continue
        gear = spatial.equipment_facts(row, items)

        def pair(label, **change):
            original = spatial.concerns(f, gear)
            altered = spatial.concerns(dict(f, **change), gear)
            totals[label]['pairs'] += 1
            totals[label]['clean'] += int(not original)
            totals[label]['newAlerts'] += int(not original and bool(altered))

        if gear['coupling'] == 'rigid' and f['spacing'] == 'fixed':
            pair('grip convergence', spacing='narrows')
        if f['mode'] == 'effort' and f['joint'] != 'unknown':
            if gear['coupling'] in ('rigid', 'free') and f['axis'] == 'horizontal':
                pair('axis parallel to gravity', axis='vertical')
            if gear['source'] == 'anchor' and f['travel'] in OPPOSITE and f['pull'] == OPPOSITE[f['travel']]:
                pair('reverse cable force', pull=f['travel'])
        if sum('GYMNASTIC_RINGS' in s for s in gear['supports']) == 1:
            for i, event in enumerate(f['events']):
                if 'hands_suspended' in event['contacts'] and 'feet_suspended' not in event['contacts']:
                    events = deepcopy(f['events'])
                    events[i]['contacts'].append('feet_suspended')
                    pair('simultaneous suspension', events=events)
                    break
    return totals


def mutate(row, plan, trace, solver, items, gear, counts, matched):
    def pair(name, original, changed):
        count = counts[name]
        count['pairs'] += 1
        count['controlFailures'] += int(bool(original))
        if not original and changed:
            count['reviews' if changed == 'REVIEW' else 'rejections'] += 1
        count['mutationsBlocked'] += int(bool(changed))
        count['newDetections'] += int(bool(changed) and not original)

    if solver:
        device = row.get('equipmentId')
        load, supports = resources(gear, [device] if device else [])
        program = solver['plan']
        validate_plan(program, load, supports)
        altered = dict(program, lever='through_pivot')
        pair('invalid lever', False, rejected(validate_plan, altered, load, supports))
        if program['travel'] in OPPOSITE:
            reverse = dict(program, travel=OPPOSITE[program['travel']])
            pair('reversed load travel', False, rejected(validate_plan, reverse, load, supports))
        if program['contact'] == 'handle':
            pair('two grips on one handle', False, rejected(validate_plan, dict(program, gripHands=2), load, supports))
    else:
        intent = incremental._restore_intent(row, plan, items)
        options = choices(row, items, row['planningProfile']['derived']['muscles']['primary'])
        compile_intent(intent, options)
        for i, (joint, action) in enumerate(intent['actions']):
            if [joint, action] == ['elbow', 'flexion']:
                for replacement in ('plantarflexion', 'invalid_action'):
                    bad = deepcopy(intent)
                    bad['actions'][i][1] = replacement
                    pair('elbow ' + replacement, False, rejected(compile_intent, bad, options))
                break

    kind = items.get(row.get('equipmentId'), {}).get('type')

    def blocked(t):
        result = movement_cycle.check(plan, t, kind)
        if result['conflicts']:
            return 'REJECT'
        if result['missing'] or result['review']:
            return 'REVIEW'
        return ''

    observed = movement_cycle.check(plan, trace, kind)
    if kind in ('DUMBBELL', 'DUMBBELLS') and trace.get('owner') in ('single','left','right','shared','pair'):
        wrong = 'single' if trace['owner'] == 'pair' else 'pair'
        changed = dict(trace, owner=wrong, phases=[dict(p, owner=wrong) for p in trace['phases']])
        pair('change held object count', blocked(trace), blocked(changed))
    for i, phase in enumerate(trace['phases']):
        if 'supportHands' in phase and phase['owner'] in ('pair','shared','single','left','right') and plan['equipment']['contact'] in ('grip','handle','rope','bar'):
            changed = deepcopy(trace)
            changed['phases'][i]['supportHands'] = '2'
            pair('simultaneous overallocated hands', blocked(trace), blocked(changed))
            break
    if trace.get('owner') in ('left','right') and 'handoff' in trace['phases'][0]:
        changed = deepcopy(trace)
        changed['phases'][0].update(owner='left' if trace['owner']=='right' else 'right', handoff='no')
        pair('change owner with no transfer', blocked(trace), blocked(changed))
    if (kind in ('DUMBBELL','DUMBBELLS','BARBELL') and observed['protocol']=='repetition'
            and plan['equipment']['contact']=='grip' and trace['phases'][0].get('travel')=='up'):
        changed = deepcopy(trace)
        changed['phases'][0].update(role='resisted', travel='down')
        pair('declare gravity-assisted resistance', blocked(trace), blocked(changed))
    work = [i for i, p in enumerate(trace['phases']) if p['action'] not in ('hold', 'unknown')]
    if observed['protocol'] == 'repetition' and len(work) == 2:
        pair('truncate after first stroke', blocked(trace), blocked(dict(trace, phases=trace['phases'][:work[0]+1])))
        phases = trace['phases'][:]
        first, second = work
        a, b = (PATHS.get(phases[i].get('path'), (None, None))[1] for i in work)
        if a and b and a[0] != a[1] and a == b[::-1]:
            changed = phases[:]
            changed[second] = dict(phases[second], path=phases[first]['path'])
            pair('reverse only return path', blocked(trace), blocked(dict(trace, phases=changed)))
        if {phases[first]['action'], phases[second]['action']} in (
                {'push', 'pull'}, {'raise', 'lower'}, {'flex', 'extend'}):
            phases[second] = phases[first]
            changed = dict(trace, phases=phases)
            pair('repeat effort instead of reverse', blocked(trace), blocked(changed))

            def without_paths(t):
                return dict(t, phases=[dict(p, path='unknown') for p in t['phases']])

            if not blocked(trace) and not blocked(without_paths(trace)):
                matched['eligible'] += 1
                matched['withoutPaths'] += int(bool(blocked(without_paths(changed))))
                matched['withPaths'] += int(bool(blocked(changed)))
    if observed['protocol'] == 'hold' and not work:
        changed = dict(trace, phases=[dict(p, action='push', **({'role':'effort','travel':'up'} if 'role' in p else {})) for p in trace['phases']])
        pair('replace hold with movement', blocked(trace), blocked(changed))
    # Keep the candidate fixed and introduce an existing equivalent definition.
    copy = dict(row, id='copy', name='Alternate wording')

    def duplicate(existing):
        report = dict(movementPlans={row['id']: plan, 'copy': plan})
        return 'copy' in publication.decisions([copy], existing, items, report)

    pair('renamed duplicate', duplicate([]), duplicate([row]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument('--extraction', choices=['fixed','control','fresh'],
                        help='Same prior phases, or newly captured phases with prior/new contact readings')
    source.add_argument('--spatial', choices=['fixed', 'control', 'fresh'])
    source.add_argument('--identity', action='store_true', help='Apply metadata and identity to fresh traces')
    source.add_argument('--identity-fixed', action='store_true', help='Apply metadata and identity to baseline traces')
    source.add_argument('--fresh-control', action='store_true', help='Fresh readings without the identity gate')
    source.add_argument('--structured', action='store_true', help='Use the new strict tool readings')
    source.add_argument('--opencode', action='store_true', help='Replay the frozen OpenCode Go cue readings')
    args = parser.parse_args()
    receipt = read(ARCHIVE / 'opencode_traces.json') if args.opencode else None
    prefix = 'opencode_' if receipt else 'annotated_'
    global OUT
    baseline = OUT
    identity_dir = BASE.parent/'identity_replay_20261228'
    if args.extraction:
        args.spatial = args.extraction
    if args.spatial:
        args.identity = True
        baseline = identity_dir
        args.identity_fixed = args.spatial == 'fixed'
    if args.identity or args.identity_fixed or args.fresh_control:
        OUT = BASE.parent/'spatial_replay_20261228' if args.spatial else identity_dir
        args.structured = True
    geometry_dir = OUT
    phases = baseline if args.identity_fixed else OUT
    if args.extraction:
        previous = OUT
        OUT = BASE.parent/'extraction_20261228'
        phases = previous if args.extraction == 'fixed' else OUT
        geometry_dir = previous if args.extraction == 'control' else OUT/'roles'
    if args.structured:
        receipt = read(phases / 'verified_traces.json')
        prefix = ('identity_' if args.identity else 'fixed_' if args.identity_fixed else
                  'control_' if args.fresh_control else 'structured_')
    if args.spatial:
        prefix = args.spatial + '_'
    for name, digest in read(BASE / 'audit/freeze.json').items():
        assert hashlib.sha256((BASE / 'audit' / name).read_bytes()).hexdigest() == digest
    audits = read(BASE / 'audit.json')
    assert read(BASE / 'audit/labels.json') == [
        {k: a[k] for k in ('n','verdict','category','reason','duplicateOf')} for a in audits]
    rows = read(BASE / 'broader/library.json')['exerciseDefinitions']
    assert rows == read(BASE/'audit-input.json') + read(BASE/'broader/audit-input.json')
    by_id = {a['id']: a for a in audits}
    assert set(by_id) == {r['id'] for r in rows} and len(by_id) == len(rows) == 400
    if receipt:
        assert receipt['inputs'] == hashlib.sha256(json.dumps(rows).encode()).hexdigest()
        if args.structured:
            assert receipt['processed'] == [r['id'] for r in rows]
            assert set(receipt['checks']) <= set(receipt.get('verificationIds', ()))
            assert all(_valid_trace(t, legacy=False) for t in receipt['checks'].values())
        assert set(receipt['traces']) <= set(by_id)
        assert all(_valid_trace(t, legacy=False) for t in receipt['traces'].values())
    gear = read(BASE/'equipment.json')
    items = g._all_equipment_items(gear)
    counts, records, retained, prior = defaultdict(Counter), [], [], {}
    lines = Path(__file__).with_name('physical_paths_400.txt').read_text().splitlines()
    assert len(lines) == len(rows)
    inputs = hashlib.sha256()
    matched = Counter()
    for folder in (BASE, BASE/'broader'):
        report = read(folder/'library.coverage.json')
        batch = read(folder/'audit-input.json')
        report.update(retainedMovementPlans=prior.get('movementPlans', {}),
                      retainedCatalogueReview=prior.get('catalogueReview', []))
        if args.identity or args.identity_fixed:
            readings = read(identity_dir/'identities.json')
            assert readings['inputs'] == receipt['inputs'] and readings['processed'] == receipt['processed']
            report.update(physicalIdentities={k:movement_identity.project(v, receipt['traces'].get(k)) for k,v in readings['readings'].items()},
                          metadataChecks=read(identity_dir/'metadata.json'), identityChecks=read(identity_dir/'pairs.json'))
        if args.extraction or args.spatial in ('fixed', 'fresh'):
            from exercise_library_generator_pkg import spatial
            data = read(geometry_dir/'geometry.json')
            assert data['inputs'] == receipt['inputs'] and data['processed'] == receipt['processed']
            proofs = read(geometry_dir/'checks.json')
            if args.extraction and args.extraction != 'control':
                assert data['schema'] == spatial.SCHEMA and data['prompt'] == spatial.PROMPT
                assert proofs['prompt'] == spatial.VERIFY
                for r in rows:
                    cues = r['planningProfile']['inferred']
                    assert data['readings'][r['id']]['stroke'] in spatial._contract(cues)['properties']['stroke']['enum']
            else:
                assert hashlib.sha256((geometry_dir/'geometry.json').read_bytes()).hexdigest() == (
                    '0c5f1b10f18a5d54f4d0873b939c0903f4b33461fd4ee3529eb724542bc984d1')
                assert hashlib.sha256((geometry_dir/'checks.json').read_bytes()).hexdigest() == (
                    '976d9603cc5652631a9fae16b9764bd83dc4f1187018e8a315625067afe13553')
            report.update(spatialReadings=data['readings'], spatialChecks=proofs['checks'])
            assert set(data['readings']) == set(by_id)
            assert all(r['id'] in proofs['checks'] for r in spatial.disputed(batch, items, report))
        traces = movement_cycle.collect(batch, report, None, 1)
        assert set(traces) == set(report['movementPlans']) == {r['id'] for r in batch}
        held = {}
        for n, row in enumerate(batch, len(records) + 1):
            k = row['id']
            cues = row['planningProfile']['inferred']
            actions = '/'.join(p['action'] for p in traces[k]['phases'])
            inputs.update(f"{n} {actions} | {cues['setupCue']} | {cues['executionCue']}\n".encode())
            assert int(lines[n-1].split()[0]) == n
            if receipt:
                traces[k] = receipt['traces'].get(k)
            else:
                annotate(traces[k], lines[n-1])
            plan = report['movementPlans'][k]
            solver = report.get('physicalPlans', {}).get(k)
            gaps = issues(row, gear)
            conflicts = equipment_checks(row, items, pending=gaps)
            if solver:
                gaps += missing_evidence(row, solver, gear)
            if traces[k]:
                mutate(row, plan, traces[k], solver, items, gear, counts, matched)
            if conflicts or gaps:
                held[k] = conflicts + gaps
                publication.record(report, row, 'REJECT' if conflicts else 'REVIEW', held[k])

        def verify(disputed):
            assert all(r['id'] in receipt.get('verificationIds', ()) for r in disputed)
            return receipt['checks']

        held.update(publication.screen([r for r in batch if r['id'] not in held], retained, items, report,
                                       traces, verify=verify if args.structured else None))
        for row in batch:
            k = row['id']
            a = by_id[k]
            assert a['name'] == row['name']
            cycle = report['movementCycles'].get(k, {})
            records.append(dict(n=a['n'], inputOrdinal=len(records)+1, name=row['name'], verdict=a['verdict'], category=a['category'],
                                auditReason=a['reason'], duplicateOf=a['duplicateOf'],
                                decision=report['publicationDecisions'][k],
                                before=a['validator'], held=held.get(k, []), phaseReview=cycle.get('review', []),
                                identityReview=report['publicationReview'].get(k, [])))
        retained.extend(r for r in batch if r['id'] not in held)
        prior = report
    assert inputs.hexdigest() == '644d445f8b40d776d80a4f8608669ac00925051ead91d0d0f1b104a8d2c3c604'

    def score(predicate):
        return Counter(r['verdict'] for r in records if predicate(r))
    result = dict(decisions={status: score(lambda r: r['decision']==status)
                             for status in ('PASS', 'REVIEW', 'REJECT')}, total=score(lambda r: True), originalPublished=len(rows), retained=len(retained),
                  retainedVerdicts=score(lambda r: not r['held']),
                  missedByIssue=Counter(r['category'] for r in records if not r['held'] and r['verdict']=='issue'),
                  oldAlerts=score(lambda r: r['before'] != 'PASS'), held=score(lambda r:r['held']),
                  newlyHeldFromPass=score(lambda r:r['held'] and r['before']=='PASS'),
                  alertsOrHeld=score(lambda r:r['held'] or r['before']!='PASS' or r['phaseReview'] or r['identityReview']),
                  byIssue=Counter(r['category'] for r in records if r['held'] and r['verdict']=='issue'),
                  inventory=inventory_replay(gear), matchedRepeatedEffort=matched,
                  mutationTotals=sum(counts.values(), Counter()), mutations=counts)
    if receipt:
        result.update(model=receipt['model'], validReadings=len(receipt['traces']))
    if args.extraction or args.spatial in ('fixed', 'fresh'):
        result['spatialMutations'] = spatial_mutations(rows, items, data['readings'])
    save(prefix + 'cases.json', sorted(records, key=lambda x:x['n']))
    save(prefix + 'summary.json', result)
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
