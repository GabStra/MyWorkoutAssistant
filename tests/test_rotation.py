import pytest

from exercise_library_generator_pkg.rotation import cues, proposals, validate
from exercise_library_generator_pkg.structured_discovery import validate_plan
from test_catalogue_discovery import gear
from workout_generator_pkg.library_profiles import validate_inference


def cable(*caps):
    return gear('line', 'PLATELOADEDCABLE', *caps)


def test_rotational_domain_requires_a_lateral_line_and_reachable_grip():
    for item in (None, gear('load', 'DUMBBELL'),
                 cable('HIGH_PULLEY', 'LOW_PULLEY', 'ROPE_ATTACHMENT'),
                 cable('ADJUSTABLE_PULLEY', 'ANKLE_STRAP_ATTACHMENT')):
        assert not list(proposals(item, {}))
    item = cable('ADJUSTABLE_PULLEY', 'SINGLE_HANDLE_ATTACHMENT', 'ROPE_ATTACHMENT')
    plans = list(proposals(item, {}))
    assert {(p['position'], p['pattern'], p['contact']) for p in plans} == {
        (base, task, contact) for base in ('standing', 'kneeling')
        for task in ('rotation', 'anti_rotation') for contact in ('handle', 'rope')}
    for plan in plans:
        fields = validate_plan(plan, item, {})
        assert fields['exerciseType'] == ('WEIGHT' if plan['mode'] == 'effort' else 'COUNTDOWN')
        assert 'ADJUSTABLE_PULLEY' in fields['requiredCapabilities']
        setup, execution, joint = cues(plan, item)
        validate_inference(dict(setupCue=setup, executionCue=execution, jointAction=joint))
        assert 'neutral' in setup and 'straight ahead' in setup
        assert ('left hand' in setup) == (plan['gripHands'] == 1)


def test_mirrored_force_reverses_displacement_but_keeps_static_torque():
    item = cable('ADJUSTABLE_PULLEY', 'SINGLE_HANDLE_ATTACHMENT')
    effort, hold, *_ = proposals(item, {})
    mirrored = dict(effort, anchor='right', travel='left')
    setup, execution, _ = cues(mirrored, item)
    assert 'right hand' in setup and 'to your right' in setup and 'load left' in execution and 'return slowly to neutral' in execution
    validate(dict(hold, anchor='right'), item)
    for malformed in (dict(effort, anchor='up', travel='down'), dict(effort, anchor='back', travel='forward'),
                      dict(effort, motion='hold'), dict(effort, axis='horizontal'), dict(effort, lever='axial'),
                      dict(effort, travel='left'), dict(effort, torso='braced'), dict(effort, gripHands=2),
                      dict(hold, torso='moving'), dict(hold, travel='right'), dict(hold, motion='rotate')):
        with pytest.raises(ValueError):
            validate(malformed, item)


def test_production_turn_and_brace_require_consistent_phase_evidence():
    from exercise_library_generator_pkg.plan_cues import compile_cues
    from exercise_library_generator_pkg.structured_discovery import enumerate_plans, reconstruction_errors

    def phase(mode, travel, start, end):
        action = dict(joint='trunk', motion='hold' if mode == 'brace' else 'rotate',
                      plane='transverse', start=start, end=end)
        return dict(mode=mode, travel=travel, connection='maintained', actions=[action])

    item = cable('ADJUSTABLE_PULLEY', 'SINGLE_HANDLE_ATTACHMENT')
    plans = {p['pattern']: p for p in enumerate_plans(item, {}) if p['position'] == 'standing'}
    turn, brace = plans['rotation'], plans['anti_rotation']
    assert compile_cues(turn, item, {})['executionCue'] != compile_cues(brace, item, {})['executionCue']
    start = phase('effort', 'right', 'neutral', 'rotated_right')
    end = phase('eccentric', 'left', 'rotated_right', 'neutral')
    reading = dict(position='standing', contact='handle', anchor='left', gripHands=1,
                   supportHands=0, supports=[], conflict=None, phases=[start, end])
    assert not reconstruction_errors(turn, reading, phase_model=True)
    still = dict(reading, phases=[phase('brace', 'stationary', 'neutral', 'neutral')])
    assert not reconstruction_errors(brace, still, phase_model=True)
    assert reconstruction_errors(turn, still, phase_model=True)
    assert reconstruction_errors(brace, reading, phase_model=True)
    opposite = [phase('effort', 'right', 'neutral', 'rotated_left'),
                phase('eccentric', 'left', 'rotated_left', 'neutral')]
    assert reconstruction_errors(turn, dict(reading, phases=opposite), phase_model=True)
