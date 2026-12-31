import numpy as np

from exercise_motion_v2.discovery.contract import apply_patches, is_trusted_definition, parse_issues, query_aliases
from exercise_motion_v2.discovery.prefilter import score_window
from exercise_motion_v2.discovery.queries import build_queries, clean_query
from exercise_motion_v2.discovery.segments import candidate_windows, motion_intervals


def test_motion_intervals_and_windows_stay_inside_video():
    t = np.arange(1, 120) / 2.0
    s = np.where((t > 20) & (t < 30), 10.0, 0.1)
    ivs = motion_intervals(t, s, 60.0)
    assert ivs and ivs[0].start_s <= 20 and ivs[0].end_s >= 30
    for w in candidate_windows(ivs, 60.0, 4):
        assert 0 <= w.start_s < w.end_s <= 60.0
    assert motion_intervals(t, np.zeros_like(t), 60.0)[0].end_s == 60.0


def test_queries():
    q = build_queries("Dumbbell Lateral Raise", ("Side Raise",), "return_to_start")
    assert "Lateral Raise exercise demonstration" in q and len(q) == len(set(q))
    assert all('"' not in item for item in q)
    wide = build_queries("Dumbbell Lateral Raise", (), "return_to_start", "front")
    assert any("front view" in x for x in wide) and not any("side view" in x for x in wide)
    assert any("side view" in x for x in build_queries("Squat", (), "return_to_start", "side"))
    assert clean_query('curl -"bad term" form -x') == "curl form"


def test_critic_patches_are_whitelisted_and_replace_only():
    raw = ('{"issues":[{"field":"movementType","value":"hold","from":"repetition","evidence":"static"},'
           '{"field":"secret","value":"x","evidence":"e"},{"field":"completionMode","value":"nope","evidence":"e"}]}')
    issues = parse_issues(raw)
    assert [i["field"] for i in issues] == ["movementType"]
    patched, applied = apply_patches({"movementType": "repetition"}, issues)
    assert patched["movementType"] == "hold" and len(applied) == 1
    assert apply_patches({"movementType": "cyclic"}, issues)[1] == []  # stale ``from``
    assert parse_issues("no json") is None


def test_definition_trust_and_aliases():
    assert is_trusted_definition({"bilateralExecution": True})
    assert not is_trusted_definition({"bilateralExecution": True, "review": {"status": "pending"}})
    assert query_aliases({"youtubeQueryAliases": [" a  b ", "a b", ""]}) == ("a b",)


def person(x, y, h=300.0):
    p = np.zeros((17, 3))
    p[5:17] = [(x, y + h * f, 0.9) for f in np.linspace(0, 1, 12)]
    return p


def test_prefilter_flags_missing_and_multiple_people():
    assert score_window([[] for _ in range(5)], 640, 480).blocking == ("no_person_detected",)
    frames = [[person(300, 50), person(100, 60)] for _ in range(5)]
    assert "multiple_people" in score_window(frames, 640, 480).blocking
