import json

from exercise_library_generator_pkg.relation_review import audit


def test_isolated_relation_review_reuses_identical_cues_and_reports_differences():
    def row(key, text):
        return dict(id=key, planningProfile=dict(inferred=dict(setupCue=text)))
    rows = [row('a','first'),row('b','second'),row('c','first'),row('d',None)]
    calls = []
    def call(messages):
        cue = messages[1]['content']
        calls.append(cue)
        value = 'up' if cue == 'first' else 'down'
        return json.dumps(dict(facts=[['hand','both','effort','travel',value,'none','perform']]))
    report = audit(rows,call,catalogue=[dict(id='b',duplicateOf='a')])
    assert calls == ['first','second']
    assert report[1]['differences']
    assert report[3]['status'] == 'UNRESOLVED'


def test_invalid_reading_cannot_clear_a_conflict():
    rows = [dict(id='a',planningProfile=dict(inferred=dict(executionCue='one cue')))]
    calls = []
    def invalid(messages):
        calls.append(len(messages))
        return '{"facts":[[]]}'
    assert audit(rows,invalid)[0]['status'] == 'UNRESOLVED'
    assert calls == [2,4]
    assert audit(rows,lambda _: None)[0]['status'] == 'UNRESOLVED'


def test_partial_evidence_is_never_reported_as_complete():
    rows = [dict(id='x',planningProfile=dict(inferred=dict(executionCue='cue')))]
    fact = ['arm','both','effort','travel','up','none','perform']
    def mixed(_):
        return json.dumps(dict(facts=[fact, fact[:4]+['unsupported','none','perform']]))
    result, = audit(rows,mixed)
    assert result['status'] == 'PARTIAL'
    assert result['rejectedFactIndices'] == [1]
    assert [r['value'] for r in result['facts']] == ['up']
