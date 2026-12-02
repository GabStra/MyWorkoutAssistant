"""Cross-phase toe/material correspondence for the retained woodchopper source.

Regression guard for image-space correspondence, not exact 3D stationarity.
The two full-sole episodes return near the same image position while the heel
lifts in between. Monocular observations alone cannot identify a shared world
material target. Source-hip reach is only a necessary geometric feasibility
check, not proof of a jointly feasible pelvis and both legs.

No thresholds are changed here; these are assertions over retained evidence.
"""
import json
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
_RUNS = ROOT / ".scratch" / "v1542-hhmx-production-authority" / "authority-workspace" / "dumbbell-woodchopper-001-hhmx-mnpw40"
_VIDEO = _RUNS / "input" / "selected_segment.mp4"
_LANDMARKS = _RUNS / "input" / "foot_landmarks" / (
    "7b5d8f941d52099eca0d8dfbec87e59668daf33984c8087e3e5e3e4e195bda40."
    "5134a3aad27a58b9.v3.json")
_EVIDENCE = (ROOT / ".scratch" / "workflow-execution-fix" / "woodchopper-closure"
             / "left-foot-float-evidence" / "observed-ground-fix")
_SEED = _EVIDENCE / "seed_left_bound.json"
_FAILURE_SCOPE = _EVIDENCE / "failure-scope-result.json"

_FIRST = np.arange(0, 15)
_SECOND = np.arange(41, 61)


def _required(*paths):
    missing = [str(path) for path in paths if not path.is_file()]
    if missing:
        pytest.skip("retained source inputs unavailable: " + ", ".join(missing))


def _landmark_pixels(landmarks):
    scale = np.array([landmarks["imageWidth"], landmarks["imageHeight"]], dtype=float)

    def point(frame, joint):
        return np.asarray(frame["joints"][joint]["image"], dtype=float) * scale

    return (
        np.array([point(f, "left_toe") for f in landmarks["frames"]]),
        np.array([point(f, "left_heel") for f in landmarks["frames"]]),
    )


def test_left_toe_image_returns_while_heel_image_lifts_and_returns():
    _required(_LANDMARKS)
    toe, heel = _landmark_pixels(json.loads(_LANDMARKS.read_text()))

    toe_delta = np.linalg.norm(np.median(toe[_SECOND], axis=0) - np.median(toe[_FIRST], axis=0))
    heel_delta = np.linalg.norm(np.median(heel[_SECOND], axis=0) - np.median(heel[_FIRST], axis=0))
    flat_heel = np.median(np.vstack([heel[_FIRST], heel[_SECOND]]), axis=0)
    pivot_heel_lift = float(np.max(np.linalg.norm(heel[15:41] - flat_heel, axis=1)))
    pivot_toe_excursion = float(np.max(np.linalg.norm(toe[15:41] - np.median(toe[_FIRST], axis=0), axis=1)))

    # Image correspondence does not establish exact world material identity.
    assert toe_delta <= 2.5
    assert heel_delta <= 3.0
    # Preserve the observed heel excursion; do not infer depth or exclude relocation.
    assert pivot_heel_lift > 15.0
    assert pivot_toe_excursion <= 12.0


@pytest.mark.skipif(
    not (_VIDEO.is_file() and _LANDMARKS.is_file()),
    reason="retained source video/landmarks unavailable",
)
def test_source_camera_is_static_across_the_pivot():
    cv2 = pytest.importorskip("cv2")
    from exercise_motion_pkg.camera_stability import estimate_background_camera_transform

    landmarks = json.loads(_LANDMARKS.read_text())
    scale = np.array([landmarks["imageWidth"], landmarks["imageHeight"]], dtype=float)
    capture = cv2.VideoCapture(str(_VIDEO))
    try:
        frames = {}
        index = 0
        while True:
            decoded, image = capture.read()
            if not decoded:
                break
            if index in (7, 50):
                frames[index] = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
            index += 1
    finally:
        capture.release()
    assert 7 in frames and 50 in frames

    def mask(frame):
        joints = frame["joints"]
        points = np.asarray([
            np.asarray(v["image"][:2], float) * scale
            for v in joints.values()
            if isinstance(v, dict) and v.get("image") and float(v.get("confidence") or 0.) >= .65
        ])
        lower, upper = points.min(axis=0), points.max(axis=0)
        pad = np.maximum(4., (upper - lower) * .12)
        result = np.full(frames[7].shape, 255, np.uint8)
        cv2.rectangle(result, tuple(np.floor(lower - pad).astype(int)),
                      tuple(np.ceil(upper + pad).astype(int)), 0, -1)
        return result

    response = estimate_background_camera_transform(
        previous_gray=frames[7], current_gray=frames[50],
        previous_mask=mask(landmarks["frames"][7]), current_mask=mask(landmarks["frames"][50]),
        cv2_module=cv2,
    )
    assert response.get("status") == "ok"
    width = float(landmarks["imageWidth"])
    translation_px = max(abs(response["translationXRatio"]), abs(response["translationYRatio"])) * width
    assert translation_px < 0.05
    assert abs(response["rotationDegrees"]) < 0.05
    assert abs(response["logScaleChange"]) < 1e-5


def test_observed_source_hip_can_reach_the_authoritative_second_stance_target():
    _required(_SEED, _FAILURE_SCOPE)
    seed = json.loads(_SEED.read_text())
    scope = json.loads(_FAILURE_SCOPE.read_text())
    names = seed["jointNames"]
    frames = seed["frames"]
    thigh = float(np.linalg.norm(seed["fixedRig"]["offsets"][names.index("left_knee")]))
    shin = float(np.linalg.norm(seed["fixedRig"]["offsets"][names.index("left_ankle")]))
    maximum_reach = thigh + shin

    left_episodes = seed["fixedRig"]["contactFootTracks"]["left"]["episodes"]
    # Both loop-end full-sole stances are stationary on the same support plane.
    assert [ep["regionRole"] for ep in left_episodes] == ["full_sole", "full_sole"]
    assert all(ep["mode"] == "stationary" for ep in left_episodes)
    assert left_episodes[0]["startFrame"] == 0 and left_episodes[1]["endFrame"] == len(frames) - 1
    assert left_episodes[0]["planeOffsetMeters"] == pytest.approx(
        left_episodes[1]["planeOffsetMeters"], abs=1e-9)

    samples = scope["evidence"]["samples"]
    assert samples, "failure scope must contain the unreachable cursors"
    for sample in samples:
        target = np.asarray(sample["ankleTargetMeters"], dtype=float)
        cursor = float(sample["frameCursor"])
        left = int(np.floor(cursor))
        right = min(left + 1, len(frames) - 1)
        alpha = cursor - left
        hip = ((1. - alpha) * np.asarray(frames[left]["sourceJoints"]["left_hip"])
               + alpha * np.asarray(frames[right]["sourceJoints"]["left_hip"]))
        assert np.linalg.norm(target - hip) <= maximum_reach + 1e-9
