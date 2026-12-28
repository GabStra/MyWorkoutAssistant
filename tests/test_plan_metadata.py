import pytest

from exercise_library_generator_pkg.plan_metadata import project_plan
from exercise_library_generator_pkg.structured_discovery import enumerate_plans


@pytest.fixture(scope='module')
def plans():
    supports = {'B': dict(id='bench', roles=dict(bench_flat='FLAT_BENCH', bench_incline='INCLINE_BENCH')),
                'R': dict(id='rack', roles=dict(rack_start='RACKED_BAR_SUPPORT', balance='RACKED_BAR_SUPPORT')),
                'H': dict(id='bar', roles=dict(hang='PULL_UP_BAR'))}
    return [p for gear in (dict(id='db', type='DUMBBELL'), dict(id='bb', type='BARBELL'), None)
            for p in enumerate_plans(gear, supports)]


def test_horizontal_adduction_uses_anatomical_plane_and_ignores_text(plans):
    plan = next(p for p in plans if p['motion'] == 'adduct' and p['position'] == 'supine'
                and p['gripHands'] == 1 and 'bench_incline' in p['supports'].values())
    assert project_plan(dict(plan=plan, cues=dict(planes=['frontal'], setupCue='Stand'))) == dict(
        patterns=['isolation'], planes=['transverse'], focus=['chest'], laterality='unilateral',
        support='bench', bench='incline')


def test_mixed_sequence_preserves_stage_order_without_claiming_one_side(plans):
    plan = next(p for p in plans if p['pattern'] == 'squat' and p['laterality'] == 'bilateral'
                and p.get('extension', {}).get('following', {}).get('laterality') == 'unilateral')
    values = project_plan(dict(plan=plan))
    second = plan['extension']['following']
    assert values['patterns'] == ['squat', second['pattern']]
    assert values['focus'] == ['quads', second['target']]
    assert values['planes'] == ['sagittal']
    assert 'laterality' not in values


@pytest.mark.parametrize('role,support,preparation', [
    ('rack_start', 'unsupported', 'rack'),
    ('hang', 'suspended', 'hanging'),
    ('balance', 'standing_supported', None),
])
def test_preparation_and_working_support_are_distinct(plans, role, support, preparation):
    plan = next(p for p in plans if role in p['supports'].values())
    values = project_plan(dict(plan=plan))
    assert values['support'] == support
    assert values.get('preparation') == preparation
    assert 'bench' not in values


def _proposal(**changes):
    from exercise_library_generator_pkg.plan_metadata import choices, compile_intent
    gear = {'load': dict(type='DUMBBELL'), 'bench': dict(capabilities=['FLAT_BENCH'])}
    options = choices(dict(equipmentId='load', exerciseType='WEIGHT', requiredAccessoryEquipmentIds=['bench']),
                      gear, ['chest'])
    intent = dict(position='supine', bearing='bench_flat', laterality='unilateral', target='chest',
                  actions=[['shoulder', 'horizontal_adduction'], ['elbow', 'extension']],
                  prescription='repetitions', pattern='horizontal_press', contact='grip')
    intent.update(changes)
    return compile_intent(intent, options)


def test_typed_actions_own_planes_and_isolation():
    projected = _proposal()
    assert projected['planes'] == ['transverse', 'sagittal']
    assert projected['support'] == 'bench' and projected['bench'] == 'flat'
    assert 'horizontal adduction' in projected['jointAction']
    with pytest.raises(ValueError, match='Isolation'):
        _proposal(pattern='isolation')
    with pytest.raises(ValueError, match='pulling'):
        _proposal(pattern='row')
    with pytest.raises(ValueError, match='bearing'):
        _proposal(bearing='bench_incline')
    with pytest.raises(ValueError, match='contact'):
        _proposal(contact='rope')


def test_cyclic_prescription_is_not_a_joint_or_support():
    from exercise_library_generator_pkg.plan_metadata import choices, compile_intent, record_plans
    row = dict(id='x', equipmentId='device', exerciseType='COUNTDOWN', requiredAccessoryEquipmentIds=[])
    options = choices(row, {'device': dict(type='CARDIO_MACHINE')}, ['quads'])
    intent = dict(position='seated', bearing='none', laterality='alternating', target='quads',
                  actions=[['hip', 'extension'], ['knee', 'extension']], prescription='intervals',
                  effort='hard', cadence='fast', resistance='light', pattern='locomotion', contact='pedals')
    projected = compile_intent(intent, options)
    assert projected['support']=='machine' and 'executionCue' not in projected
    with pytest.raises(ValueError, match='multi-joint'):
        compile_intent(dict(intent, actions=[['hip', 'extension']]), options)
    row['planningProfile'] = dict(inferred=projected, movementPlan=intent)
    report = {}
    record_plans([row], {}, report)
    record = report['movementPlans']['x']
    assert record['prescription']['intent']=='intervals' and record['prescription']['effort']=='hard'
    assert not {'effort', 'contact', 'prescription'} & record['movement'].keys()
    assert record['equipment']['primary']=='device'
    assert 'movementPlan' not in row['planningProfile']


def test_repair_only_invalid_plan_and_do_not_restore_rejected_metadata():
    import json
    from exercise_library_generator_pkg.planning_profiles import _classify
    from exercise_library_generator_pkg.plan_metadata import choices
    options = choices(dict(equipmentId='db', exerciseType='WEIGHT'), {'db':dict(type='DUMBBELL')}, ['chest'])
    intent = dict(position='standing', bearing='none', laterality='unilateral', target='chest',
                  actions=[['elbow','extension']], pattern='isolation', contact='grip', prescription='repetitions')
    slots = {k:dict(planChoices=options, muscles=dict(primary=['chest'],secondary=[]),
                    accessories=[], implement='Load') for k in ('M0','M1')}
    batches=[]
    def propose(_, messages, *args, **kwargs):
        keys=list(json.loads(messages[-1]['content'])['movements'])
        batches.append(keys)
        return json.dumps({k:dict(movementPlan=dict(intent,contact='bar') if k=='M1' and len(keys)>1 else intent,
                                  planes=['frontal']) for k in keys})
    def review(_, messages, *args, **kwargs):
        data=json.loads(messages[-1]['content'])
        assert all(x['planes']==['sagittal'] for x in data['proposals'].values())
        return json.dumps(dict.fromkeys(slots,['jointAction']))
    values,_=_classify(None,(propose,review),slots)
    assert batches==[['M0','M1'],['M1']]
    assert all(v=={'jointAction':'Elbow extension'} for v in values.values())


def test_inventory_gate_requires_actual_load_and_correct_cable_interface():
    from exercise_library_generator_pkg.movement_contract import equipment_checks
    row=dict(requiredAccessoryEquipmentIds=['rack'], planningProfile=dict(
        inferred=dict(setupCue='Unrack the bar.', executionCue='Stand up.')))
    items={'rack':dict(type='ACCESSORY',capabilities=['RACKED_BAR_SUPPORT'])}
    assert any('linked implement' in r for r in equipment_checks(row,items))
    cable=dict(equipmentId='line',planningProfile=dict(inferred=dict(executionCue='Pull bar to upper chest.')))
    items['line']=dict(type='PLATELOADEDCABLE',capabilities=['ROPE_ATTACHMENT'])
    assert any('STRAIGHT_BAR_ATTACHMENT' in r for r in equipment_checks(cable,items))
    items['line']['capabilities'].append('STRAIGHT_BAR_ATTACHMENT')
    assert not equipment_checks(cable,items)


def test_static_hold_has_no_implied_plane_and_requires_resistance_or_stability():
    from exercise_library_generator_pkg.plan_metadata import choices, compile_intent
    options = choices(dict(exerciseType='COUNTDOWN'), {}, ['abs'])
    intent = dict(position='prone', bearing='floor', laterality='bilateral', target='abs',
                  actions=[['trunk', 'anti_extension']], prescription='hold', pattern='other', contact='body')
    assert 'planes' not in compile_intent(intent, options)
    with pytest.raises(ValueError, match='moving drivers'):
        compile_intent(dict(intent, actions=[['elbow', 'extension']]), options)


@pytest.mark.parametrize('position, role, pattern', [
    ('standing', 'floor', 'squat'), ('hinged', 'floor', 'hinge'),
    ('standing', 'suspend_feet', 'row'), ('inverted', 'hang', 'row'),
])
def test_load_start_and_suspended_limbs_are_not_standing_support(position, role, pattern):
    from exercise_library_generator_pkg.plan_metadata import choices, compile_intent
    gear = {'support': dict(capabilities=['GYMNASTIC_RINGS'])}
    options = choices(dict(exerciseType='BODY_WEIGHT', requiredAccessoryEquipmentIds=['support']), gear, ['back'])
    intent = dict(position=position, bearing=role, laterality='bilateral', target='back',
                  actions=[['hip', 'extension']], prescription='repetitions', pattern=pattern, contact='body')
    with pytest.raises(ValueError, match='Standing|horizontal body pull'):
        compile_intent(intent, options)


def test_protocol_identity_requires_all_effort_fields_and_separates_variants():
    from exercise_library_generator_pkg.plan_metadata import coalesce_protocols

    def cycle(key, tracking='COUNTUP', **extra):
        plan = dict(contact='pedals', position='seated', prescription='continuous',
                    cadence='fast', effort='hard', resistance='light')
        return dict(id=key, name=key, equipmentId='device', exerciseType=tracking,
                    requiredAccessoryEquipmentIds=[], planningProfile=dict(movementPlan=dict(plan, **extra)))

    report = {}
    rows = [cycle('a'), cycle('b', 'COUNTDOWN'), cycle('c', effort='easy'),
            cycle('d', position='standing'), cycle('e', effort='unspecified'), cycle('f', effort='unspecified')]
    assert list(coalesce_protocols(rows, report)) == rows[:1] + rows[2:]
    assert report['equivalentProtocols'] == [dict(retained='a', alternate='b', name='b', tracking='COUNTDOWN')]


def test_force_and_accessory_belong_to_the_correct_object():
    from exercise_library_generator_pkg.movement_contract import equipment_checks
    plan = dict(contact='torso', position='supine', bearing='bench_flat', pattern='horizontal_press')
    facts = dict(setupCue='Lie face up with a pad.', executionCue='Press forward.')
    row = dict(requiredAccessoryEquipmentIds=['surface'],
               planningProfile=dict(inferred=facts, movementPlan=plan))
    items = {'surface': dict(name='Bench', type='ACCESSORY', capabilities=['FLAT_BENCH'])}
    reasons = equipment_checks(row, items)
    assert any('torso' in reason for reason in reasons)
    assert any('separate pad' in reason for reason in reasons)
    plan['contact'] = 'grip'
    facts['setupCue'] = 'Lie face up without a pad.'
    assert not equipment_checks(row, items)
    facts['setupCue'] = 'Lie face up with a pad.'
    items['cushion'] = dict(name='Bar Pad', type='ACCESSORY', capabilities=[])
    row['requiredAccessoryEquipmentIds'].append('cushion')
    assert not equipment_checks(row, items)
