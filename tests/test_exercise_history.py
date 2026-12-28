from copy import deepcopy

from exercise_library_generator_pkg import history
from exercise_library_generator_pkg.incremental import _plan_binding, retained_plans


def candidate(key='new', cue='Pause at the top.'):
    return dict(id=key, name='Loaded movement', exerciseType='WEIGHT', equipmentId='load',
                requiredAccessoryEquipmentIds=[], planningProfile=dict(inferred=dict(executionCue=cue)))


def test_revisit_needs_changed_and_confirmed_evidence_and_survives_an_idle_run():
    old = candidate('old')
    reasons = ['executionCue not confirmed: missing reset']
    prior = dict(publicationDecisions={'old': 'REJECT'}, publicationHolds={'old': reasons})
    history.remember([old], {}, prior)
    idle = {}
    history.prepare([], [], {}, idle, prior)
    for row, verdict, held in [(candidate(), 'ok', True), (candidate(cue='Return.'), 'unknown', True),
                               (candidate(cue='Return.'), 'ok', False),
                               (dict(candidate(), equipmentId='other'), 'unknown', False)]:
        report = dict(cueReviews={'new': {'executionCue': verdict}})
        history.prepare([row], [], {}, report, idle)
        history.check([row], report)
        assert report['priorConcerns'] == ({'new': reasons} if held else {})
        if not held and row['equipmentId'] == 'load':
            report['publicationDecisions'] = {'new': 'PASS'}
            history.remember([row], {}, report)
            assert not report['rejectionHistory']
    assert idle['rejectionHistory']


def test_retained_plans_require_source_binding_and_unchanged_reviewed_facts():
    old = candidate()
    plan = {'source': 'proposal', 'prescription': {'intent': 'hold'}}
    source = dict(exerciseDefinitions=[old], movementPlans={'new': plan},
                  planBindings={'new': _plan_binding(old, plan)})
    revised = deepcopy(old)
    revised['planningProfile']['revision'] = 'updated'
    assert retained_plans([revised], [source]) == {'new': plan}
    assert not retained_plans([candidate(cue='Change.')], [source])
    plan['prescription']['intent'] = 'repetitions'
    assert not retained_plans([revised], [source])


def test_revised_instruction_must_pass_the_current_gate_before_history_is_cleared():
    from exercise_library_generator_pkg import publication
    old = candidate('old')
    issue = 'Establish the bent arm start or initial descent before extension'
    previous = dict(publicationDecisions={'old': 'REVIEW'}, publicationHolds={'old': [issue]},
                    instructionConcerns={'old': [issue]})
    history.remember([old], {}, previous)
    for setup, verdict in [('Stand upright.', 'REVIEW'), ('Start with elbows bent.', 'PASS')]:
        row = candidate(cue='Extend the elbows.')
        row['planningProfile']['inferred']['setupCue'] = setup
        report = dict(cueReviews={'new': dict(setupCue='ok', executionCue='ok')},
                      movementPlans={'new': dict(movement=dict(actions=[['elbow', 'extension']]))},
                      movementCycles={'new': dict(transitions=[dict(start=dict(elbows='bent'),
                                                                   end=dict(elbows='straight'))])})
        history.prepare([row], [], {}, report, previous)
        publication.screen([row], [], {}, report)
        history.remember([row], {}, report)
        assert report['publicationDecisions']['new'] == verdict
        assert bool(report['rejectionHistory']) == (verdict == 'REVIEW')
