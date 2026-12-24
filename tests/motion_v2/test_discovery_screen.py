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
    assert _screen(monkeypatch, "front", front).ok
    assert _screen(monkeypatch, "side", side).ok
    assert "wrong_view" in _screen(monkeypatch, "side", front).reasons
    assert "wrong_view" in _screen(monkeypatch, "front", side).reasons
    assert _screen(monkeypatch, "either", front).ok and _screen(monkeypatch, "either", side).ok


def test_cropped_feet_and_no_person_fail(monkeypatch):
    def cut(person, _):
        person[list(screen.PAIRS["ankle"]), 2] = 0.1
        return person

    assert "body_not_in_frame" in _screen(monkeypatch, "either", _video(35, cut)).reasons
    bursts, detections = _video(35)
    empty = [[[] for _ in burst] for burst in detections]
    assert _screen(monkeypatch, "either", (bursts, empty)).reasons == ("no_person",)
