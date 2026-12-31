import pytest

from exercise_motion_v2.discovery.model import Budget, ClientError, Source, Window
from exercise_motion_v2.discovery.reply import ReplyError, parse_reply
from exercise_motion_v2.discovery.review import search_sources


class Script:
    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []

    def ask(self, prompt, images, timeout_s):
        self.calls.append(timeout_s)
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


WINDOWS = lambda s: [Window(10 * i, 10 * i + 4) for i in range(6)]  # noqa: E731
run = lambda client, sources, **kw: search_sources(  # noqa: E731
    sources, "lateral_raise", client, kw.pop("windows", WINDOWS), lambda s, w: [], **kw)
S = [Source("a", "Lateral raise tutorial", 300, 1), Source("b", "Other", 300, 0), Source("c", "x", 5000, 2)]  # longer than the review budget allows


def test_parse_reply():
    assert parse_reply('```json\n{"decision":"Accept","reason":"ok"}\n```').decision == "accept"
    for bad in ("nothing", '{"decision":"maybe"}', "{bad}"):
        with pytest.raises(ReplyError):
            parse_reply(bad)


def test_ranking_exclusion_and_accept():
    out = run(Script('{"decision":"reject","reason":"wrong"}', '{"decision":"accept","reason":"good"}'), S)
    assert out.accepted.source.video_id == "b"
    assert out.exclusions == {"c": "duration_out_of_range", "a": "wrong"}


def test_window_attempts_bounded_and_errors_consume_attempts():
    c = Script(ClientError("t"), "junk", '{"decision":"next_window","reason":""}', '{"decision":"next_window"}')
    budget = Budget(window_attempts=4)
    out = run(c, S[:1], budget=budget)
    assert out.accepted is None and len(c.calls) == budget.window_attempts
    assert out.exclusions["a"] == "window_attempts_exhausted"


def test_time_budget_and_timeout_clamp():
    t = iter([0, 0, 0, 170, 170, 181]).__next__
    c = Script('{"decision":"next_window","reason":""}', '{"decision":"next_window","reason":""}')
    out = run(c, S[:1], now=t, budget=Budget(exercise_budget_s=180))
    assert out.stop == "time_budget_exhausted" and c.calls == [180, 10]


def test_unavailable_source_is_excluded():
    def boom(s):
        raise ClientError("gone")
    out = run(Script(), S[:1], windows=boom)
    assert out.exclusions["a"].startswith("source_unavailable")


def test_posture_is_named_and_prompt_splits_identity_from_setup():
    from exercise_motion_v2.contracts import contract_sanity_warnings
    from exercise_motion_v2.discovery.review import build_prompt, posture_is_named

    assert not posture_is_named("ab_wheel_plank")
    assert not posture_is_named("cable_rope_scapular_retraction")
    assert posture_is_named("seated_dumbbell_curl")
    assert posture_is_named("half_kneeling_cable_pulldown")
    assert posture_is_named("incline_bench_press")

    soft = build_prompt("ab_wheel_plank", S[0], Window(0, 4), "Kneel and hold.", posture_strict=False)
    strict = build_prompt("seated_dumbbell_curl", S[0], Window(0, 4), "Sit and curl.", posture_strict=True)
    assert "Setup posture note:" in soft
    assert "Setup posture note:" not in strict

    bad = {"definingAction": "Lie on your side on a flat bench and lower to touch the floor.",
           "motionContext": {"requiredAccessories": [{"name": "Adjustable Bench"}]}}
    good = {"definingAction": "Lie supine on an incline bench with feet planted on the floor.",
            "motionContext": {"requiredAccessories": [{"name": "Adjustable Bench"}]}}
    assert contract_sanity_warnings(bad)
    assert not contract_sanity_warnings(good)


def test_accept_does_not_prepare_another_window():
    def windows(source):
        yield Window(0, 4)
        pytest.fail("unnecessary pose inference after acceptance")

    assert run(Script('{"decision":"accept"}'), S[:1], windows=windows).accepted


def test_frame_preparation_can_exhaust_budget():
    client = Script()
    out = run(client, S[:1], now=iter([0, 1, 181]).__next__, budget=Budget(exercise_budget_s=180))
    assert not client.calls and out.stop == "time_budget_exhausted"


def test_review_prompt_asks_for_the_defined_movement():
    client = Script('{"decision":"accept"}')
    seen = []
    ask = client.ask
    client.ask = lambda prompt, images, timeout_s: seen.append(prompt) or ask(prompt, images, timeout_s)
    run(client, S[:1], contract={"definingAction": "Step out to one side."})
    assert "Step out to one side." in seen[0]
