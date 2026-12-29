import pytest

from workout_generator_pkg import periodization as rolling


def plan(**options):
    spec = rolling.PlanSpec(goals=['strength', 'endurance'], start_date='2030-01-01', weeks=4,
                            sessions_per_week=3, **options)
    return dict(spec=spec.model_dump(mode='json'), roadmap=rolling.roadmap(spec), blocks=[])


def exposure():
    return dict(session='A', movement='horizontal push', quality='strength',
                exerciseReferences=['bench'], minimumSets=2, minimumReps=4, maximumReps=6)


def test_current_week_receives_inherited_cap_and_phase_rotation():
    current = plan(maximum_session_seconds=3600, phases=[
        dict(weeks=2, focus='strength', training_rotation=[exposure()]),
        dict(weeks=2, focus='endurance', maximum_session_seconds=2700),
    ])
    targets = rolling.next_block(current)['auditTargets']
    assert targets['maximumSessionSeconds'] == 3600
    row, = targets['trainingRotation']
    assert row.items() >= exposure().items()
    from workout_generator_pkg.requirement_accounting import structured_requirement_source
    source = dict(role='user', content=rolling.generation_request(current), messageIndex=0)
    assert structured_requirement_source([source], None)['requirements'] == {'auditTargets': targets}

    current['blocks'].append(dict(mode='develop',
                                  prescription=dict(weekly_strength_sets=30, weekly_timed_seconds=600),
                                  review=dict(through='2030-01-14', action='develop', reason='progress', external_load='usual')))
    assert rolling.next_block(current)['auditTargets'] == {'maximumSessionSeconds': 2700}


def test_explicit_phase_rotation_can_replace_or_clear_plan_rotation():
    for override in [[], [dict(exposure(), session='B')]]:
        current = plan(training_rotation=[exposure()], phases=[dict(weeks=4, focus='base', training_rotation=override)])
        rows = rolling.next_block(current).get('auditTargets', {}).get('trainingRotation', [])
        assert [row['session'] for row in rows] == [row['session'] for row in override]
    assert rolling.next_block(plan(training_rotation=[exposure()]))['auditTargets']['trainingRotation'][0]['session'] == 'A'
    assert 'auditTargets' not in rolling.next_block(plan())


@pytest.mark.parametrize('bad', [0, -1, True, 60.5])
def test_session_ceilings_require_positive_whole_seconds(bad):
    with pytest.raises(ValueError, match='maximum_session_seconds'):
        plan(maximum_session_seconds=bad)


def test_phase_cannot_relax_plan_maximum_or_double_count_a_prescription():
    with pytest.raises(ValueError, match='plan ceiling'):
        plan(maximum_session_seconds=3600, phases=[dict(weeks=4, focus='build', maximum_session_seconds=4200)])
    with pytest.raises(ValueError, match='training_rotation'):
        plan(training_rotation=[exposure(), dict(exposure(), quality='hypertrophy')])


def test_rolling_request_seeds_only_the_approved_targets_during_intake():
    from test_workout_generator_planning_tools import planning_case
    from workout_generator_pkg.planning_tools import (
        PlanningInputError, requirement_sources, set_workout_requirements, standalone_structured_policy,
    )

    equipment, arguments, _, _ = planning_case()
    arguments['sessionsPerWeek'] = 3
    current = plan(maximum_session_seconds=3600, training_rotation=[dict(exposure(), exerciseReferences=['press'])])
    messages = [dict(role='user', content=rolling.generation_request(current))]
    assert not standalone_structured_policy(requirement_sources(messages))
    candidate = set_workout_requirements(arguments, messages, equipment)
    assert candidate['requirements']['auditTargets'] == {
        **arguments['auditTargets'], **rolling.next_block(current)['auditTargets']}
    arguments['auditTargets']['maximumSessionSeconds'] = 4200
    with pytest.raises(PlanningInputError, match='auditTargets differs'):
        set_workout_requirements(arguments, messages, equipment)


def test_mcp_block_and_intake_bind_the_same_targets(tmp_path, monkeypatch):
    import workout_generator_mcp as server

    monkeypatch.setattr(server, 'SESSIONS', tmp_path)
    spec = rolling.PlanSpec.model_validate(plan(maximum_session_seconds=3600, training_rotation=[exposure()])['spec'])
    created = server.create_training_plan(spec)
    submitted = {}

    def capture(folder, request):
        submitted.update(block=server._read(folder / 'block.json'), message=request)
        return dict(session_id=folder.name, status='running')

    monkeypatch.setattr(server, '_submit', capture)
    result = server.generate_next_block(created['plan_id'], created['revision'], exercise_definitions=[dict(id='bench')])
    assert submitted['block'] == result['block'] == created['next_block']
    assert submitted['message'] == rolling.generation_request(created)
