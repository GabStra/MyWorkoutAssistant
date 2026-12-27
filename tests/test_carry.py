import pytest

from exercise_library_generator_pkg import carry
from exercise_library_generator_pkg.generator import _validate_candidate
from exercise_library_generator_pkg.plan_cues import compile_cues
from exercise_library_generator_pkg.structured_discovery import enumerate_plans, reconstruction_errors, validate_plan
from test_catalogue_discovery import gear


@pytest.mark.parametrize('kind,hands,side', [('DUMBBELL', 1, 'unilateral'), ('DUMBBELLS', 2, 'bilateral')])
def test_loaded_gait_matches_free_load_count_and_timed_tracking(kind, hands, side):
    primary = gear('load', kind)
    plan, = [p for p in enumerate_plans(primary, {}) if p['pattern'] == 'carry']
    assert (plan['gripHands'], plan['laterality']) == (hands, side)
    fields = validate_plan(plan, primary, {})
    assert fields['exerciseType'] == 'COUNTUP'
    assert fields['resistanceMode'] == 'EXTERNAL_LOAD'
    assert fields['bodyWeightPercentage'] is None
    candidate = _validate_candidate(dict(fields, name='Loaded Carry'),
                                    dict(equipments=[primary], accessoryEquipments=[]), {'load'})
    assert candidate['executionMode'] == 'OPEN_DURATION'
    assert candidate['implementUsage'] == [dict(equipmentId='load', quantity=hands)]
    cues = compile_cues(plan, primary, {})
    assert ('one hand' if hands == 1 else 'each hand') in cues['setupCue']
    assert 'Walk' in cues['executionCue'] and 'cycle' in cues['jointAction']


def test_loaded_gait_rejects_incompatible_contact_support_and_displacement():
    primary = gear('load', 'DUMBBELL')
    plan, = carry.proposals(primary, {})
    for kind in ('BARBELL', 'DUMBBELLS', 'WEIGHTVEST', 'PLATELOADEDCABLE', 'CARDIO_MACHINE'):
        with pytest.raises(ValueError):
            carry.validate(plan, gear('other', kind))
    for changes in (dict(gripHands=2), dict(laterality='bilateral'), dict(travel='forward'),
                    dict(position='seated'), dict(supports={'S0': 'balance'}, supportHands=1),
                    dict(mode='effort', travel='up', motion='compound'), dict(pattern='locomotion')):
        with pytest.raises(ValueError):
            validate_plan(dict(plan, **changes), primary, {})


def test_carry_reconstruction_requires_continuous_gait_with_the_load():
    plan, = carry.proposals(gear('load', 'DUMBBELL'), {})
    actions = [dict(joint=j, motion='cycle', plane='sagittal', start='cycle', end='cycle')
               for j in ('hip', 'knee')]
    phase = dict(mode='cyclic', travel='cyclic', connection='maintained', actions=actions)
    observed = dict(position='standing', contact='grip', anchor='none', gripHands=1,
                    supportHands=0, supports=[], conflict=None, phases=[phase])
    assert not reconstruction_errors(plan, observed, phase_model=True)
    for change in (dict(connection='changed'), dict(travel='stationary'), dict(actions=actions[:1])):
        reading = dict(observed, phases=[dict(phase, **change)])
        assert reconstruction_errors(plan, reading, phase_model=True)
