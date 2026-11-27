"""VerticalOnly contacts carry height authority only.

Regression for the completeness gap where the rigid yaw/translation track and
the RMS improvement decision consumed the unobserved horizontal deltas of
height-only contacts, fabricating scene-wide yaw and deciding improvement on
genuine travel (controlled replay 2026-11-22: an all-verticalOnly stance
produced a 12.03-degree yaw track and 41.7 mm of invented pelvis translation,
identical to the fully-observed control).
"""

import copy
import math

import pytest

from exercise_motion_pkg import bake_and_rank as bake
from exercise_motion_pkg.bake_and_rank import apply_source_contact_sequence_correction

FRAME_COUNT = 16
JOINT_NAMES = ["pelvis", "left_ankle", "left_foot", "right_ankle", "right_foot"]
DRIFT_PER_FRAME = -0.003


def _synthetic_payload(vertical_only, *, pelvis_wobble=False):
    frames = []
    for index in range(FRAME_COUNT):
        theta = 0.015 * index
        cos, sin = math.cos(theta), math.sin(theta)
        drift = DRIFT_PER_FRAME * index
        joints = {}
        wobble_x = 0.1 * math.sin(math.pi * index / 15) if pelvis_wobble else 0.0
        joints["pelvis"] = [wobble_x, 1.0 + drift, 0.2]
        for offset_x, side in ((-0.15, "left"), (0.15, "right")):
            joints[f"{side}_ankle"] = [cos * offset_x, 0.1 + drift, -sin * offset_x]
            joints[f"{side}_foot"] = [cos * offset_x, 0.05 + drift, -sin * offset_x]
        frames.append({
            "frameIndex": index, "timeSec": index / 30, "sourceTimeSec": index / 30,
            "joints": joints,
        })
    contacts = [
        {
            "jointName": f"{side}_foot", "startFrame": 0, "endFrame": FRAME_COUNT - 1,
            "confidence": 1.0, "supportKind": "foot", "contactMotion": "stationary",
            "verticalOnly": vertical_only,
        }
        for side in ("left", "right")
    ]
    if pelvis_wobble:
        contacts.append({
            "jointName": "pelvis", "startFrame": 0, "endFrame": FRAME_COUNT - 1,
            "confidence": 1.0, "supportKind": "contact", "contactMotion": "stationary",
            "verticalOnly": True,
        })
    payload = {"fps": 30, "jointNames": JOINT_NAMES, "frames": frames}
    return payload, {"contacts": contacts}


def test_height_only_contacts_never_drive_yaw_or_horizontal_translation():
    payload, evidence = _synthetic_payload(True)
    corrected, metrics = apply_source_contact_sequence_correction(
        copy.deepcopy(payload), evidence,
    )
    assert metrics["applied"], metrics["reason"]
    # The rotation-like horizontal travel was never observed: it is real
    # movement, so no yaw and no horizontal translation may be invented.
    assert metrics["yawTrackDegrees"] == []
    for translation in metrics["translationTrack"]:
        assert translation[0] == pytest.approx(0.0, abs=1e-9)
        assert translation[2] == pytest.approx(0.0, abs=1e-9)
    for index, frame in enumerate(corrected["frames"]):
        original = payload["frames"][index]["joints"]["left_foot"]
        repaired = frame["joints"]["left_foot"]
        assert repaired[0] == pytest.approx(original[0], abs=1e-9)
        assert repaired[2] == pytest.approx(original[2], abs=1e-9)
    # The observed height drift is still corrected upward at the late frames.
    # The translation-only path preserves the first-active-frame origin (the
    # bake owns absolute placement; only relative drift is contact-owned), so
    # the last frame is lifted by exactly the accumulated drift it gained
    # since frame 0.
    expected_lift = -DRIFT_PER_FRAME * (FRAME_COUNT - 1)
    late_lift = (
        corrected["frames"][-1]["joints"]["left_foot"][1]
        - payload["frames"][-1]["joints"]["left_foot"][1]
    )
    assert late_lift == pytest.approx(expected_lift, abs=1e-6)


def test_fully_observed_contacts_keep_horizontal_authority():
    payload, evidence = _synthetic_payload(False)
    _, metrics = apply_source_contact_sequence_correction(copy.deepcopy(payload), evidence)
    yaw_track = metrics["yawTrackDegrees"]
    assert yaw_track
    # Mid-clip the track must counter the accumulated 0.015 rad/frame rotation.
    assert yaw_track[8] == pytest.approx(-math.degrees(0.015 * 8), abs=1.5)
    assert metrics["applied"]


def test_height_only_extra_contact_does_not_perturb_observed_yaw_track():
    control_payload, control_evidence = _synthetic_payload(False)
    _, control_metrics = apply_source_contact_sequence_correction(
        copy.deepcopy(control_payload), control_evidence,
    )
    payload, evidence = _synthetic_payload(False, pelvis_wobble=True)
    _, metrics = apply_source_contact_sequence_correction(copy.deepcopy(payload), evidence)
    assert metrics["yawTrackDegrees"] == pytest.approx(
        control_metrics["yawTrackDegrees"], abs=0.1,
    )


def test_yaw_solver_treats_height_only_constraints_as_vertical_authority_only():
    anchors = [[-0.2, 0.0, 0.0], [0.2, 0.0, 0.0]]

    def rotated(angle, anchor):
        cos, sin = math.cos(angle), math.sin(angle)
        return [cos * anchor[0] + sin * anchor[2], anchor[1],
                -sin * anchor[0] + cos * anchor[2]]

    observed = [(1.0, anchor, rotated(0.12, anchor), (0, 1, 2)) for anchor in anchors]
    height_only = [(1.0, list(anchor), rotated(0.12, anchor), (1,)) for anchor in anchors]
    legacy = [(1.0, anchor, rotated(0.12, anchor)) for anchor in anchors]
    with_observed = bake._solve_yaw_translation_track(
        {0: [(1.0, anchor, list(anchor), (0, 1, 2)) for anchor in anchors], 2: observed},
        3, 1.0,
    )
    mixed = bake._solve_yaw_translation_track(
        {0: [(1.0, anchor, list(anchor), (0, 1, 2)) for anchor in anchors],
         2: observed + height_only},
        3, 1.0,
    )
    legacy_result = bake._solve_yaw_translation_track({0: legacy, 2: legacy}, 3, 1.0)
    only_height = bake._solve_yaw_translation_track(
        {0: [(1.0, anchor, list(anchor), (1,)) for anchor in anchors], 2: height_only},
        3, 1.0,
    )
    assert with_observed is not None and mixed is not None and legacy_result is not None
    # No horizontally observed anchor pair: the rotation is unsolvable.
    assert only_height is None
    assert mixed[0] == pytest.approx(with_observed[0], abs=1e-9)
    for index, translation in enumerate(mixed[1]):
        assert translation[0] == pytest.approx(with_observed[1][index][0], abs=1e-9)
        assert translation[2] == pytest.approx(with_observed[1][index][2], abs=1e-9)
