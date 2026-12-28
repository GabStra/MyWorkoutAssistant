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
