import json

from exercise_library_generator_pkg import catalogue_review, execution
from test_execution import APPROVED, example, facts, reading, setup


def test_wrong_field_agreement_cannot_settle_joint_objection():
    row = dict(id='sample', name='Timed exercise', planningProfile=dict(inferred=dict(
        jointAction='Elbow bends', setupCue='Start bent', executionCue='Straighten arm')))
    seen = []

    def call(messages):
        request = json.loads(messages[-1]['content'])['slots']['M0']
        if 'left' not in request:
            return json.dumps(dict(issue='joint', reason='Opposite directions'))
        seen.append(request['left'])
        return json.dumps(dict(verdict='compatible', left=row['name'],
                               right='Straighten arm', reason='The name fits.'))

    result = catalogue_review.consistency([row], call, 1)['sample']
    assert seen[0] == [row['name'], 'Elbow bends']
    assert all(left == ['Elbow bends'] for left in seen[1:])
    assert result['offTopic']['verdict'] == 'compatible'
    assert result['verification'] is None


def test_proposal_cannot_replace_the_original_concern():
    row, items, prior = setup(features=['impact_on_support'])
    key = row['id']
    invalid = dict(compatible=False, assessment='Invented setup')
    result, = execution.resolve([row], items, [prior], {key:facts()}, {key:example()},
                                {key:invalid}, contacts={key:reading(identity='contradicts')})
    assert result['status'] == 'REVIEW'
    assert result['reasons'] == result['initialReasons']
    assert 'Invented setup' in result['unresolved']


def test_hand_support_is_not_a_primary_weight_or_a_foot_restraint():
    row, _, prior = setup(features=['rolling_feet'])
    row.update(equipmentId=None, planningProfile=dict(inferred=dict(setupCue='Grip the roller handles.')))
    gear = dict(coupling='none', count=0, source='body', supports=[['CORE_ROLLER']], capabilities=[])
    proposal = example(technique='Grip the roller and move forward.', retention='grip')
    def errors():
        return execution.validate_execution(row, gear, prior, facts(), proposal, APPROVED,
                                            contacts=reading(roller='hands'))
    assert not errors()
    assert proposal['quantity'] == 'one'
    row['planningProfile']['inferred']['setupCue'] += ' Place feet on the roller.'
    assert errors()


def test_uncertain_evidence_keeps_explanation_without_asserting_a_conflict():
    from test_catalogue_review import model, prior, row

    definition = row('one', jointAction='Arms straighten')

    def call(messages):
        prompt = messages[0]['content']
        if prompt == catalogue_review._CONSISTENCY:
            return json.dumps(dict(issue='identity', reason='Ambiguous title'))
        if prompt.startswith(catalogue_review._CHALLENGE):
            return json.dumps(dict(verdict='uncertain', left='', right='', reason='The title omits the support position.'))
        return model(messages)

    result, = catalogue_review.audit([definition], {}, prior(definition), call)
    assert result['status'] == 'REVIEW'
    assert result['reasons'] == result['evidenceGaps'] == [
        catalogue_review.Gap.FIELDS.value + ' The title omits the support position.']
    assert not result['findings']
