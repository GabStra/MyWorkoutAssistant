"""Focused regressions for generator streamlining, producer cues, and gate precision."""
import json

from exercise_library_generator_pkg import history, movement_identity, plan_cues, planning_profiles, publication


def test_hinged_row_and_retraction_use_hanging_arms_not_reaching_forward():
    primary = dict(id='db', name='Dumbbell Pair', type='DUMBBELLS', capabilities=[])
    row_plan = dict(
        pattern='row', joint='multiple', motion='compound', plane='sagittal',
        position='hinged', torso='fixed', mode='effort', travel='up',
        laterality='bilateral', contact='grip', anchor='none', gripHands=2, supportHands=0, supports={}, target='back',
    )
    cues = plan_cues.compile_cues(row_plan, primary, {}, orientation=False)
    assert 'arms hanging straight down' in cues['setupCue']
    assert 'reaching forward' not in cues['setupCue']


def test_unilateral_ankle_extension_uses_singular_heel_and_foot():
    primary = dict(id='db', name='Dumbbell', type='DUMBBELL', capabilities=[])
    calf_plan = dict(
        pattern='isolation', joint='ankle', motion='extend', plane='sagittal',
        position='standing', torso='moving', mode='effort', travel='up',
        laterality='unilateral', contact='grip', anchor='none', gripHands=1, supportHands=0, supports={}, target='calves',
    )
    cues = plan_cues.compile_cues(calf_plan, primary, {}, orientation=False)
    assert 'Raise your heel by pressing through the ball of your foot' in cues['executionCue']
    assert 'lower your heel with control.' in cues['executionCue']
    assert 'heels' not in cues['executionCue']


def test_planning_response_unwraps_echoed_movements_container():
    def echo_call(_client, _messages, *_args, **_kwargs):
        return json.dumps({'movements': {'M0': {'setupCue': 'Stand tall.'}}})

    out = planning_profiles._response(
        echo_call, None, 'Classify', {'movements': {'M0': {}}, 'requested': ['setupCue']}, {'M0': {}}
    )
    assert out == {'M0': {'setupCue': 'Stand tall.'}}


def test_role_overlap_checks_exact_tags_and_split_stance_laterality_is_compatible():
    row = dict(
        id='r1', name='Incline Lateral Raise', exerciseType='WEIGHT',
        muscleGroups=['FRONT_DELTOIDS'], secondaryMuscleGroups=['BACK_DELTOIDS'],
        planningProfile=dict(inferred=dict(
            laterality='unilateral', support='bench',
            setupCue='Sit on a bench with upper back supported and feet on the floor.',
            executionCue='Drive through the front foot.',
        )),
    )
    assert movement_identity.role_overlap(row) == set()
    evidence = dict(
        actions=[['hip', 'extension']], fixed=[], planes=['sagittal'],
        primary=['glutes'], stabilizers=[], confirmedBraces=[], contacts=[], strokes=[],
        stance='split', laterality='bilateral', support='floor',
    )
    assert movement_identity.discrepancies(row, {}, evidence) == {}


def test_history_resolves_stale_metadata_discrepancies_when_current_evidence_is_clean():
    row = dict(
        id='new', name='Incline Lateral Raise', exerciseType='WEIGHT', equipmentId='db',
        requiredAccessoryEquipmentIds=[],
        muscleGroups=['FRONT_DELTOIDS'], secondaryMuscleGroups=['BACK_DELTOIDS'],
        planningProfile=dict(inferred=dict(setupCue='Sit on bench.', executionCue='Raise arms.')),
    )
    prior = dict(
        publicationDecisions={'old': 'REVIEW'},
        publicationHolds={'old': ['Primary and secondary share anatomical roles: shoulders']},
    )
    history.remember([dict(row, id='old')], {}, prior)
    report = dict(physicalIdentities={'new': dict(actions=[['shoulder', 'abduction']], fixed=[], planes=['frontal'],
                                                  primary=['shoulders'], stabilizers=[])},
                  movementPlans={'new': {}})
    history.prepare([row], [], {}, report, prior)
    history.check([row], report)
    assert report['priorConcerns'] == {}


def test_publication_skips_missing_spatial_reading_only_for_solver_physical_plans():
    row = dict(id='s1', name='Solver Move', exerciseType='WEIGHT', planningProfile=dict(inferred={}))
    report = dict(spatialReadings={}, spatialChecks={}, physicalPlans={'s1': {'plan': {}}})
    publication.screen([row], [], {}, report)
    assert report['publicationDecisions']['s1'] == 'PASS'


def test_solver_excludes_hanging_unloaded_knee_hold_incline_shrug_and_two_hand_single_leg_calf():
    import pytest
    from exercise_library_generator_pkg import structured_discovery as sd

    bar = dict(id='bar', name='Pull-Up Station', type='PULL_UP_BAR', capabilities=['PULL_UP_BAR'])
    bench = dict(id='b1', name='Adjustable Bench', type='BENCH', capabilities=['BENCH', 'FLAT_BENCH', 'INCLINE_BENCH'])
    db_pair = dict(id='dbs', name='Dumbbell Pair', type='DUMBBELLS', capabilities=['FREE_WEIGHT'])
    db_one = dict(id='db1', name='Dumbbell', type='DUMBBELL', capabilities=['FREE_WEIGHT'])

    # 1. Hanging unloaded knee hold rejected
    supports_hang = {'S1': dict(id='bar', name='Pull-Up Station', roles={'hang': 'PULL_UP_BAR'})}
    hang_knee = dict(
        target='hamstrings', plane='sagittal', position='hanging', pattern='isometric',
        laterality='bilateral', joint='knee', motion='hold', axis='horizontal', mode='brace',
        anchor='none', lever='offset', torso='braced', demand='MODERATE',
        supports={'S1': 'hang'}, supportHands=2, percentage=None, contact='body', gripHands=0, travel='stationary',
    )
    with pytest.raises(ValueError, match='negligible hamstring resistance'):
        sd.validate_plan(hang_knee, None, supports_hang)

    # 2. Reclined incline-bench vertical shrug rejected
    supports_bench = {'S2': dict(id='b1', name='Adjustable Bench', roles={'bench_incline': 'INCLINE_BENCH'})}
    incline_shrug = dict(
        target='traps', plane='frontal', position='seated', pattern='isolation',
        laterality='bilateral', joint='scapula', motion='elevate', axis='horizontal', mode='effort',
        anchor='none', lever='offset', torso='braced', demand='MODERATE',
        supports={'S2': 'bench_incline'}, supportHands=0, percentage=None, contact='grip', gripHands=2, travel='up',
    )
    with pytest.raises(ValueError, match='reclined bench'):
        sd.validate_plan(incline_shrug, db_pair, supports_bench)

    # 3. Two-hand unilateral standing calf raise without balance support rejected
    two_hand_calf = dict(
        target='calves', plane='sagittal', position='standing', pattern='isolation',
        laterality='unilateral', joint='ankle', motion='extend', axis='horizontal', mode='effort',
        anchor='none', lever='offset', torso='moving', demand='MODERATE',
        supports={}, supportHands=0, percentage=None, contact='grip', gripHands=2, travel='up',
    )
    with pytest.raises(ValueError, match='free hand for balance'):
        sd.validate_plan(two_hand_calf, db_one, {})


def test_plan_cues_include_clear_start_and_path_details():
    db_pair = dict(id='dbs', name='Dumbbell Pair', type='DUMBBELLS', capabilities=[])
    barbell = dict(id='bb', name='Barbell', type='BARBELL', capabilities=[])

    # Hinged transverse shoulder abduction starts hanging below shoulders
    rear_delt = dict(
        pattern='isolation', joint='shoulder', motion='abduct', plane='transverse',
        position='hinged', torso='braced', mode='effort', travel='up',
        laterality='bilateral', contact='grip', anchor='none', gripHands=2, supportHands=0, supports={}, target='shoulders',
    )
    cues = plan_cues.compile_cues(rear_delt, db_pair, {}, orientation=False)
    assert 'arms hanging below your shoulders' in cues['setupCue']

    # Supine fly starts with arms open wide
    fly = dict(
        pattern='isolation', joint='shoulder', motion='adduct', plane='transverse',
        position='supine', torso='resting', mode='effort', travel='up',
        laterality='bilateral', contact='grip', anchor='none', gripHands=2, supportHands=0, supports={}, target='chest',
    )
    cues = plan_cues.compile_cues(fly, db_pair, {}, orientation=False)
    assert 'arms open wide to the sides' in cues['setupCue']

    # Unilateral hinge mentions free leg extending back
    sl_rdl = dict(
        pattern='hinge', joint='hip', motion='extend', plane='sagittal',
        position='standing', torso='moving', mode='effort', travel='up',
        laterality='unilateral', contact='grip', anchor='none', gripHands=1, supportHands=0, supports={}, target='hamstrings',
    )
    cues = plan_cues.compile_cues(sl_rdl, db_pair, {}, orientation=False)
    assert 'free leg reaching back' in cues['executionCue']

    # Barbell vertical press specifies front rack
    ohp = dict(
        pattern='vertical_press', joint='multiple', motion='compound', plane='sagittal',
        position='kneeling', torso='braced', mode='effort', travel='up',
        laterality='bilateral', contact='grip', anchor='none', gripHands=2, supportHands=0, supports={}, target='shoulders',
    )
    cues = plan_cues.compile_cues(ohp, barbell, {}, orientation=False)
    assert 'front rack at shoulder level' in cues['setupCue']


def test_seated_barbell_overhead_press_links_rack_and_recovers_from_unsupported_peer():
    from exercise_library_generator_pkg import structured_discovery as sd
    from exercise_library_generator_pkg.mechanical_novelty import TaskIndex, recover_held

    equipment = dict(
        equipments=[dict(id='bb', name='Barbell', type='BARBELL', capabilities=['FREE_WEIGHT'])],
        accessoryEquipments=[
            dict(id='bench', name='Adjustable Bench', type='BENCH', capabilities=['BENCH', 'FLAT_BENCH', 'INCLINE_BENCH']),
            dict(id='rack', name='Squat Rack', type='RACK', capabilities=['RACKED_BAR_SUPPORT']),
        ],
    )
    primary, supports = sd.resources(equipment, {'bb'})
    plans = sd.enumerate_plans(primary, supports)
    seated_flat = [
        p for p in plans
        if p['pattern'] == 'vertical_press' and p['position'] == 'seated' and 'bench_flat' in p['supports'].values()
    ]
    assert seated_flat and any('rack_start' in p['supports'].values() for p in seated_flat)

    # Retained floor Z Press must not permanently suppress a flat-bench seated OHP.
    z_press = dict(
        target='shoulders', plane='sagittal', position='seated', pattern='vertical_press',
        laterality='bilateral', joint='multiple', motion='compound', axis='horizontal', mode='effort',
        anchor='none', lever='offset', torso='braced', demand='HIGH',
        supports={}, supportHands=0, percentage=None, contact='grip', gripHands=2, travel='up',
    )
    index = TaskIndex(equipment, [dict(name='Barbell Z Press', equipmentId='bb', plan=z_press)])
    record = dict(
        held=True,
        difference='repeat',
        closest='Barbell Z Press',
        plan=seated_flat[0],
        description=dict(name='Seated Barbell Overhead Press', setupCue='Sit on a flat bench.', executionCue='Press overhead.'),
    )
    assert recover_held(record, primary, index, []) is True
    assert record['held'] is False
    assert record['difference'] == 'distinct_support'


def test_review_retention_allows_lower_additive_floor_while_preserving_cold_start_50_percent():
    import pytest
    from exercise_library_generator_pkg import generator as g

    source = [{'id': f'id-{i}'} for i in range(10)]
    payload = {'exerciseDefinitions': source[:4]}  # 40%
    with pytest.raises(ValueError, match='50% safety limit'):
        g._require_review_retention(payload, source)
    # Additive floor (25%) accepts 40% marginal retention.
    g._require_review_retention(payload, source, min_retention=0.25)
