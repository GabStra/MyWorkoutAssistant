import pytest

from exercise_library_generator_pkg.definition_review import apply_reviews, load_conflict, phase_conflict


@pytest.mark.parametrize('phase,setup,conflict,compatible', [
    ('receive_overhead', '', 'Dip, drive and press overhead.', 'Dip and drive, then catch overhead and stand.'),
    ('wedge_under', '', 'Bend sideways and press up.', 'Bend sideways under a stationary weight, then stand.'),
    ('rear_knee', '', 'Lower your front knee.', 'Bend the stance knee to lower the rear knee.'),
    ('inverted_descent', 'Hang with both hands.', 'Lower to horizontal.', 'Invert, then lower to horizontal.'),
])
def test_phase_requires_positive_evidence(phase, setup, conflict, compatible):
    assert phase_conflict(dict(setupCue=setup, executionCue=conflict), phase)
    assert not phase_conflict(dict(setupCue=setup, executionCue=compatible), phase)
    assert not phase_conflict(dict(setupCue=setup), phase)
    assert not phase_conflict(dict(executionCue=conflict), 'other')


def test_mounted_mass_depends_on_target_and_pivot():
    hold = dict(task='leg_hold', torso='upright_supported')
    assert load_conflict(dict(muscleGroups=['FRONT_ABS']), hold)
    assert not load_conflict(dict(muscleGroups=['FRONT_TRICEPS']), hold)
    assert not load_conflict(dict(muscleGroups=['FRONT_ABS']), dict(hold, torso='moving'))
    movement = dict(task='hip_extension', torso='stationary_four_point')
    assert load_conflict(dict(muscleGroups=['BACK_GLUTEAL']), movement)
    assert not load_conflict(dict(muscleGroups=['FRONT_ABS']), movement)


def test_checks_reach_prior_passes_and_preserve_hard_conflicts():
    row = dict(id='x', name='Untitled', planningProfile=dict(inferred=dict(executionCue='Drive overhead.')))
    evidence = dict(phase={'x': dict(transition='receive_overhead')}, lever={})
    prior = [dict(id='x')]
    for status in ('PASS', 'REJECT'):
        original = dict(id='x', status=status, reasons=[] if status == 'PASS' else ['no attachment'])
        result, = apply_reviews([row], {}, [original], evidence, prior)
        assert result['status'] == ('REVIEW' if status == 'PASS' else 'REJECT')
        assert result['definitionConcerns']
        assert original['status'] == status
        assert set(original['reasons']) <= set(result['reasons'])
    with pytest.raises(ValueError):
        apply_reviews([row], {}, [original], evidence, [dict(id='other')])
