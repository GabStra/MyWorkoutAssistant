import numpy as np

from exercise_motion_v2.discovery import screen


def _person(half_width: float, lift: float) -> np.ndarray:
    """A standing COCO-17 person, ``half_width`` pixels from the midline, wrists raised by ``lift``."""
    person = np.zeros((17, 3))
    person[:, 2] = 0.9
    person[:, :2] = (320, 80)
    for part, y in (("shoulder", 120), ("elbow", 170), ("wrist", 220), ("hip", 220), ("knee", 290), ("ankle", 360)):
        for k, sign in zip(screen.PAIRS[part], (1, -1)):
            raised = lift if part == "wrist" else 0.5 * lift if part == "elbow" else 0
            person[k, :2] = (320 + sign * half_width, y - raised)
    return person


def _video(half_width: float, edit=lambda person, frame: person):
    frames = [np.zeros((400, 640, 3), np.uint8) for _ in range(9)]
    people = [[edit(_person(half_width, 100 * np.sin(np.pi * n / 8)), n)] for n in range(9)]
    return [frames] * 3, [people] * 3


def _screen(monkeypatch, view, video):
    bursts, detections = video
    monkeypatch.setattr(screen, "sample_bursts", lambda path: bursts)
    flat = [frame for burst in detections for frame in burst]
    return screen.screen_video("unused.mp4", view, detect=lambda images: flat)


def test_front_and_side_views_are_told_apart(monkeypatch):
    front, side = _video(35), _video(4)
    front_ok, side_ok = _screen(monkeypatch, "front", front), _screen(monkeypatch, "side", side)
    assert front_ok.ok and side_ok.ok
    # Mismatched views are demoted in score (never hard-rejected) so 3/4 views remain usable.
    side_on_front = _screen(monkeypatch, "side", front)
    front_on_side = _screen(monkeypatch, "front", side)
    assert side_on_front.ok and side_on_front.score < side_ok.score
    assert front_on_side.ok and front_on_side.score < front_ok.score
    assert _screen(monkeypatch, "either", front).ok and _screen(monkeypatch, "either", side).ok


def test_cropped_feet_and_no_person_fail(monkeypatch):
    def cut(person, _):
        person[list(screen.PAIRS["ankle"]), 2] = 0.1
        return person

    assert "body_not_in_frame" in _screen(monkeypatch, "either", _video(35, cut)).reasons
    bursts, detections = _video(35)
    empty = [[[] for _ in burst] for burst in detections]
    assert _screen(monkeypatch, "either", (bursts, empty)).reasons == ("no_person",)


def test_upper_body_allows_cropped_ankles(monkeypatch):
    def cut_legs(person, _):
        person[list(screen.PAIRS["ankle"]) + list(screen.PAIRS["knee"]), 2] = 0.1
        return person

    bursts, detections = _video(35, cut_legs)
    monkeypatch.setattr(screen, "sample_bursts", lambda path: bursts)
    flat = [frame for burst in detections for frame in burst]
    assert screen.screen_video("unused.mp4", "either", moving_regions=("upper_limb",),
                               detect=lambda images: flat).ok
    assert screen.screen_video("unused.mp4", "either", cropped_legs_ok=True,
                               detect=lambda images: flat).ok
    assert "body_not_in_frame" in screen.screen_video("unused.mp4", "either", moving_regions=("lower_limb",),
                                                      detect=lambda images: flat).reasons
    assert screen.allow_cropped_legs({"exerciseName": "Barbell Seated French Press", "primaryMovingRegions": []})
    assert screen.allow_cropped_legs({"exerciseName": "Cable Rope Scapular Retraction", "primaryMovingRegions": []})
    assert not screen.allow_cropped_legs({"exerciseName": "Barbell Back Squat", "primaryMovingRegions": []})
    assert not screen.allow_cropped_legs({"exerciseName": "Dumbbell Split Squat to Overhead Press", "primaryMovingRegions": []})


def test_second_person_respects_swap_rate(monkeypatch):
    base_values = {
        "usable_share": 1.0, "whole_body": 1.0, "limb_visibility": 1.0, "limb_score": 0.9,
        "limb_travel": 0.5, "swap_rate": 0.0, "view_ratio": 0.5, "body_size": 0.7,
        "camera_drift": 0.0, "other_people": 0.9,
    }
    monkeypatch.setattr(screen, "sample_bursts", lambda path: [np.zeros((10, 10, 3), np.uint8)])
    monkeypatch.setattr(screen, "measure", lambda *args, **kwargs: dict(base_values))
    stable = screen.screen_video("unused.mp4", "either", detect=lambda images: [[]])
    assert stable.ok and stable.score < 0.2  # demoted but not hard-rejected when swap_rate == 0.0

    monkeypatch.setattr(screen, "measure", lambda *args, **kwargs: {**base_values, "swap_rate": 0.05})
    assert "second_person" in screen.screen_video("unused.mp4", "either", detect=lambda images: [[]]).reasons

    monkeypatch.setattr(screen, "measure", lambda *args, **kwargs: {**base_values, "swap_rate": None})
    assert "second_person" in screen.screen_video("unused.mp4", "either", detect=lambda images: [[]]).reasons


def test_run_screener_uses_normalized_view_and_cropped_legs(monkeypatch):
    from pathlib import Path
    from exercise_motion_v2.discovery import run

    seen = {}

    def fake_screen(video, view, moving_regions=(), cropped_legs_ok=False):
        seen.update(view=view, moving_regions=moving_regions, cropped_legs_ok=cropped_legs_ok)
        return screen.ScreenResult(True, 0.9, (), {})

    monkeypatch.setattr(screen, "screen_video", fake_screen)
    contract = {
        "exerciseName": "Seated Dumbbell Shoulder Press",
        "primaryMovingRegions": [],
        "startPoseConstraints": {"supportMode": "seated"},
        "motionContext": {"exerciseDefinition": {"motionView": "side"}},
    }
    fn = run.screener(contract)
    assert fn(Path("dummy.mp4")).ok
    assert seen == {"view": "either", "moving_regions": (), "cropped_legs_ok": True}
