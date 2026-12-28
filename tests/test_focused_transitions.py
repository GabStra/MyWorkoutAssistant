import json

import pytest

from exercise_library_generator_pkg import focused_transitions as focus
from exercise_library_generator_pkg import transitions as tr


def row(key, claim, execution="move"):
    return dict(id=key, planningProfile=dict(inferred=dict(executionCue=execution, jointAction=claim)))


def test_same_actor_queries_share_no_side_direction_or_phase():
    calls = []

    def read(kind, text):
        calls.append((kind, text))
        if kind == "execution":
            return '["elbow extends during first left"]'
        return json.dumps([text])

    rows = focus.audit([
        row(1, "elbow flexes during first left"),
        row(2, "elbow extends during second right"),
        row(3, "elbow extends during first left"),
    ], read)
    assert [text for kind, text in calls if kind == "execution"] == ["Actors: elbow\nMovement: move"]
    assert [r["status"] for r in rows] == ["REVIEW", "UNRESOLVED", "ALIGNED_EVIDENCE"]


def test_unknown_actors_or_missing_evidence_do_not_trigger_execution():
    def read(kind, text):
        assert kind == "declaration"
        return "[]"

    rows = focus.audit([row(1, ""), row(2, "unclear")], read)
    assert all(r["status"] == "UNRESOLVED" for r in rows)
    with pytest.raises(ValueError, match="Duplicate"):
        focus.audit([row(1, ""), row(1, "")], read)


def test_phase_domains_are_separate_and_untimed_claims_abstain():
    first = '["hip flexes during first both"]'
    with pytest.raises(ValueError):
        tr.parse(first)
    with pytest.raises(ValueError):
        tr.parse('["hip flexes during effort both"]', focus.PHASES)
    assert tr.compare(tr.parse(first, focus.PHASES),
                      tr.parse('["hip extends during untimed both"]')) == ([], 0)
