import hashlib

import numpy as np

from exercise_motion_pkg.source_visual_contact import (
    SOURCE_VISUAL_CONTACT_POLICY_VERSION,
    VisualContactConfig,
    classify_visible_contact_review,
)

W, H = 200, 200
GROUND_Y = 100.0
FOOT_LENGTH = 25.0


def _sha(index):
    return hashlib.sha256(f"frame-{index}".encode()).hexdigest()


def _boundary(*, x0=50, width=20, clearance_px=2.0, flat_columns=14,
              slope=0.0, heel_right=True):
    """Build a visible bottom boundary with a flat toe/contact run and a heel.

    The heel end clears the ground line by ``clearance_px``. ``flat_columns``
    columns stay on the line, the remaining heel-side columns rise in a short
    rounded ramp, matching a real shoe's visible silhouette.
    """
    columns = np.arange(x0, x0 + width)
    ground = GROUND_Y + slope * (columns - x0)
    y = ground.copy()
    heel_count = width - flat_columns
    if heel_count > 0:
        ramp = np.linspace(0.0, clearance_px, heel_count + 1)[1:]
        if heel_right:
            y[-heel_count:] = ground[-heel_count:] - ramp
        else:
            y[:heel_count] = ground[:heel_count] - ramp[::-1]
    return [[float(x), float(v)] for x, v in zip(columns, y)]


def _foot(*, heel_right=True, **kwargs):
    boundary = _boundary(heel_right=heel_right, **kwargs)
    x0, x1 = boundary[0][0], boundary[-1][0]
    heel_x, toe_x = (x1, x0) if heel_right else (x0, x1)
    return {
        "visible": True,
        "surfaceKind": "ground",
        "bottomBoundary": boundary,
        "heelImagePoint": [heel_x, GROUND_Y],
        "toeImagePoint": [toe_x, GROUND_Y],
        "footLengthPx": FOOT_LENGTH,
    }


def _review(frames, *, calibration_points=None, slope=0.0):
    calibration_points = calibration_points or [
        [50.0, GROUND_Y], [60.0, GROUND_Y], [69.0, GROUND_Y],
        [80.0, GROUND_Y],
    ]
    return {
        "schemaVersion": 1,
        "sourceVideoSha256": "a" * 64,
        "imageWidth": W,
        "imageHeight": H,
        "groundLineCalibration": {
            side: {"points": calibration_points,
                   "provenance": "reviewed_modal_toe_contact"}
            for side in ("left", "right")
        },
        "frames": [{
            "frameIndex": index,
            "timeSeconds": index / 30.0,
            "imageSha256": _sha(index),
            "feet": feet,
        } for index, feet in enumerate(frames)],
    }


def _states(result, side):
    return result["feet"][side]["states"]


def test_flat_contact_is_grounded_lowest_surface_not_full_sole():
    frames = [{"left": _foot(clearance_px=2.0), "right": _foot(clearance_px=2.0)}
              for _ in range(6)]
    result = classify_visible_contact_review(_review(frames))
    assert result["available"] is True
    assert result["policyVersion"] == SOURCE_VISUAL_CONTACT_POLICY_VERSION
    assert _states(result, "left") == ["grounded_lowest_surface"] * 6
    assert _states(result, "right") == ["grounded_lowest_surface"] * 6
    # The contract must never upgrade visible contact to a full sole.
    assert "full_sole" not in _states(result, "left")
    assert result["scope"]["solePitch"] == "unresolved"
    assert "three_d_sole_pitch" in result["scope"]["doesNotClaim"]


def test_clear_visible_heel_clearance_is_toe_only():
    frames = [
        {"left": _foot(clearance_px=2.0), "right": _foot(clearance_px=2.0)},
        {"left": _foot(clearance_px=2.0), "right": _foot(clearance_px=2.0)},
        {"left": _foot(clearance_px=12.0, flat_columns=8),
         "right": _foot(clearance_px=15.0, flat_columns=8)},
        {"left": _foot(clearance_px=12.0, flat_columns=8),
         "right": _foot(clearance_px=15.0, flat_columns=8)},
        {"left": _foot(clearance_px=2.0), "right": _foot(clearance_px=2.0)},
        {"left": _foot(clearance_px=2.0), "right": _foot(clearance_px=2.0)},
    ]
    result = classify_visible_contact_review(_review(frames))
    assert _states(result, "left") == [
        "grounded_lowest_surface", "grounded_lowest_surface",
        "toe_only", "toe_only",
        "grounded_lowest_surface", "grounded_lowest_surface",
    ]
    assert _states(result, "right")[2:4] == ["toe_only", "toe_only"]


def test_airborne_foot_is_rejected_even_with_its_own_flat_profile():
    frames = [
        {"left": _foot(clearance_px=2.0),
         "right": _foot(clearance_px=2.0, x0=50, width=20)},
        {"left": _foot(clearance_px=2.0),
         "right": _foot(clearance_px=2.0, x0=50, width=20)},
        {"left": _foot(clearance_px=2.0),
         "right": {"visible": True, "surfaceKind": "ground",
                   "bottomBoundary":[[50 + i, GROUND_Y - 20.0] for i in range(20)],
                   "heelImagePoint":[69, GROUND_Y - 20.0],
                   "toeImagePoint":[50, GROUND_Y - 20.0],
                   "footLengthPx": FOOT_LENGTH}},
        {"left": _foot(clearance_px=2.0),
         "right": {"visible": True, "surfaceKind": "ground",
                   "bottomBoundary":[[50 + i, GROUND_Y - 20.0] for i in range(20)],
                   "heelImagePoint":[69, GROUND_Y - 20.0],
                   "toeImagePoint":[50, GROUND_Y - 20.0],
                   "footLengthPx": FOOT_LENGTH}},
        {"left": _foot(clearance_px=2.0), "right": _foot(clearance_px=2.0)},
        {"left": _foot(clearance_px=2.0), "right": _foot(clearance_px=2.0)},
    ]
    # Calibration points stay on the real ground, so the airborne foot cannot
    # move the floor to its own altitude.
    result = classify_visible_contact_review(_review(frames))
    assert _states(result, "right")[2:4] == ["airborne", "airborne"]


def test_raised_surface_is_not_promoted_to_ground_contact():
    frames = []
    for _ in range(6):
        raised = _foot(clearance_px=2.0)
        raised["surfaceKind"] = "raised"
        frames.append({"left": _foot(clearance_px=2.0), "right": raised})
    result = classify_visible_contact_review(_review(frames))
    assert _states(result, "right") == ["raised_surface"] * 6


def test_occluded_foot_fails_closed():
    frames = []
    for _ in range(6):
        hidden = _foot(clearance_px=2.0)
        hidden["visible"] = False
        frames.append({"left": _foot(clearance_px=2.0), "right": hidden})
    result = classify_visible_contact_review(_review(frames))
    assert _states(result, "right") == ["occluded"] * 6


def test_relocated_contact_segment_is_not_admitted_as_support():
    frames = []
    for index in range(6):
        shift = index * 6  # 30 px total drift, well beyond the 6.25 px bound.
        frames.append({
            "left": _foot(clearance_px=2.0, x0=50 + shift),
            "right": _foot(clearance_px=2.0),
        })
    result = classify_visible_contact_review(_review(frames))
    segments = result["feet"]["left"]["segments"]
    assert segments and all(segment["admitted"] is False for segment in segments)
    assert segments[0]["rejectionReasons"] == ["contact_relocation"]
    # Per-frame visible contact stays honest; only the stationary span is
    # refused, because a translated flat contact is not a fixed plant.
    assert _states(result, "left") == ["grounded_lowest_surface"] * 6
    assert all(frame["supportSpanAdmitted"] is False
               for frame in result["feet"]["left"]["frames"])


def test_contract_is_viewpoint_independent_for_both_camera_angles():
    # Front view: horizontal ground line, heel toward image-right.
    front_frames = [
        {"left": _foot(heel_right=False, clearance_px=2.0),
         "right": _foot(heel_right=True, clearance_px=2.0)},
        {"left": _foot(heel_right=False, clearance_px=12.0, flat_columns=8),
         "right": _foot(heel_right=True, clearance_px=12.0, flat_columns=8)},
        {"left": _foot(heel_right=False, clearance_px=2.0),
         "right": _foot(heel_right=True, clearance_px=2.0)},
        {"left": _foot(heel_right=False, clearance_px=2.0),
         "right": _foot(heel_right=True, clearance_px=2.0)},
    ]
    # Side view: sloped ground line and both heel ends mirrored to image-left.
    slope = 0.18
    calibration = [[50.0, GROUND_Y], [69.0, GROUND_Y + slope * 19],
                   [90.0, GROUND_Y + slope * 40], [110.0, GROUND_Y + slope * 60]]
    side_frames = [
        {"left": _foot(heel_right=False, clearance_px=2.0, slope=slope),
         "right": _foot(heel_right=False, clearance_px=2.0, slope=slope)},
        {"left": _foot(heel_right=False, clearance_px=12.0, flat_columns=8, slope=slope),
         "right": _foot(heel_right=False, clearance_px=12.0, flat_columns=8, slope=slope)},
        {"left": _foot(heel_right=False, clearance_px=2.0, slope=slope),
         "right": _foot(heel_right=False, clearance_px=2.0, slope=slope)},
        {"left": _foot(heel_right=False, clearance_px=2.0, slope=slope),
         "right": _foot(heel_right=False, clearance_px=2.0, slope=slope)},
    ]
    front = classify_visible_contact_review(_review(front_frames))
    side = classify_visible_contact_review(
        _review(side_frames, calibration_points=calibration))
    for side_name in ("left", "right"):
        assert _states(front, side_name)[1] == "toe_only"
        assert _states(side, side_name)[1] == "toe_only"
        # The mirrored heel end must not flip the grounded/toe classification.
        assert _states(side, side_name)[0] == "grounded_lowest_surface"


def test_missing_independent_ground_line_calibration_fails_closed():
    frames = [{"left": _foot(), "right": _foot()} for _ in range(6)]
    review = _review(frames)
    review.pop("groundLineCalibration")
    result = classify_visible_contact_review(review)
    assert _states(result, "left") == ["unknown"] * 6
    assert result["feet"]["left"]["calibration"]["reason"] == (
        "missing_independent_ground_line_calibration")


def test_ground_line_residual_guard_rejects_scattered_calibration():
    frames = [{"left": _foot(), "right": _foot()} for _ in range(6)]
    scattered = [[50.0, GROUND_Y], [60.0, GROUND_Y + 30.0],
                 [70.0, GROUND_Y - 25.0], [80.0, GROUND_Y + 12.0]]
    result = classify_visible_contact_review(
        _review(frames, calibration_points=scattered))
    assert _states(result, "left") == ["unknown"] * 6
    assert result["feet"]["left"]["calibration"]["reason"] == (
        "ground_line_residual_exceeds_bound")


def test_frame_binding_shape_is_required():
    frames = [{"left": _foot(), "right": _foot()} for _ in range(6)]
    review = _review(frames)
    review["frames"][0]["imageSha256"] = "not-a-sha"
    result = classify_visible_contact_review(review)
    assert result["available"] is False
    assert result["reason"] == "unbound_review_frame"
