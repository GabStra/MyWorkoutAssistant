from copy import deepcopy

from exercise_library_generator_pkg import movement_identity as identity, publication
from test_publication_gate import movement


def reading(**changes):
    return dict(dict(actions=['shoulder.extension', 'elbow.flexion'], fixed=['trunk', 'elbow'],
                     drivers=['back', 'biceps'], braces=['lowerBack', 'biceps'], pattern='row',
                     position='hinged', support='unsupported', laterality='bilateral',
                     grip='neutral', stance='unknown', bench='unknown', loadSite='hands'), **changes)


def test_projection_and_anatomical_roles():
    trace = dict(phases=[dict(action='pull', drivers=['upper_back'], braces=['lower_back'])])
    evidence = identity.project(reading(), trace)
    assert evidence['confirmedBraces'] == ['lowerBack']
    assert evidence['planes'] == ['sagittal']
    assert evidence['fixed'] == ['trunk']
    assert evidence['stabilizers'] == ['lowerBack']
    assert 'bench' not in evidence
    row = movement('a', muscleGroups=['FRONT_TRICEPS'], secondaryMuscleGroups=['BACK_TRICEPS'])
    assert identity.role_overlap(row) == {'triceps'}
    row.update(muscleGroups=['BACK_LOWER_BACK'], secondaryMuscleGroups=[])
    assert identity.assess(row, {}, evidence)[0] == 'REVIEW'
    assert identity.assess(row, dict(prescription=dict(intent='hold')), evidence)[0] == 'PASS'


def test_equivalence_requires_setup_and_direct_proof():
    old, new = movement('old'), movement('new', 'A different wording.')
    plan = dict(movement=dict(pattern='row', actions=[['elbow','flexion']]),
                equipment={}, prescription=dict(intent='repetitions'))
    report = dict(physicalIdentities={k:identity.project(reading()) for k in ('old','new')},
                  movementPlans=dict(old=plan,new=plan), identityChecks=[
                      dict(id='new', peer='old', first=dict(verdict='same'), second=dict(verdict='same'))])
    before = deepcopy(old)
    assert 'new' in publication.decisions([new], [old], {}, report)
    report['physicalIdentities']['new']['grip'] = 'pronated'
    assert not publication.decisions([new], [old], {}, report)
    assert report['publicationReview']['new'] == ['old']
    report['identityChecks'][0]['second'] = None
    assert not identity.links(report)
    assert old == before


def test_held_representative_cannot_suppress_a_good_variant():
    rows = [movement('a'), movement('b', 'Equivalent wording.')]
    report = dict(physicalIdentities={k:identity.project(reading()) for k in ('a','b')},
                  movementPlans={}, identityChecks=[dict(id='b', peer='a',
                      first=dict(verdict='same'),second=dict(verdict='same'))])
    assert not publication.decisions(rows, [], {}, report, pending={'a': ['Unconfirmed']})
    assert report['publicationReview'] == {}


def test_missing_metadata_is_unknown_and_conflicting_plane_is_reviewed():
    row = movement('a')
    plan = dict(movement=dict(actions=[['elbow','flexion']]))
    assert identity.assess(row, plan, None)[0] == 'REVIEW'
    row['planningProfile']['inferred']['planes'] = ['transverse']
    assert identity.assess(row, plan, identity.project(reading()))[0] == 'REVIEW'
