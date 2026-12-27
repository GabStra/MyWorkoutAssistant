from workout_generator_pkg.review_subjects import compile_review_execution_facts
from test_workout_generator_review_subjects import subject_case


def test_reviewer_joins_emitted_order_to_occurrence_specific_history_and_overlap():
    context, _ = subject_case()
    context['history'] = {'FRONT': {'status': 'comparable_records'}}
    first, second, hack, back = context['draft']['exercises']
    first.update(progressionHistoryMatch={'status': 'incompatible'}, requiresLoadCalibration=True)
    second.update(progressionHistoryMatch={'status': 'matched'}, requiresLoadCalibration=False)
    context['finalArtifact']['workouts'][2]['components'].reverse()
    context['programmingSummary']['sessions'] = [{}, {}, {'interferenceEvidence': {'blocks': [
        {'exerciseRefs': [hack['id']], 'precedingOverlap': {'quads': {}}},
        {'exerciseRefs': [back['id']], 'precedingOverlap': {}},
    ]}}]
    refs = [item['id'] for item in context['draft']['exercises']]
    a, b, c = compile_review_execution_facts(refs, context, for_request=True)
    row = a['workingOrder'][0][0]
    assert row['configurationHistory'] == 'comparable_records'
    assert row['prescriptionMatch'] == 'incompatible' and row['loadCalibration']
    assert b['workingOrder'][0][0]['prescriptionMatch'] == 'matched'
    assert 'priorOverlapMuscles' not in row
    assert [(block[0]['id'], block[0]['priorOverlapMuscles']) for block in c['workingOrder']] == [
        (back['id'], []), (hack['id'], ['quads'])]
    assert c['workingOrder'][0][0]['blockType'] == 'Exercise'
    assert 'prescriptionMatch' not in compile_review_execution_facts(refs, context)[0]['workingOrder'][0][0]
