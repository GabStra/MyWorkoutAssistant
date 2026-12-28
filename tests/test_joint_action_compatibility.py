import pytest

from exercise_library_generator_pkg.plan_metadata import validate_action
from exercise_library_generator_pkg.structured_discovery import enumerate_plans, validate_plan
from test_plan_metadata import _proposal


@pytest.mark.parametrize('joint, action', [
    ('elbow', 'plantarflexion'), ('wrist', 'protraction'), ('trunk', 'horizontal_adduction'),
    ('ankle', 'anti_rotation'), ('multiple', 'flexion'), ('scapula', 'extension'),
])
def test_known_tokens_can_form_an_invalid_pair(joint, action):
    with pytest.raises(ValueError, match='Unsupported joint action'):
        _proposal(actions=[['shoulder', 'horizontal_adduction'], [joint, action]])


@pytest.mark.parametrize('joint, action', [
    ('ankle', 'dorsiflexion'), ('ankle', 'plantarflexion'), ('wrist', 'adduction'),
    ('scapula', 'elevation'), ('shoulder', 'external_rotation'), ('hip', 'anti_rotation'),
    ('trunk', 'anti_extension'), ('elbow', 'stabilization'),
])
def test_supported_joint_actions(joint, action):
    validate_action(joint, action)


def test_solver_validates_joint_and_plane_before_rendering():
    gear = dict(id='load', type='DUMBBELL')
    plan = next(p for p in enumerate_plans(gear, {}) if p['joint'] == 'elbow' and p['motion'] == 'flex')
    validate_plan(plan, gear, {})
    with pytest.raises(ValueError, match='Unsupported joint action'):
        validate_plan(dict(plan, motion='elevate', plane='frontal'), gear, {})
    with pytest.raises(ValueError, match='Invalid plane'):
        validate_plan(dict(plan, plane='frontal'), gear, {})
