import json

import pytest

from exercise_library_generator_pkg.transitions import GRAMMAR, audit, compare, parse


def facts(*rows):
    return parse(json.dumps(rows))


def test_opposing_paths_need_same_actor_side_and_stroke():
    motion = facts('elbow flexes during effort left', 'elbow extends during return left')
    assert compare(motion,motion) == ([],2)
    assert compare(motion,facts('elbow extends during effort left'))[0]
    for claim in ('elbow extends during effort right','knee extends during effort left',
                  'elbow extends during untimed left','elbow rises during effort left'):
        assert compare(motion,facts(claim)) == ([],0)
    assert compare(motion,()) == ([],0)


def test_support_and_angle_are_independent_and_reversal_is_not_a_conflict():
    hold = facts('elbow stays_supported during constant single')
    assert compare(hold,facts('elbow flexes during effort single')) == ([],0)
    assert compare(hold,facts('elbow releases during return single'))[0]
    assert not compare(hold,facts('elbow stays_fixed during constant single'))[0]
    assert compare(facts('knee stays_fixed during constant left'),facts('knee flexes during effort left'))[0]
    both = facts('knee extends during effort left','knee flexes during effort left')
    assert not compare(both,facts('knee flexes during effort left'))[0]


@pytest.mark.parametrize('bad', ['hand flexes during effort both', 'elbow extends during maybe both',
                                  'knee releases while effort left', 'arm extends during effort left'])
def test_invalid_domain_rejected(bad):
    with pytest.raises(ValueError):
        facts(bad)


def test_request_constrains_decoding(monkeypatch):
    from io import BytesIO
    from exercise_library_generator_pkg.transitions import request

    class Opener:
        def open(self,req,timeout):
            body = json.loads(req.data)
            assert body['grammar'] == GRAMMAR
            assert 'root ::=' in GRAMMAR and 'flexes' in GRAMMAR
            assert body['messages'][1]['content'] == 'EXECUTION: cue'
            return BytesIO(b'{"choices":[{"finish_reason":"stop","message":{"content":"[]"}}]}')
    monkeypatch.setattr('urllib.request.build_opener',lambda *args:Opener())
    assert request(8090,'execution','cue') == '[]'


def test_no_cross_channel_input_and_no_promotion_of_missing_evidence():
    seen = []
    def read(kind,text):
        seen.append((kind,text))
        return json.dumps(['hip ' + ('extends' if kind=='execution' else 'flexes') + ' during effort both'])
    def row(key,claim):
        return dict(id=key,planningProfile=dict(inferred=dict(setupCue='start',executionCue='move',jointAction=claim)))
    rows = audit([row(1,'summary'),row(2,None)],read)
    assert seen == [('execution','start move'),('declaration','summary')]
    assert [r['status'] for r in rows] == ['REVIEW','UNRESOLVED']
    assert rows[0]['execution'][0]['start'] == 'flexed'
