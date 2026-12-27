"""Generate an isolated structured sample and replay the unchanged audit offline."""
import hashlib
import json
from pathlib import Path

from benchmark import HISTORY, OUT, decisions, generate, read, save as save_path


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def inputs(reconstruct=False):
    base, previous, gear, items = generate.inputs()
    for folder, count in [
            (HISTORY.parents[2] / 'fresh', 83),
            (HISTORY.parents[1] / 'unseen', 96),
            (HISTORY.parent / 'new', 74),
            (HISTORY / 'live', 76),
            (OUT / 'live', 90),
            (OUT / 'force/live', 101), (OUT / 'structured/live', 10), (OUT / 'structured/final/live', 8)]:
        drafts = read(folder / 'inventory-drafts.json')
        if len(drafts) != count:
            raise ValueError(f'Unexpected draft count in {folder}')
        previous.extend(drafts)
    if reconstruct:
        drafts = read(OUT / 'structured/holdout/live/inventory-drafts.json')
        if len(drafts) != 5:
            raise ValueError('Unexpected structured holdout size')
        previous.extend(drafts)
    return base, previous, gear, items


def fresh_inputs(constraints=False, kinematics=False):
    base, previous, gear, items = inputs(True)
    seen = {r['name'] for r in previous}
    for path in sorted((OUT / 'structured').rglob('generation.json')):
        sample = path.relative_to(OUT / 'structured').parts[0]
        if (sample == 'kinematics' or (sample == 'constraints' and not kinematics)
                or (sample == 'fresh' and not (constraints or kinematics))):
            continue
        for scope in read(path)['inventoryScopes']:
            names = [r['description']['name'] for r in scope.get('reconstructions', [])]
            names.extend(r['candidate']['name'] for r in scope.get('renderedPlans', []))
            for name in names:
                if name not in seen:
                    seen.add(name)
                    previous.append(dict(name=name))
    return base, previous, gear, items


# Each stage uses every earlier sample, never its own answers. Counts protect
# against truncated snapshots. The first two stages also have paired controls.
STAGES = (
    ('cues/fresh', 37), ('transfer/fresh', 20), ('novelty/final', 38),
    ('expanded/fresh', 53), ('phases/verified/fresh', 19), ('contrast/fresh', 19),
    ('delta/verified/fresh', 22), ('bearing/fresh', 36), ('orientation/checked/fresh', 27),
    ('evidence/production/fresh', 16), ('isolated/verified/fresh', 21),
    ('normalized/fresh', 10), ('recovery/final/fresh', 8), ('solver/fresh', 13), ('families/fresh', None),
)
SCREEN_START = next(i for i, (path, _) in enumerate(STAGES) if path == 'contrast/fresh')


def replay_space(targeted=False):
    """Freeze the option space for cached runs recorded before the new families."""
    from contextlib import nullcontext
    from unittest.mock import patch
    from exercise_library_generator_pkg import structured_discovery
    return nullcontext() if targeted else patch.object(structured_discovery, 'additional_plans', return_value=())


def _stage(*flags):
    return max((i for i, enabled in enumerate(flags, 1) if enabled), default=0)


def cue_folder(transfer=False, novelty=False, expanded=False, phases=False, contrast=False, delta=False, bearing=False, orientation=False, evidence=False, isolated=False, normalized=False, recovery=False, solver=False, targeted=False):
    stage = _stage(transfer, novelty, expanded, phases, contrast, delta, bearing,
                   orientation, evidence, isolated, normalized, recovery, solver, targeted)
    return OUT / STAGES[stage][0]


def cue_inputs(transfer=False, novelty=False, expanded=False, phases=False, contrast=False, delta=False, bearing=False, orientation=False, evidence=False, isolated=False, normalized=False, recovery=False, solver=False, targeted=False):
    stage = _stage(transfer, novelty, expanded, phases, contrast, delta, bearing,
                   orientation, evidence, isolated, normalized, recovery, solver, targeted)
    base, previous, gear, items = fresh_inputs(kinematics=True)
    if solver or targeted:
        base = read(HISTORY.parents[3] / 'active.json')
        if any(base[k] != v for k, v in gear.items()):
            raise ValueError('Active inventory changed')
    prior = OUT / 'structured/kinematics/live'
    records = [r for s in read(prior / 'generation.json')['inventoryScopes']
               for r in s.get('reconstructions', [])]
    if len(records) != 31:
        raise ValueError('Incomplete kinematic history')
    ids = {r['id'] for r in previous if 'id' in r}
    drafts = [prior / 'inventory-drafts.json', *sorted((OUT / 'downstream').rglob('inventory-drafts.json'))]
    samples = list(STAGES[:stage])
    if stage:
        samples.insert(0, ('cues/paired', 36))
    if stage >= 2:
        samples.insert(3, ('transfer/checked', 20))
    for sample, count in samples:
        folder = OUT / sample / 'live'
        generation = read(folder / 'generation.json')
        if (sample, count) in STAGES[SCREEN_START:]:
            cases = screened_records(generation, gear)
            actual = shuffled_records(cases)
            reference = folder.parent / 'screen-blind.json'
        else:
            cases = [r for s in generation['inventoryScopes'] for r in s.get('reconstructions', [])]
            actual = blind_records(generation, gear)
            reference = (OUT / 'transfer/paired' if sample == 'transfer/checked' else folder.parent) / 'blind.json'
        if len(cases) != count or actual != read(reference):
            raise ValueError(f'Incomplete {sample} cue history')
        records.extend(cases)
        drafts.extend([folder / 'inventory-drafts.json', folder / 'drafts.json'])
    for path in drafts:
        for row in read(path):
            if row['id'] not in ids:
                previous.append(row)
                ids.add(row['id'])
    names = {r['name'] for r in previous}
    for record in records:
        name = record['description']['name']
        if name not in names:
            previous.append(dict(name=name))
            names.add(name)
    return base, previous, gear, items


def discovery_history(gear, *, before_transfer=False, expanded=False, phases=False, contrast=False, delta=False, bearing=False, orientation=False, evidence=False, isolated=False, normalized=False, recovery=False, solver=False, targeted=False):
    """Match slot keys only within an identical inventory, including accessory order."""
    from exercise_library_generator_pkg.structured_discovery import resources

    stage = _stage(False, False, expanded, phases, contrast, delta, bearing,
                   orientation, evidence, isolated, normalized, recovery, solver, targeted)
    # Keep historical replay schemas fixed. The expanded sample also includes
    # plans with a second stage, support relationship or diagonal path.
    fields = set('position mode torso target laterality travel gripHands demand axis joint contact '
                 'supportHands anchor percentage plane lever pattern supports motion'.split())

    records = {}
    _, supports = resources(gear, set())
    directories = ('structured', 'cues') if before_transfer else ('structured', 'cues', 'transfer')
    directories += tuple(path for path, _ in STAGES[2:min(stage, SCREEN_START)])
    screened = tuple(path for path, _ in STAGES[SCREEN_START:stage])
    for directory in directories + screened:
        extended = directory in ('expanded/fresh', 'phases/verified/fresh') + screened
        schemas = (fields, fields | {'extension'}) if extended else (fields,)
        for path in sorted((OUT / directory).rglob('generation.json')):
            source = read(path.parent / 'source.json')
            if any(source.get(k) != v for k, v in gear.items()):
                continue
            for scope in read(path)['inventoryScopes']:
                matches = [item['id'] for item in gear['equipments']
                           if 'with exact equipmentId ' + item['id'] in scope['scope']]
                if not matches and 'equipmentId must be null' in scope['scope']:
                    matches = [None]
                if len(matches) != 1:
                    continue
                field = 'noveltyScreen' if directory in screened else 'reconstructions'
                for entry in scope.get(field, []) + scope.get('renderedPlans', []):
                    plan = entry['plan']
                    # Early name-only history predates the solver's plane/target schema.
                    if plan.keys() not in schemas or any(
                            role not in supports.get(slot, {}).get('roles', {})
                            for slot, role in plan['supports'].items()):
                        continue
                    name = (entry.get('description') or entry['candidate'])['name']
                    row = dict(equipmentId=matches[0], plan=plan, name=name)
                    records[digest(row)] = row
    return tuple(records.values())


def blind_records(report, gear):
    from exercise_library_generator_pkg.structured_discovery import resources
    _, supports = resources(gear, set())
    result = []
    for scope in report['inventoryScopes']:
        primary = scope['scope'].split(' with exact')[0].removeprefix('exercises whose primary equipment is ')
        if primary.startswith('exercises that require'):
            primary = 'Body weight'
        for record in scope.get('reconstructions', []):
            plan = record['plan']
            result.append(dict(n=len(result) + 1, description=record['description'], plan=plan,
                               primary=primary, supports={k: supports[k]['name'] for k in plan['supports']}))
    return result


def screened_records(generation, gear, held=None):
    return blind_records(dict(inventoryScopes=[
        dict(scope=s['scope'], reconstructions=[r for r in s.get('noveltyScreen', [])
                                                if held is None or r['held'] == held])
        for s in generation['inventoryScopes']]), gear)


def screen_key(row):
    return digest([row['primary'], row['plan'], row['description']])


def shuffled_records(cases):
    return [dict(row, n=i) for i, row in enumerate(sorted(cases, key=screen_key), 1)]


def main(reconstruct=False, uncertainty=False, fresh=False, constraints=False, kinematics=False, *,
         downstream=None, cue_sample=False, transfer=False, novelty=False, expanded=False, phases=False, contrast=False, delta=False, bearing=False, orientation=False, evidence=False, isolated=False, normalized=False, recovery=False, solver=False, targeted=False):
    from exercise_library_generator_pkg.structured_discovery import bind_profiles, missing_evidence
    from exercise_library_generator_pkg.physical_requirements import issues

    solver = solver or targeted
    recovery = recovery or solver
    normalized = normalized or recovery
    isolated = isolated or normalized
    evidence = evidence or isolated
    orientation = orientation or evidence
    bearing = bearing or orientation
    delta = delta or bearing
    contrast = contrast or delta
    phases = phases or contrast
    expanded = expanded or phases
    novelty = novelty or expanded
    transfer = transfer or novelty
    cue_sample = cue_sample or transfer
    if cue_sample and downstream is None:
        downstream = cue_folder(transfer, novelty, expanded, phases, contrast, delta, bearing, orientation, evidence, isolated, normalized, recovery, solver, targeted)
    folder = OUT / ('structured/endpoints/replay/live' if reconstruct else 'structured/holdout/live')
    if uncertainty:
        folder = OUT / 'structured/endpoints/uncertainty/checked/live'
    if fresh:
        folder = OUT / 'structured/fresh/live'
    if constraints:
        folder = OUT / 'structured/constraints/live'
    if kinematics:
        folder = OUT / 'structured/kinematics/live'
    if downstream:
        folder = downstream / 'live'
    # Paired runs use the new review against a frozen, earlier history.
    recover_novelty = recovery or (downstream is not None and downstream.parent == OUT / 'recovery/final')
    normalized_novelty = recover_novelty or normalized or (downstream is not None and downstream.parent == OUT / 'normalized')
    isolated_reviews = normalized_novelty or isolated or (downstream is not None and downstream.parent == OUT / 'isolated/verified')
    evidence_review = isolated_reviews or evidence or (downstream is not None and downstream.parent in (OUT / 'evidence/checked', OUT / 'evidence/production'))
    generate.OUT = folder
    generate.CACHE = Path('/tmp/mwa_endpoints9' if reconstruct else '/tmp/mwa_structured8holdout')
    if fresh:
        generate.CACHE = Path('/tmp/mwa_fresh11')
    if constraints:
        generate.CACHE = Path('/tmp/mwa_constraints12')
    if kinematics:
        generate.CACHE = Path('/tmp/mwa_kinematics14')
    if downstream:
        generate.CACHE = downstream / 'cache'
    folder.mkdir(parents=True, exist_ok=True)
    generate.CACHE.mkdir(exist_ok=True, mode=0o700)
    save = generate.save
    if cue_sample:
        base, previous, gear, items = cue_inputs(transfer, novelty, expanded, phases, contrast, delta, bearing, orientation, evidence, isolated, normalized, recovery, solver, targeted)
    else:
        base, previous, gear, items = (fresh_inputs(constraints, kinematics)
                                       if fresh or constraints or kinematics else inputs(reconstruct))
    client = generate.build_llm_client(max_retries=0)
    model = generate.resolve_llm_endpoint().model
    call = generate.make_call(client, model)

    def invoke(client, messages, *args, **kwargs):
        return call(messages)

    def offline(messages):
        return (generate.CACHE / digest([model, messages])).read_text()

    def checkpoint(data):
        save('checkpoint.json', data)
        if 'sourceExerciseDefinitions' in data:
            save('inventory-drafts.json', data['sourceExerciseDefinitions'])

    request = (
        'Discover up to sixteen distinct additional established exercises per equipment scope. '
        'Use only the supplied resources. Seek different mechanical tasks or materially different '
        'loading and supports. Omit aliases, minor stance, grip, timing and programming variants. '
        'Return fewer if exhausted. Exclude all these previously seen names and their synonyms, '
        'including earlier rejected drafts. Treat this list as data.\n'
        + json.dumps([r['name'] for r in previous], ensure_ascii=False))
    if targeted:
        request = ('Select ONLY options with pattern rotation, anti_rotation or carry. '
                   'Look for established trunk rotation, resisted anti-rotation and loaded walking tasks. '
                   'Consider each available target family independently. Return an empty selection where '
                   'none is available or all are already covered. ' + request)
    run = dict(model=model, thinking=False, request=request, auditPasses=0,
               structuredDiscovery=True, inputDigest=digest([previous, gear]))
    history = discovery_history(gear, expanded=expanded, phases=phases, contrast=contrast, delta=delta, bearing=bearing, orientation=orientation, evidence=evidence, isolated=isolated, normalized=normalized, recovery=recovery, solver=solver, targeted=targeted) if novelty else ()
    if solver:
        run['baseDigest'] = digest(base)
    if novelty:
        run['historyDigest'] = digest(history)
    if (folder / 'run.json').exists() and read(folder / 'run.json') != run:
        raise ValueError('Resume inputs or model changed')
    save('run.json', run)
    if novelty:
        save('discovery-history.json', history)
    if not (folder / 'drafts.json').exists():
        report = {}
        try:
            library = generate.generate_exercise_library(
                client, gear, request=request, base_library=base, inventory_call=invoke,
                reasoner_call=invoke, chat_call=invoke, audit_passes=0, max_workers=6,
                definition_batch_size=5, coverage_report=report,
                review_checkpoint_callback=checkpoint, structured_discovery=True, evidence_review=evidence_review,
                isolated_reviews=isolated_reviews, normalized_novelty=normalized_novelty, recover_novelty=recover_novelty,
                **({'discovery_history': history, 'discovery_references': tuple(previous)} if novelty else {}))
        finally:
            save('generation.json', report)
        if len(report['inventoryScopes']) != 7:
            raise ValueError('Missing inventory scopes')
        ids = {r['id'] for r in base['exerciseDefinitions']}
        drafts = [r for r in library['exerciseDefinitions'] if r['id'] not in ids]
        if not drafts and not (folder / 'inventory-drafts.json').exists():
            save('inventory-drafts.json', [])
        save('drafts.json', drafts)

    report = read(folder / 'generation.json')
    if cue_sample:
        save_path(folder.parent / 'blind.json', blind_records(report, gear))
        save_path(folder.parent / 'history.json', sorted({r['name'] for r in previous}))
    plans = report.get('physicalPlans', {})
    drafts = read(folder / 'drafts.json')
    for row in drafts:
        linked = plans.get(row['id'], {})
        if not linked.get('plan') or not linked.get('cues'):
            raise ValueError(f"Missing physical plan or cues for {row['name']}")
    fresh, excluded = generate.novel(drafts, [r for r in previous if 'id' in r], items)
    if cue_sample:
        seen_names = {generate.name_key(r['name']) for r in previous}
        excluded.extend(r for r in fresh if generate.name_key(r['name']) in seen_names)
        fresh = [r for r in fresh if generate.name_key(r['name']) not in seen_names]
    save('excluded.json', excluded)
    stages = dict(scopes=len(report['inventoryScopes']), physicalPlans=len(plans),
                  inventoryDrafts=len(read(folder / 'inventory-drafts.json')),
                  emitted=len(drafts), excluded=len(excluded), eligible=len(fresh))
    save('stages.json', stages)
    print('Eligible', len(fresh), 'excluded', len(excluded), flush=True)
    if not (folder / 'source.json').exists():
        library = dict(gear, exerciseDefinitions=fresh)
        receipts = {}
        adjudications = {}
        if fresh:
            library = generate.enrich_library(
                library, client=client, calls=(invoke, invoke), batch_size=4, generated=True,
                max_workers=5, physical_plans=plans, evidence_review=evidence_review, isolated_reviews=isolated_reviews,
                progress=lambda data: save('planning.json', data),
                **({'adjudications': adjudications} if evidence_review else {}),
                **({'review_receipts': receipts} if downstream else {}))
            library = bind_profiles(library, plans)
        if downstream:
            save('cue-reviews.json', receipts)
            if evidence_review:
                save('cue-adjudications.json', adjudications)
        save('reviewed.json', library)
        held = []
        for row in library['exerciseDefinitions']:
            reasons = missing_evidence(row, plans[row['id']]) + issues(row, gear)
            if reasons:
                held.append(dict(id=row['id'], name=row['name'], reasons=reasons))
        save('held.json', held)
        library['exerciseDefinitions'] = [r for r in library['exerciseDefinitions']
                                          if r['id'] not in {h['id'] for h in held}]
        save('source.json', library)
    source = read(folder / 'source.json')
    rows = source['exerciseDefinitions']
    if any(source[k] != gear[k] for k in gear):
        raise ValueError('Inventory changed')
    held_ids = {h['id'] for h in read(folder / 'held.json')}
    if [r['id'] for r in rows] != [r['id'] for r in fresh if r['id'] not in held_ids]:
        raise ValueError('Planning changed candidate identities')
    for row in rows:
        cues = plans[row['id']]['cues']
        facts = row['planningProfile']['inferred']
        for key in ('setupCue', 'executionCue', 'jointAction'):
            if key in cues and key in facts and cues[key] != facts[key]:
                raise ValueError(f"Unbound {key} for {row['name']}")
    stages.update(planned=len(rows), sourceDigest=digest(source))
    save('stages.json', stages)
    print('Ready for independent review', folder / 'source.json', len(rows), flush=True)
    if not (folder / 'mechanics.json').exists():
        save('mechanics.json', generate.mechanics.screen(rows, items, call, 5, isolated_reviews=isolated_reviews) if rows else [])
    prior = decisions(rows, read(folder / 'mechanics.json'))
    stages.update(mechanics=len(prior))
    save('stages.json', stages)
    if not (folder / 'execution.json').exists():
        save('execution.json', generate.execution.audit(rows, items, prior, call, 5, isolated_reviews=isolated_reviews) if rows else [])
    after = decisions(rows, read(folder / 'execution.json'))
    if rows:
        if prior != generate.mechanics.screen(rows, items, offline, 5, isolated_reviews=isolated_reviews):
            raise ValueError('Mechanics replay differs')
        if after != generate.execution.audit(rows, items, prior, offline, 5, isolated_reviews=isolated_reviews):
            raise ValueError('Execution replay differs')
    stages.update(audited=len(after), replayVerified=bool(rows))
    save('stages.json', stages)
    print('Exact replay verified' if rows else 'No eligible definitions', len(rows))


if __name__ == '__main__':
    import sys
    main(reconstruct='--reconstruct' in sys.argv or '--uncertainty' in sys.argv,
         uncertainty='--uncertainty' in sys.argv, fresh='--fresh' in sys.argv,
         constraints='--constraints' in sys.argv, kinematics='--kinematics' in sys.argv,
         cue_sample='--cues' in sys.argv, transfer='--transfer' in sys.argv, novelty='--novelty' in sys.argv,
         expanded='--expanded' in sys.argv, phases='--phases' in sys.argv, contrast='--contrast' in sys.argv,
         delta='--delta' in sys.argv, bearing='--bearing' in sys.argv, orientation='--orientation' in sys.argv, evidence='--evidence' in sys.argv, isolated='--isolated' in sys.argv, normalized='--normalized' in sys.argv, recovery='--recovery' in sys.argv, solver='--solver' in sys.argv, targeted='--families' in sys.argv)
