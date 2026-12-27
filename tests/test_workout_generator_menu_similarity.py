import copy

import numpy as np

from test_workout_generator_menu_progression import movement
from workout_generator_pkg import menu_similarity as semantic, semantic_retrieval as cache


def test_index_is_cache_only_and_invalidates_changed_cues(monkeypatch, tmp_path):
    monkeypatch.setattr(cache, 'CACHE_DIRECTORY', tmp_path)
    definitions = {r: {'planningProfile': {'inferred': dict(setupCue=r, executionCue='curl')}}
                   for r in ('hammer', 'curl', 'excluded')}
    definitions['missing'] = {}
    allowed = {'hammer', 'curl', 'missing'}
    assert semantic.neighbors(definitions, allowed) == {}
    semantic.index_vectors(semantic.cues(definitions).values(), lambda batch: np.eye(len(batch), semantic.DIMENSION, dtype='f'))
    assert semantic.neighbors(definitions, allowed) == {'hammer': ['curl'], 'curl': ['hammer']}
    definitions['curl']['planningProfile']['inferred']['setupCue'] = 'incline'
    assert semantic.neighbors(definitions, allowed) == {}
    assert len(list(tmp_path.iterdir())) == 1


def test_reciprocal_similarity_cannot_erase_grip_or_loading_differences():
    a = movement('dumbbell', 14, 25, 21)
    a['planningProfile']['inferredOnly'].update(patterns=['flexion'], setupCue='neutral grip')
    b = copy.deepcopy(a)
    rows = {'a': a, 'b': b}
    peers = {'a': ['b'], 'b': ['a']}
    assert semantic.repeated_actions(rows, rows, peers) == [['a', 'b']]
    assert not semantic.repeated_actions(rows, rows, {'a': ['b']})
    b['planningProfile']['inferredOnly']['setupCue'] = 'palms up'
    assert not semantic.repeated_actions(rows, rows, peers)
    assert semantic.alternatives({'a'}, rows, peers) == {'a': 'b'}
    b['trainingEvidence']['relatedCeilingRisk'] = True
    assert not semantic.alternatives({'a'}, rows, peers)


def test_semantic_wire_preserves_load_provenance_and_detailed_peers():
    from test_workout_generator_selection_context import expand
    from workout_generator_pkg.selection_context import compact_selection_context

    headroom = {'progression': {'source': 'exact setup ' * 15}}
    profile = {'inferredOnly': {'setupCue': 'neutral grip ' * 15}}
    rows = {str(i): dict(planningProfile=copy.deepcopy(profile), trainingEvidence={
        'status': 'comparable_records', 'loadHeadroom': copy.deepcopy(headroom)}) for i in range(24)}
    rows['1']['trainingEvidence']['relatedMovementHistory'] = [
        {'reference': '0', 'loadHeadroom': copy.deepcopy(headroom)}]
    state = dict(exerciseCandidates=rows, menuComparison=dict(completeCatalog=True,
        options=[dict(definition_ids=['0'])], cueNeighbors={'0': '1'}),
        preparationSelectionOptions=dict(admissibleDefinitionIds=list(rows)))
    original = copy.deepcopy(state)
    compact_selection_context(state)
    assert rows['0']['planningProfile'] == rows['1']['planningProfile'] == profile
    assert 'sharedFact' in rows['2']['planningProfile']
    assert expand(state) == original
