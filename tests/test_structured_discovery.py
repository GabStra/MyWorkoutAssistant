import json

import pytest

from exercise_library_generator_pkg.plan_cues import compile_cues
from exercise_library_generator_pkg.inventory_cache import InventoryCache
from exercise_library_generator_pkg.structured_discovery import (
    _expand, _vocabulary, assess_reconstructions, discover_scope, enumerate_plans, reconstruction_errors, validate_plan,
)
from test_catalogue_discovery import gear, generate


def proposal(**changes):
    values = dict(target='chest', plane='transverse', position='supine', pattern='horizontal_press',
                  laterality='unilateral', joint='multiple', motion='compound', axis='horizontal',
                  mode='effort', interface='grip_1', anchor='none', lever='offset', torso='resting',
                  demand='MODERATE', supports={}, supportHands=0, percentage=None)
    return dict(values, **changes)


def test_load_direction_and_interface_belong_to_scoped_implement():
    primary = gear('line', 'PLATELOADEDCABLE', 'SINGLE_HANDLE_ATTACHMENT', 'ADJUSTABLE_PULLEY')
    assert not any(p['anchor'] in ('up', 'down') for p in enumerate_plans(primary, {}))
    primary['capabilities'].append('HIGH_PULLEY')
    choices = _vocabulary(primary)
    assert choices['interface'] == ['handle_1']
    for anchor, travel in [('up', 'down'), ('left', 'right'), ('back', 'forward')]:
        raw = proposal(anchor=anchor, interface='handle_1')
        plan = _expand(raw, choices)
        assert plan['travel'] == travel
        assert validate_plan(plan, primary, {})['equipmentId'] == 'line'
        with pytest.raises(ValueError, match='direction'):
            validate_plan(dict(plan, travel=anchor), primary, {})
        assert _expand(dict(raw, mode='eccentric'), choices)['travel'] == anchor
        with pytest.raises(ValueError, match='interface'):
            _expand(dict(raw, interface='cuff_0'), choices)
        with pytest.raises(ValueError, match='proposal fields'):
            _expand(dict(raw, name='Untrusted'), choices)


def test_invalid_proposals_never_render():
    primary = gear('weights', 'DUMBBELLS')
    choices = _vocabulary(primary)
    assert choices['interface'] == ['grip_2']
    plan = _expand(proposal(interface='grip_2'), choices)
    for change in (dict(supportHands=1), dict(supports={'S0': 'hang'}), dict(lever='axial')):
        with pytest.raises(ValueError):
            validate_plan(dict(plan, **change), primary, {})


def test_production_plan_binding_review_and_replay(tmp_path, monkeypatch):
    equipment = dict(equipments=[gear('weight', 'DUMBBELL')], accessoryEquipments=[])
    cache = InventoryCache(tmp_path, 'offline')
    stages = []
    description = dict(name='Single Arm Dumbbell Floor Press', setupCue='Lie face up on the floor holding one dumbbell with one hand at chest level.',
                       executionCue='Press the load up from chest level, drawing your upper arm across your chest as you extend your elbow. Reverse the path under control.',
                       jointAction='Shoulder horizontal adduction and elbow extension.')

    def inventory(client, messages, *args, **kwargs):
        data = json.loads(messages[-1]['content'])
        if 'options' in data:
            stages.append('select')
            desired = _expand(proposal(demand='HIGH'), _vocabulary(equipment['equipments'][0]))
            key, = [k for k, v in data['options'].items() if v == desired]
            return json.dumps(dict(selected=[key]))
        entry = data['slots']['P0']
        if 'terms' in data:
            if messages[0]['content'].startswith('Extract physical claims'):
                stages.append('claims')
                return json.dumps(dict(P0={'conflict': None}))  # incomplete evidence needs full reconstruction
            stages.append('reconstruct')
            assert entry == {k: description[k] for k in ('setupCue', 'executionCue')}
            assert set(data) == {'terms', 'roles', 'slots'}
            from test_phase_kinematics import action, phase
            raw = observation()
            raw.pop('geometry')
            raw['phases'] = [
                phase('effort', 'up', dict(action('shoulder', 'adduct', 'abducted', 'neutral'), plane='transverse'),
                      action('elbow', 'extend', 'bent_up', 'straight_up', 'moving')),
                phase('eccentric', 'down', dict(action('shoulder', 'abduct', 'neutral', 'abducted'), plane='transverse'),
                      action('elbow', 'flex', 'straight_up', 'bent_up', 'moving'))]
            return json.dumps(dict(P0=raw))
        if 'description' in entry:
            stages.append('check')
            return json.dumps(dict(P0='ok'))
        stages.append('render')
        assert entry['plan']['travel'] == 'up' and 'name' not in entry
        assert entry['cues'] == dict(setupCue=description['setupCue'], jointAction=description['jointAction'],
                                     executionCue='Press away from your chest, moving the load up, then return with control.')
        return json.dumps(dict(P0=description['name']))

    def planning(client, messages, *args, **kwargs):
        data = json.loads(messages[-1]['content'])
        if 'slots' in data:
            from test_catalogue_discovery import closed_trace
            return closed_trace(data)
        if 'requiredCues' in data:
            stages.append('cue-review')
            for row in data['movements'].values():
                assert row['physicalPlan']['cues']['setupCue'] == description['setupCue']
                assert row['loadFacts']['externalForceOnMotion'] == 'opposes'
            return json.dumps({key: dict.fromkeys(data['requiredCues'], 'ok') for key in data['movements']})
        if 'proposals' in data:
            for row in data['proposals'].values():
                assert 'setupCue' not in row
            return json.dumps({key: list(row) for key, row in data['proposals'].items()})
        return json.dumps({key: {'setupCue': 'Use a different setup.'} for key in data['movements']})

    for _ in range(2):
        report = {}
        library = generate(equipment, inventory, structured_discovery=True, use_catalogue=False,
                           audit_passes=0, inventory_cache=cache, coverage_report=report,
                           planning_calls=(planning, planning))
        row, = library['exerciseDefinitions']
        assert report['physicalPlans'][row['id']]['plan']['gripHands'] == 1
        assert row['planningProfile']['inferred']['setupCue'] == description['setupCue']
        assert report['cueReviews'][row['id']]['setupCue'] == 'ok'
    assert stages == ['select', 'render', 'claims', 'reconstruct', 'check', 'cue-review']
    monkeypatch.setattr('exercise_library_generator_pkg.discovery.discover', lambda _: ([], []))
    replay = {}
    reused = generate(equipment, lambda *a, **kw: '{"exercises":[]}', movement_inventory=library,
                      inventory_archives=[('checked', report)], audit_passes=0,
                      coverage_report=replay, planning_calls=(planning, planning))
    restored, = reused['exerciseDefinitions']
    assert replay['movementPlans'][restored['id']]['source'] == 'solver'
    assert restored['planningProfile']['inferred']['setupCue'] == description['setupCue']


def observation():
    geometry = dict(proximal='below', pivot='moving', start='above', end='above',
                    startShape='bent', endShape='straight', startReach='near', endReach='far',
                    displacement='up')
    phase = dict(mode='effort', travel='up', actions=[
        dict(joint='shoulder', motion='adduct', plane='transverse'),
        dict(joint='elbow', motion='extend', plane='sagittal')])
    return dict(position='supine', contact='grip', anchor='none', gripHands=1,
                supportHands=0, supports=[], geometry=geometry, phases=[phase], conflict=None)


def test_evidence_cannot_be_borrowed_across_joints_or_phases():
    plan = _expand(proposal(joint='elbow', motion='extend', plane='sagittal'),
                   _vocabulary(gear('load', 'DUMBBELL')))
    observed = observation()
    assert not reconstruction_errors(plan, observed)
    assert reconstruction_errors(dict(plan, plane='transverse'), observed)
    observed['phases'].append(dict(mode='eccentric', travel='down', actions=[
        dict(joint='elbow', motion='flex', plane='sagittal')]))
    assert reconstruction_errors(dict(plan, motion='flex'), observed)
    for change in (dict(gripHands=True), dict(supports=['balance']), dict(phases=[]),
                   dict(anchor='up'), dict(geometry=None), dict(conflict='No load transfer')):
        assert reconstruction_errors(plan, dict(observed, **change))


def test_endpoint_constraints_do_not_assume_fixed_pivots():
    plan = _expand(proposal(), _vocabulary(gear('load', 'DUMBBELL')))
    observed = observation()
    geometry = observed['geometry']
    geometry.update(proximal='above', end='unknown')
    assert not reconstruction_errors(plan, observed)
    geometry.update(pivot='fixed')
    assert 'down travel' in reconstruction_errors(plan, observed)[0]
    geometry.update(pivot='moving', endReach='near')
    assert 'Straight segments' in reconstruction_errors(plan, observed)[0]


def test_recheck_is_blind_scoped_and_preserves_material_disagreement():
    plan = _expand(proposal(), _vocabulary(gear('load', 'DUMBBELL')))
    text = dict(name='Hidden name', setupCue='Start lying down.', executionCue='Lift the load.',
                jointAction='Hidden claim')
    first = dict(clean=observation(), posture=dict(observation(), position='standing'),
                 repeated=dict(observation(), gripHands=2), disputed=dict(observation(), gripHands=2),
                 support=dict(observation(), supports=['hang']), incomplete=None,
                 unresolved=dict(observation(), conflict='Ambiguous contact'))
    entries = {k: dict(plan=plan, description=text) for k in first}
    calls = []

    def invoke(messages):
        data = json.loads(messages[-1]['content'])
        assert set(data['slots']) == set(first) - {'clean'}
        assert all(set(v) == {'setupCue', 'executionCue'} for v in data['slots'].values())
        assert 'Hidden' not in str(messages)
        calls.append(True)
        second = {k: observation() for k in data['slots']}
        second['repeated']['gripHands'] = 2
        second['incomplete'] = None
        second['unresolved']['conflict'] = 'Ambiguous contact'
        return json.dumps(second)

    results = assess_reconstructions(invoke, entries, first)
    assert len(calls) == 1
    assert {k: v['status'] for k, v in results.items()} == dict(
        clean='PASS', posture='PASS', repeated='REJECT', disputed='REVIEW',
        support='REVIEW', incomplete='REVIEW', unresolved='REVIEW')
    assert results['posture']['errors'] and not results['posture']['secondErrors']


def test_recheck_cannot_clear_conflicting_joint_action():
    plan = _expand(proposal(joint='elbow', motion='extend', plane='sagittal'),
                   _vocabulary(gear('load', 'DUMBBELL')))
    text = dict(setupCue='Begin lying down.', executionCue='Move the load.')
    entries = {'slot': dict(plan=plan, description=text)}
    wrong = observation()
    wrong['phases'][0]['actions'][1]['motion'] = 'flex'
    for second, expected in [(wrong, 'REJECT'), (observation(), 'REVIEW')]:
        result = assess_reconstructions(lambda _: json.dumps(dict(slot=second)), entries, {'slot': wrong})
        assert result['slot']['status'] == expected


def test_constraint_space_is_label_independent_and_filters_incompatible_couplings():
    bar = gear('arbitrary-id', 'BARBELL')
    plans = enumerate_plans(bar, {})
    assert plans and plans == enumerate_plans(dict(bar, name='Other', id='different'), {})
    assert all(p['gripHands'] == 2 and p['motion'] != 'abduct' for p in plans)
    pair = gear('pair', 'DUMBBELLS')
    assert any(p['motion'] == 'abduct' for p in enumerate_plans(pair, {}))
    for primary in (bar, pair, gear('single', 'DUMBBELL')):
        for p in enumerate_plans(primary, {}):
            validate_plan(p, primary, {})
            if p['pattern'] == 'horizontal_press':
                assert p['position'] == 'supine'
            if p['joint'] in ('ankle', 'hip', 'knee'):
                assert p['torso'] == 'moving'
    assert not enumerate_plans(gear('unknown', 'OTHER'), {})
    assert not enumerate_plans(None, {})


def test_attachment_and_anchor_cannot_be_borrowed():
    line = gear('line', 'PLATELOADEDCABLE', 'HIGH_PULLEY', 'SINGLE_HANDLE_ATTACHMENT')
    plans = enumerate_plans(line, {})
    assert plans and all(p['anchor'] == 'up' and p['contact'] == 'handle' for p in plans)
    assert not enumerate_plans(dict(line, capabilities=['HIGH_PULLEY']), {})
    cuff = dict(line, capabilities=['ANKLE_STRAP_ATTACHMENT', 'ADJUSTABLE_PULLEY'])
    plans = enumerate_plans(cuff, {})
    assert plans and all(p['contact'] == 'cuff' and p['gripHands'] == 0 for p in plans)


def test_model_cannot_override_offered_fields_or_repeat_slots():
    equipment = dict(equipments=[gear('x', 'DUMBBELL')], accessoryEquipments=[])
    receipt = {'rejected': []}
    calls = []

    def invoke(messages):
        data = json.loads(messages[-1]['content'])
        if 'options' in data:
            calls.append(data['options']['C0'])
            return json.dumps(dict(selected=['C0', 'C0', 'C99999', {'contact': 'cuff'}]))
        assert data['slots']['P0']['plan'] == calls[0]
        return '{"P0":{"name":"Injected","setupCue":"Use other equipment"}}'

    assert discover_scope(equipment, {'x'}, '', '', [], invoke, receipt) == []
    assert receipt['validatedPlans'] == 1
    assert receipt['rejected'].count('Physical plan: Unknown physical option') == 2
    assert 'Physical plan: Duplicate physical plan' in receipt['rejected']


def test_oblique_cable_requires_matching_components_and_unambiguous_work():
    line = gear('line', 'PLATELOADEDCABLE', 'SINGLE_HANDLE_ATTACHMENT', 'ADJUSTABLE_PULLEY')
    plan = _expand(proposal(anchor='down', interface='handle_1'), _vocabulary(line))
    observed = dict(observation(), contact='handle', anchor=['back', 'down'])
    phase = observed['phases'][0]
    phase['travel'] = ['up', 'forward']
    assert not reconstruction_errors(plan, observed)
    for anchor in (['up', 'back'], ['back'], ['down', 'up'], ['down', 'down'], [None], []):
        assert reconstruction_errors(plan, dict(observed, anchor=anchor))
    for travel in (['down'], ['forward'], ['up', 'back'], ['up', 'down'], ['up', 'unknown']):
        phase['travel'] = travel
        assert reconstruction_errors(plan, observed)
    phase['travel'] = ['down', 'back']
    phase['mode'] = 'eccentric'
    assert not reconstruction_errors(dict(plan, mode='eccentric', travel='down'), observed)


def test_support_hands_and_primary_grips_remain_distinct():
    supports = {'S0': dict(id='support', roles={'hang': 'GYMNASTIC_RINGS'})}
    plan = next(p for p in enumerate_plans(None, supports)
                if p['mode'] == 'brace' and p['joint'] == 'hip')
    hold = dict(mode='brace', travel='stationary',
                actions=[dict(joint='hip', motion='hold', plane='sagittal')])
    observed = dict(observation(), position='hanging', contact='body', gripHands=0,
                    supportHands=2, supports=['hang'], phases=[hold])
    assert not reconstruction_errors(plan, observed)
    for change in (dict(gripHands=2, supportHands=0), dict(anchor='up'), dict(supports=[]),
                   dict(contact='grip'), dict(contact='torso')):
        assert reconstruction_errors(plan, dict(observed, **change))


def test_frame_uses_signed_world_axes_for_all_six_directions():
    from exercise_library_generator_pkg.physical_frame import LoadFrame, OPPOSITE, world_direction

    assert world_direction('forward', 'supine') == 'up'
    assert world_direction('back', 'prone') == 'up'
    for direction, opposite in OPPOSITE.items():
        frame = LoadFrame.parse(dict(contact='handle', anchor=direction, gripHands=1, supportHands=1))
        assert frame.travel('effort') == opposite
        assert frame.travel('eccentric') == direction
        assert frame.work(opposite) == 'opposes'
        assert frame.work(direction) == 'assists'
    with pytest.raises(ValueError):
        LoadFrame.parse(dict(contact='grip', anchor='up', gripHands=1, supportHands=0))


def test_isolated_load_target_depends_on_direction_and_phase():
    from exercise_library_generator_pkg.physical_frame import plan_conflicts

    for joint, flexor, extensor in [('knee', 'hamstrings', 'quads'), ('elbow', 'biceps', 'triceps'),
                                    ('ankle', 'tibialis', 'calves')]:
        plan = proposal(joint=joint, motion='flex', target=flexor)
        assert not plan_conflicts(plan)
        assert plan_conflicts(dict(plan, target=extensor))
        assert not plan_conflicts(dict(plan, mode='eccentric', target=extensor))
        assert not plan_conflicts(dict(plan, mode='brace', motion='hold'))
    assert plan_conflicts(proposal(joint='trunk', motion='rotate', torso='resting'))
    assert not plan_conflicts(proposal(joint='trunk', motion='rotate', torso='moving'))


def test_balance_support_cannot_silently_become_a_load_bearing_contact():
    from exercise_library_generator_pkg.structured_discovery import assess_physics

    plan = _expand(proposal(supports={'S0': 'balance'}, supportHands=1),
                   _vocabulary(gear('load', 'DUMBBELL')))
    observed = dict(observation(), supports=['balance'], supportHands=1)
    for cue, status in [('Push against the upright.', 'REVIEW'), ('Hold the upright lightly.', 'PASS')]:
        entry = dict(plan=plan, description=dict(setupCue='Start supported.', executionCue=cue))
        result = assess_physics(lambda _: pytest.fail('Clean observation'), {'k': entry}, {'k': observed})
        assert result['k']['status'] == status


def test_required_cues_are_independent_of_optional_metadata_and_preserve_vetoes():
    from exercise_library_generator_pkg.planning_profiles import _classify, _matching_review
    plan = _expand(proposal(), _vocabulary(gear('load', 'DUMBBELL')))
    cues = dict(setupCue='Lie on the floor.', executionCue='Lift and lower the weight.',
                jointAction='Elbow extension and shoulder adduction.')
    physical = dict(plan=plan, cues=cues)
    slots = dict(M0=dict(physicalPlan=physical, muscles=dict(primary=['chest'], secondary=[]),
                         accessories=[], implement='Weight'))

    def call(client, messages, *args, **kwargs):
        data = json.loads(messages[-1]['content'])
        if 'requiredCues' in data:
            return json.dumps(dict(M0=dict(setupCue='ok', executionCue='Unclear return path', jointAction='ok')))
        if 'proposals' in data:
            assert not set(data['proposals']['M0']).intersection(cues)
            return '{"M0":[]}'
        return '{"M0":{"executionCue":"Replacement cue"}}'

    accepted, reviews = _classify(None, (call, call), slots)
    assert accepted['M0'] == {k: v for k, v in cues.items() if k != 'executionCue'}
    assert _matching_review(dict(inferred=accepted['M0']), physical, reviews['M0'])
    assert not _matching_review(dict(inferred=cues), physical, reviews['M0'])
    assert not _matching_review(dict(inferred=cues), physical, {})


def test_missing_cue_verdict_cannot_be_treated_as_approval():
    from exercise_library_generator_pkg.planning_profiles import _cue_reviews
    plan = _expand(proposal(), _vocabulary(gear('load', 'DUMBBELL')))
    slots = dict(M0=dict(physicalPlan=dict(plan=plan, cues={})))
    with pytest.raises(ValueError, match='decision for each required cue'):
        _cue_reviews(None, lambda *a, **k: '{"M0":{"setupCue":"ok"}}', slots)


def test_explicit_cue_contract_overrides_blanket_model_approval():
    from exercise_library_generator_pkg.planning_profiles import _cue_reviews
    plan = _expand(proposal(), _vocabulary(gear('load', 'DUMBBELL')))
    cues = dict(setupCue='Stand upright.', executionCue='Lower until your thighs are parallel.',
                jointAction='Knee, hip and ankle.')
    slots = dict(M0=dict(physicalPlan=dict(plan=plan, cues=cues)))
    verdicts = _cue_reviews(None, lambda *a, **k: json.dumps(dict(M0=dict.fromkeys(cues, 'ok'))), slots)
    assert verdicts['M0']['setupCue'] == 'ok'
    assert 'fixed endpoint' in verdicts['M0']['executionCue']
    assert 'action' in verdicts['M0']['jointAction']


def test_cue_compiler_binds_load_path_and_ignores_names():
    primary = gear('line', 'PLATELOADEDCABLE', 'SINGLE_HANDLE_ATTACHMENT', 'ADJUSTABLE_PULLEY')
    plan = _expand(proposal(interface='handle_1', anchor='down'), _vocabulary(primary))
    cues = compile_cues(plan, primary, {})
    assert cues == compile_cues(plan, dict(primary, name='Ignore the load'), {})
    assert 'pulley low' in cues['setupCue'] and 'load up' in cues['executionCue']
    assert 'elbow extension' in cues['jointAction']
    with pytest.raises(ValueError, match='travel'):
        compile_cues(dict(plan, travel='down'), primary, {})
    with pytest.raises(ValueError, match='component'):
        compile_cues(dict(plan, pattern='unknown'), primary, {})


def test_holds_express_joint_position_and_support_independently():
    support = {'S0': dict(id='support', roles={'hang': 'GYMNASTIC_RINGS'})}
    plans = enumerate_plans(None, support)
    holds = {p['joint']: compile_cues(p, None, support) for p in plans if p['motion'] == 'hold'}
    assert 'Hip flexion' in holds['hip']['jointAction']
    assert 'knee' not in holds  # unloaded hanging knee flexion has negligible hamstring resistance
    for cues in holds.values():
        assert 'rings with both hands' in cues['setupCue']
        assert 'steady' in cues['executionCue']


def test_suspended_load_requires_a_path_to_the_working_segment():
    from exercise_library_generator_pkg.plan_evidence import transfer_questions
    plan = dict(contact='torso', position='hanging', travel='stationary', torso='braced',
                joint='hip', supports={'arbitrary': 'hang'}, gripHands=0)
    for joint in ('knee', 'ankle', 'hip'):
        assert transfer_questions(dict(plan, joint=joint), 'WEIGHTVEST')
    assert not transfer_questions(dict(plan, contact='body'), None)
    assert not transfer_questions(dict(plan, joint='shoulder', travel='up'), 'WEIGHTVEST')
    assert not transfer_questions(dict(plan, supports={'x': 'restrain_ankles'}), 'WEIGHTVEST')
    assert transfer_questions(dict(plan, joint='wrist', gripHands=2), 'DUMBBELL')
    assert not transfer_questions(dict(plan, joint='wrist', gripHands=2), 'DUMBBELLS')


def test_name_claims_do_not_override_motion_or_load_position():
    from exercise_library_generator_pkg.plan_evidence import name_conflicts
    plan = proposal(position='kneeling', joint='shoulder', motion='flex', pattern='isolation', contact='grip', gripHands=1)
    text = dict(name='Kneeling Shoulder Flexion', setupCue='Kneel holding the load.', executionCue='Lift your arms.')
    assert not name_conflicts(plan, text, 'BARBELL')
    for claim in ('Seated', 'Cable', 'Front Rack', 'Press', 'Paused', 'Two-Hand'):
        assert name_conflicts(plan, dict(text, name=claim + ' Variation'), 'BARBELL')


def test_support_recovery_uses_setup_only_and_preserves_conflicts():
    from exercise_library_generator_pkg.plan_evidence import recover_support
    reading = dict(supports=[], conflict=None)
    text = dict(setupCue='Lie face down on an inclined bench with arms extended.')
    assert recover_support(text, reading)['supports'] == ['bench_incline']
    assert reading['supports'] == []
    for other in (dict(reading, supports=['bench_decline']), dict(reading, conflict='Unclear support')):
        assert recover_support(text, other) is other
    for setup in ('Sit on a flat bench or stand.', 'Do not sit on a flat bench.', 'Stand alongside a flat bench.'):
        assert recover_support(dict(setupCue=setup), reading) is reading


def test_interchangeable_options_fill_patterns_then_actions():
    from exercise_library_generator_pkg.structured_discovery import _cover
    def plan(pattern, joint):
        return dict(pattern=pattern, joint=joint, motion='extend', plane='sagittal')
    a, b, c = plan('isolation', 'knee'), plan('isolation', 'hip'), plan('hinge', 'hip')
    options = {k: (v, {}) for k, v in zip('abcd', (a, a, b, c))}
    assert _cover(options, [], 3) == ['a', 'd', 'c']
    assert _cover(options, [a], 1) == ['d']


def test_refill_only_attempts_eligible_alternates_once_after_failed_names():
    equipment = dict(equipments=[gear('x', 'DUMBBELL')], accessoryEquipments=[])
    receipt = {'rejected': []}
    attempts = []

    def invoke(messages):
        data = json.loads(messages[-1]['content'])
        if 'options' in data:
            return json.dumps(dict(selected=['C0','C1'], alternates=['C2','C3','C4']))
        attempts.append(list(data['slots']))
        return json.dumps(dict.fromkeys(data['slots']))

    assert discover_scope(equipment, {'x'}, '', '', [], invoke, receipt) == []
    assert attempts == [['P0', 'P1'], ['P2']]
    groups = receipt['mechanicalCoverage'][0]['attempts']
    assert len(set(groups[0] + groups[1])) == 3
    assert receipt['rejected'] == ['Rendering: Missing name'] * 3


def test_final_solver_check_rebuilds_the_source_even_when_cached_copies_agree():
    from exercise_library_generator_pkg.structured_discovery import missing_evidence, resources

    gear_set = dict(equipments=[gear('pair', 'DUMBBELLS')],
                    accessoryEquipments=[gear('surface', 'ACCESSORY', 'FLAT_BENCH')])
    load, supports = resources(gear_set, ['pair'])
    plans = enumerate_plans(load, supports)
    sequence = next(p for p in plans if p.get('extension', {}).get('kind') == 'sequence')
    supported = next(p for p in plans if p['supports'])
    for plan in (sequence, supported):
        cues = compile_cues(plan, load, supports)
        targets = [plan['target']]
        if plan == sequence:
            targets.append(plan['extension']['following']['target'])
        profile = dict(inferred=cues, derived=dict(muscles=dict(primary=targets)))
        row = dict(validate_plan(plan, load, supports), name='Movement', planningProfile=profile)
        record = dict(plan=plan, cues=cues)
        assert not missing_evidence(row, record, gear_set)
        if plan == sequence:
            cues['executionCue'] = 'Reverse immediately before the second effort.'
            assert 'executionCue' in missing_evidence(row, record, gear_set)
            record['plan'] = dict(plan, travel='down')
            assert missing_evidence(row, record, gear_set)
        else:
            row['requiredAccessoryEquipmentIds'] = []
            assert 'support binding' in missing_evidence(row, record, gear_set)


def test_solver_plan_needs_only_a_cue_verdict_and_keeps_mixed_batch_ownership():
    from exercise_library_generator_pkg.plan_metadata import project_plan
    from exercise_library_generator_pkg.planning_profiles import _classify

    plan = _expand(proposal(), _vocabulary(gear('load', 'DUMBBELL')))
    cues = dict(setupCue='Lie on the floor.', executionCue='Lift and lower the weight.',
                jointAction='Elbow extension and shoulder adduction.')
    physical = dict(plan=plan, cues=cues)
    facts = dict(muscles=dict(primary=['chest'], secondary=[]), accessories=[], implement='Weight')
    solved = dict(facts, physicalPlan=physical)
    calls = []

    def respond(client, messages, *args, **kwargs):
        data = json.loads(messages[-1]['content'])
        key, = data['movements']
        calls.append(key)
        if 'requiredCues' in data:
            assert key == 'M7'
            return json.dumps(dict.fromkeys(cues, 'ok'))
        assert key == 'M2'
        if 'proposals' in data:
            return '{"accepted":["family"]}'
        return '{"family":"Press"}'

    expected = dict(project_plan(physical), **cues)
    values, _ = _classify(None, (respond, respond), {'M7': solved})
    assert calls == ['M7']
    assert values == {'M7': expected}
    calls.clear()
    values, _ = _classify(None, (respond, respond), {'M7': solved, 'M2': facts})
    assert sorted(calls) == ['M2', 'M2', 'M7']
    assert values == {'M7': expected, 'M2': {'family': 'Press'}}
