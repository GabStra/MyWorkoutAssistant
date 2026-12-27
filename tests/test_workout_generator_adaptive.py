"""Policy, evidence and user-authority regressions without live model calls."""
import copy
import json


from workout_generator_pkg import block_policy as bp, periodization as rolling
from workout_generator_pkg.user_revision import direct_submission, exact_week, matches
from workout_generator_pkg.planning_tools import set_workout_requirements
from test_workout_generator_planning_tools import planning_case, requirement_messages


def test_explicit_week_requires_unique_complete_identity_and_prescriptions():
    policy = dict(sessionsPerWeek=2, trainingDays=[1, 5])
    names = {'press': ['a'], 'row': ['b']}
    text = 'Use the exact weekly schedule. Tuesday: Press 3 x 5-7. Saturday: Row 2 x 10.'
    week = exact_week(text, names, policy)
    draft = dict(workouts=[dict(trainingDays=[k], timesCompletedInAWeek=1, exercises=v) for k, v in week.items()])
    assert matches(draft, week)
    altered = copy.deepcopy(draft)
    altered['workouts'][0]['exercises'][0]['numWorkSets'] += 1
    assert not matches(altered, week)
    assert not exact_week(text.replace('Use', 'Do not use'), names, policy)
    assert not exact_week(text.split('Saturday')[0], names, policy)
    assert not exact_week(text, dict(names, row=['b', 'c']), policy)
    assert not exact_week(text + ' 8 weekly working sets.', names, policy)


def test_single_revision_preserves_recipe_and_ignores_model_authority():
    equipment, _, stored, draft = planning_case()
    equipment['exerciseDefinitions'].append(dict(equipment['exerciseDefinitions'][0], id='wide', name='Wide Push-Up'))
    draft['workouts'][0]['trainingDays'] = [6]
    messages = requirement_messages(stored) + [
        dict(role='assistant', tool_calls=[dict(id='a', function=dict(name='audit_workout_plan'))]),
        dict(role='tool', tool_call_id='a', content=json.dumps(dict(
            submittedDraft=draft, requirementsId=stored['requirementsId'])))]
    instruction = 'Replace Push-Up with Wide Push-Up on Sunday.'
    assert direct_submission(messages + [dict(role='assistant', content=instruction)], equipment) is None
    changed = direct_submission(messages + [dict(role='user', content=instruction)], equipment)
    slot = changed['workouts'][0]['exercises'][0]
    assert slot['definition_id'] == 'LIBRARY_1'
    assert slot['restBetweenSetsSeconds'] == 90
    assert draft['workouts'][0]['exercises'][0]['definition_id'] == 'LIBRARY_0'


def test_external_overlap_changes_placement_without_crediting_sets():
    definitions = {key: dict(exerciseCategory='ISOLATION', trainingMuscles=dict(primary=[key]),
                             exerciseType='WEIGHT', equipmentId='band') for key in ('chest', 'hamstrings')}
    days = [dict(trainingDays=[i], timesCompletedInAWeek=1, exercises=[dict(
        definition_id=key, numWorkSets=3, minReps=8, maxReps=10, restBetweenSetsSeconds=90,
        restAfterExerciseSeconds=0, generateWarmUpSets=False, allocationBounds=dict(minimum=2, maximum=3))])
        for i, key in zip((0, 3), definitions)]
    source = dict(submittedDraft=dict(workouts=days), audit={})
    event = dict(weekday=7, intensity='variable', demands=['chest'])
    token = bp.current.set(dict(external_sessions=[event, event]))
    try:
        result, _ = bp.compare_sessions(source, {}, definitions, [], lambda d, p: dict(submittedDraft=d, audit={}))
        assert result['submittedDraft']['workouts'][0]['exercises'][0]['definition_id'] == 'hamstrings'
        before, after = result['blockEstimates'].values()
        assert before['externalPressure'] == 2 * before['externalLinks'][0]['pressure'] > after['externalPressure']
        assert sum(sum(x.values()) for x in before['exposures']) == 24
        assert before['timing'] == after['timing']
    finally:
        bp.current.reset(token)
    assert not bp.outside_load(days, [{}, {}])


def test_time_preference_is_reviewable_and_only_keeps_audited_reductions():
    equipment, requirements, _, draft = planning_case()
    exercise = draft['workouts'][0]['exercises'][0]
    exercise.update(numWorkSets=6, allocationBounds=dict(minimum=2, maximum=6))
    token = bp.current.set(dict(workload_priority='time_efficiency'))
    try:
        approved = set_workout_requirements(requirements, [dict(role='user', content='Plan 5-6 chest sets')])
        assert 'explicit choice' in approved['requirementsPreview']
        strict = set_workout_requirements(dict(requirements, preferenceResolution='strict_lexicographic'),
                                          [dict(role='user', content='Plan 5-6 chest sets')])
        assert 'strict lexicographic' in strict['requirementsPreview']
        def audit(trial, policy):
            if trial['workouts'][0]['exercises'][0]['numWorkSets'] >= 5:
                return dict(submittedDraft=trial, audit={})
        best, _ = bp.compare_sessions(dict(submittedDraft=draft, audit={}), requirements,
            {'LIBRARY_0': equipment['exerciseDefinitions'][0]}, [], audit)
        assert best['submittedDraft']['workouts'][0]['exercises'][0] == dict(exercise, numWorkSets=5)
        assert exercise['numWorkSets'] == 6
    finally:
        bp.current.reset(token)


def test_response_does_not_pool_changed_gear_or_count_one_movement_twice():
    old = dict(benchmarks={k: dict(definition=k[0], median=100) for k in ('a1', 'a2', 'b1')})
    new = dict(benchmarks={k: dict(definition=k[0], median=85) for k in ('a1', 'a2', 'b2')})
    summary = rolling.response_summary(new, old)
    assert summary['scope'] == 'local_decline' and summary['counts'] == {'down': 1}
    new['benchmarks']['b1'] = dict(definition='b', median=90)
    response = rolling.response_summary(new, old)
    assert response['scope'] == 'widespread_decline'
    feedback = rolling.Feedback(through='2030-01-30', performance='declining')
    evidence = dict(completed_sessions=8, response=response)
    assert rolling.recommend(feedback, evidence, 8)[0] == 'maintain'
    old['response'] = response
    evidence['response'] = rolling.response_summary(new, old)
    assert rolling.recommend(feedback, evidence, 8)[0] == 'recover'
    assert rolling.recommend(feedback, evidence, 11)[0] == 'maintain'  # 8 of 11 is below 80%


def test_exact_user_change_replaces_only_automatic_membership_not_the_approved_limits():
    from workout_generator_pkg.planning_tools import (
        audit_workout_plan, library_fingerprint, requirement_sources, source_message_context)
    from test_workout_generator_planning_tools import capability_requirement_messages

    equipment, requirements, _, draft = planning_case()
    equipment['exerciseDefinitions'].append(dict(equipment['exerciseDefinitions'][0], id='wide', name='Wide Push-Up'))
    requirements['trainingDays'] = [1]
    stored = set_workout_requirements(requirements, [dict(role='user', content='Plan 5-6 chest sets on Tuesday')])
    draft['requirementsId'] = stored['requirementsId']
    draft['workouts'][0]['trainingDays'] = [1]
    messages = capability_requirement_messages(stored, equipment)
    prepared = dict(semanticSelection=dict(mode='selected_menu', definitionIds=['wide']),
        requirementsId=stored['requirementsId'], libraryFingerprint=library_fingerprint(equipment),
        historyFingerprint=None, sourceMessages=source_message_context(requirement_sources(messages)),
        setAllocation=dict(feasible=True), baseDraftId=None)
    messages.extend([dict(role='assistant', tool_calls=[dict(id='prep', function=dict(name='prepare_workout_sessions'))]),
                     dict(role='tool', tool_call_id='prep', content=json.dumps(prepared))])
    old = audit_workout_plan(draft, equipment, messages)
    assert 'semantic_menu_changed' in {e['code'] for e in old['errors']}
    messages.append(dict(role='user', content='Use the exact weekly schedule. Tuesday: Push-Up 5 x 8-10.'))
    revised = audit_workout_plan(draft, equipment, messages)
    assert revised['passed'], revised['errors']
    for i, result in enumerate([dict(revised, review={'version': 1}),
                                dict(errors=[dict(code='invalid_arguments')])]):
        messages.extend([dict(role='assistant', tool_calls=[dict(id=str(i), function=dict(name='audit_workout_plan'))]),
                         dict(role='tool', tool_call_id=str(i), content=json.dumps(result))])
    assert direct_submission(messages, equipment) == revised['submittedDraft']
    messages.append(dict(role='assistant', canonicalDraftPreview=revised['draftId'], content=revised['preview']))
    assert direct_submission(messages, equipment) is None
    draft['workouts'][0]['exercises'][0]['numWorkSets'] = 7
    errors = audit_workout_plan(draft, equipment, messages)['errors']
    assert 'user_week_changed' in {e['code'] for e in errors}
    assert len(errors) > 1


def test_review_version_rejects_an_approval_after_conversation_changes(tmp_path, monkeypatch):
    from uuid import uuid4
    import pytest
    import workout_generator_mcp as server
    from workout_generator_pkg.conversation_store import save_conversation

    monkeypatch.setattr(server, 'SESSIONS', tmp_path)
    session_id, conversation = str(uuid4()), str(uuid4())
    folder = tmp_path / session_id
    folder.mkdir()
    server._write(folder / 'inputs.json', [])
    (folder / 'conversation.txt').write_text(conversation, encoding='ascii')
    save_conversation([dict(role='assistant', content='First week')], conversation, str(folder))
    version = server._conversation_digest(folder)
    server._write(folder / 'status.json', dict(turn_id='current', status='awaiting_confirmation',
                                               review_version=version))
    save_conversation([dict(role='assistant', content='Different week')], conversation, str(folder))
    with pytest.raises(ValueError, match='changed'):
        server.resume_generation(session_id, 'current', '1')


def test_performance_index_compares_work_sets_across_loads_not_warmups():
    movement = dict(type='Exercise', id='press', exerciseDefinitionId='d', exerciseType='WEIGHT', equipmentId='machine')
    backup = dict(WorkoutStore=dict(workouts=[dict(id='v1', globalId='g', workoutComponents=[movement])],
                                   exerciseDefinitions=[dict(id='d', name='Machine Press')]),
                  WorkoutHistories=[], SetHistories=[])
    for day, load in enumerate([20, 20, 24, 25], 1):
        backup['WorkoutHistories'].append(dict(id=str(day), workoutId='v1', date=f'2030-01-0{day}',
                                               isDone=True, endReason='COMPLETED'))
        for kind, kg in [('WarmUpSet', 100), ('WorkSet', load)]:
            backup['SetHistories'].append(dict(id=kind+str(day), exerciseId='press', workoutHistoryId=str(day),
                setData=dict(type='WeightSetData', actualWeight=kg, actualReps=8, subCategory=kind)))
    rx = dict(sessions=[dict(id='v1', global_id='g')])
    first = rolling.observations(backup, rx, '2030-01-01', '2030-01-02')
    second = rolling.observations(backup, rx, '2030-01-03', '2030-01-04')
    assert first['recorded_work_sets'] == second['recorded_work_sets'] == 2
    assert rolling.response_summary(second, first)['trends'] == {'d': 'up'}
