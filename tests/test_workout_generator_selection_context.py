import copy
import json

from workout_generator_pkg.selection_context import compact_selection_context


def expand(state):
    encoding = state.pop('selectionEncoding')
    candidates = state['exerciseCandidates']
    for ref, row in candidates.items():
        candidates[ref] = {**encoding['candidateDefaults'], **row}

    def resolve(value):
        if isinstance(value, list):
            return [resolve(item) for item in value]
        if not isinstance(value, dict):
            return value
        if set(value) == {'sharedFact'}:
            return resolve(encoding['sharedFacts'][value['sharedFact']])
        if set(value) == {'eachExerciseId'}:
            return {r: {'factsRef': value['eachExerciseId'].replace('<ID>', r)} for r in candidates}
        if set(value) == {'allIdsFrom'}:
            return list(state[value['allIdsFrom']])
        if set(value) == {'factsRef'} and '.trainingEvidence.' in value['factsRef']:
            source = state
            for key in value['factsRef'].split('.'):
                source = source[key]
            return source
        return {k: resolve(v) for k, v in value.items()}

    return resolve(state)


def test_full_catalog_wire_round_trip_preserves_exceptions_and_provenance():
    history = dict(status='no_comparable_records', loadHeadroom={'note': 'unknown ' * 40})
    rows = {f'LIBRARY_{i}': dict(trainingEvidence=copy.deepcopy(history),
            regionalMuscleFacts={'factsRef': 'exerciseCandidates.LIBRARY_0.regionalMuscleFacts'})
            for i in range(30)}
    rows['LIBRARY_0']['regionalMuscleFacts'] = {'latissimus_dorsi': {'status': 'unknown'}}
    session = {'date': '2026-01-01', 'load': 12, 'source': 'exact'}
    rows['LIBRARY_0']['trainingEvidence'] = dict(status='comparable_records', latestComparableSession=session)
    rows['LIBRARY_1']['trainingEvidence']['relatedMovementHistory'] = [
        dict(reference='LIBRARY_0', latestComparableSession=session),
        dict(reference='LIBRARY_0', latestComparableSession={**session, 'load': 13})]
    state = dict(exerciseCandidates=rows, menuComparison={'completeCatalog': True},
                 preparationSelectionOptions=dict(admissibleDefinitionIds=list(rows),
                    unresolvedConfigurations={'other': [{'code': 'excluded', 'message': 'manual review'}]}),
                 exerciseDemandEvidence=dict(candidates={k: {'factsRef': 'exerciseCandidates.' + k} for k in rows},
                    programmingDemandFacts={'LIBRARY_1': {'conflict': True}},
                    demandDistribution=dict(unavailableGroups={'a': list(rows), 'b': list(rows)[1:]})))
    before = copy.deepcopy(state)
    compact_selection_context(state)
    assert len(json.dumps(state)) < len(json.dumps(before))
    assert state['exerciseCandidates']['LIBRARY_0']['trainingEvidence']['latestComparableSession'] == session
    assert expand(json.loads(json.dumps(state))) == before
    for key in ('menuComparison', 'preparationSelectionOptions'):
        partial = {k: v for k, v in before.items() if k != key}
        unchanged = copy.deepcopy(partial)
        compact_selection_context(partial)
        assert partial == unchanged


def test_only_weekly_selection_changes_wire_and_original_messages_stay_intact():
    from workout_generator_pkg.planner_context import compact_planner_request, request_planning_state

    rows = {str(i): {'trainingEvidence': {'status': 'no_comparable_records',
            'loadHeadroom': {'note': 'unavailable ' * 30}}} for i in range(25)}
    state = dict(exerciseCandidates=rows, menuComparison={'completeCatalog': True},
                 preparationSelectionOptions={'admissibleDefinitionIds': list(rows)})
    messages = [{'role': 'system', 'content': 'Current planning state\n' + json.dumps(state)}]
    original = copy.deepcopy(messages)
    plain = request_planning_state(compact_planner_request(messages))
    encoded = request_planning_state(compact_planner_request(messages, weekly_selection=True))
    assert 'selectionEncoding' not in plain
    assert expand(encoded) == plain
    assert messages == original
