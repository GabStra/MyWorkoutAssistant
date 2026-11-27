"""Regression coverage for material-point authority on observed foot patches.

``foot_contact_observation`` emits two very different kinds of foot-patch
contact:

* a *resolved* patch, where the dense forefoot/toe anchor is observed
  stationary (and the ``foot`` joint is that toe marker), and
* an ``ankle_height_support`` fallback, where the forefoot anchor is NOT
  stationary but an independently observed source-pose ankle is. The fallback
  sets ``verticalOnly`` with ``worldHeightResolved: False`` and only proves
  contact presence at the source pose's own loose stationarity (local range
  <= 0.055 body, endpoint <= 0.08 body).

The 5 mm ``observed_foot_patch_stationarity_threshold`` belongs to the resolved
patch. Applying it to the height-only fallback rejects the source's own motion
(measured on the retained woodchopper: 74 mm ankle travel over a 55-frame
source-exact loop). These tests pin that split and that the wider allowance is
still bounded, plus that the pinning repair never invents a world height the
producer reported as unresolved.
"""

import numpy as np
import pytest

from exercise_motion_pkg import bake_and_rank as bake
from exercise_motion_pkg.contact_pinning import pin_stationary_contact_chains

JOINT_NAMES = [
    "head",
    "pelvis",
    "left_hip",
    "left_knee",
    "left_ankle",
    "left_foot",
]

FRAME_COUNT = 12
# head (y=1.8) to foot (y=0.02) -> ~1.78 m body span at rest.
ANKLE_HEIGHT_SOURCE = (
    "exact_visual_contact_and_independent_stationary_ankle_height_only"
)
RESOLVED_TOE_SOURCE = "exact_visual_contact_and_independent_stationary_toe"


def _frames(ankle_dy=None, foot_dy=None, frame_count=FRAME_COUNT):
    frames = []
    for index in range(frame_count):
        ankle = [-0.12, 0.08, 0.0]
        foot = [0.0, 0.02, 0.0]
        if ankle_dy is not None:
            ankle[1] += ankle_dy(index)
        if foot_dy is not None:
            foot[1] += foot_dy(index)
        frames.append({
            "joints": {
                "head": [0.0, 1.8, 0.0],
                "pelvis": [0.0, 1.0, 0.0],
                "left_hip": [0.0, 0.95, 0.0],
                "left_knee": [0.0, 0.5, 0.0],
                "left_ankle": ankle,
                "left_foot": foot,
            }
        })
    return frames


def _payload(frames):
    return {
        "frames": frames,
        "jointNames": JOINT_NAMES,
        "footRestPitchRadians": {"left": 0.0},
        "loop": {"enabled": False},
        "renderFloorY": 0.0,
        "fps": 30.0,
    }


def _contact(source, *, vertical_only, world_height_resolved=None):
    contact = {
        "jointName": "left_foot",
        "supportKind": "observed_foot_patch",
        "contactState": "toe_only",
        "contactMotion": "stationary",
        "surfaceKind": "mat",
        "startFrame": 0,
        "endFrame": FRAME_COUNT - 1,
        "confidence": 1.0,
        "verticalOnly": vertical_only,
        "source": source,
    }
    if world_height_resolved is not None:
        contact["worldHeightResolved"] = world_height_resolved
    return {"contacts": [contact]}


def _body_span(frames):
    return frames[0]["joints"]["head"][1] - frames[0]["joints"]["left_foot"][1]


def _ramp(amplitude, steps):
    return lambda index: amplitude * index / steps


def test_ankle_height_fallback_uses_the_source_allowance_not_five_millimetres():
    """A source-exact ankle pivot travel must not be rejected as a shoe slide."""
    frames = _frames()
    rise = _ramp(0.044 * _body_span(frames), len(frames) - 1)
    for index, frame in enumerate(frames):
        frame["joints"]["left_ankle"][1] += rise(index)
    payload = _payload(frames)
    evidence = _contact(
        ANKLE_HEIGHT_SOURCE, vertical_only=True, world_height_resolved=False
    )

    metrics = bake.source_confirmed_support_stationarity_metrics(payload, evidence)

    assert metrics["evaluated"] is True
    assert metrics["passed"] is True, metrics["rejectionReasons"]
    interval = metrics["sides"]["left"]["intervals"][0]
    assert interval["evaluatedJointName"] == "left_ankle"
    assert interval["stationary"] is True
    # Still a concrete threshold, and the source allowance rather than 5 mm.
    assert interval["supportPlaneRangeRatioThreshold"] == pytest.approx(0.055)


def test_ankle_height_fallback_is_recognised_without_textual_provenance():
    """``worldHeightResolved: False`` alone carries the fallback authority."""
    frames = _frames()
    rise = _ramp(0.044 * _body_span(frames), len(frames) - 1)
    for index, frame in enumerate(frames):
        frame["joints"]["left_ankle"][1] += rise(index)
    payload = _payload(frames)
    evidence = {"contacts": [{
        "jointName": "left_foot",
        "supportKind": "observed_foot_patch",
        "contactState": "toe_only",
        "contactMotion": "stationary",
        "surfaceKind": "mat",
        "startFrame": 0,
        "endFrame": FRAME_COUNT - 1,
        "confidence": 1.0,
        "verticalOnly": True,
        "worldHeightResolved": False,
    }]}

    metrics = bake.source_confirmed_support_stationarity_metrics(payload, evidence)

    assert metrics["passed"] is True, metrics["rejectionReasons"]
    interval = metrics["sides"]["left"]["intervals"][0]
    assert interval["evaluatedJointName"] == "left_ankle"
    assert interval["supportPlaneRangeRatioThreshold"] == pytest.approx(0.055)


def test_resolved_toe_patch_keeps_the_five_millimetre_material_limit():
    """A resolved toe is the foot marker: a 12 mm slide must still be rejected."""
    frames = _frames()
    payload = _payload(frames)
    # 12 mm horizontal slide of the resolved toe inside a 12-frame interval.
    frames[6]["joints"]["left_foot"][0] += 0.012
    evidence = _contact(RESOLVED_TOE_SOURCE, vertical_only=False)

    metrics = bake.source_confirmed_support_stationarity_metrics(payload, evidence)

    assert metrics["evaluated"] is True
    assert metrics["passed"] is False
    assert "left_source_confirmed_support_slides" in metrics["rejectionReasons"]
    interval = metrics["sides"]["left"]["intervals"][0]
    assert interval["supportPlaneRangeRatioThreshold"] == pytest.approx(
        0.005 / metrics["bodySpan"]
    )


def test_ankle_height_allowance_is_bounded():
    """The source allowance is not unbounded: a large pivot slide still fails."""
    frames = _frames()
    rise = _ramp(0.12 * _body_span(frames), len(frames) - 1)  # 0.12 body
    for index, frame in enumerate(frames):
        frame["joints"]["left_ankle"][1] += rise(index)
    payload = _payload(frames)
    evidence = _contact(
        ANKLE_HEIGHT_SOURCE, vertical_only=True, world_height_resolved=False
    )

    metrics = bake.source_confirmed_support_stationarity_metrics(payload, evidence)

    assert metrics["evaluated"] is True
    assert metrics["passed"] is False
    assert "left_source_confirmed_support_slides" in metrics["rejectionReasons"]


def test_ankle_height_allowance_tightens_to_source_full_range_when_present():
    """A source-static ankle must not be allowed the fixed 5.5%-body float.

    The unresolved fallback has no local patch range of its own, so a fixed
    5.5% body allowance (~9 cm) would let a genuinely static source foot drift.
    When the producer measured its own full-range motion
    (``chunkCenterRangeRatio``), the gate must bound the fallback by that
    measurement plus the shared margin, which is strictly tighter for a still
    foot and still passes the source's own articulation.
    """
    frames = _frames()
    rise = _ramp(0.03 * _body_span(frames), len(frames) - 1)  # 3% body drift
    for index, frame in enumerate(frames):
        frame["joints"]["left_ankle"][1] += rise(index)
    payload = _payload(frames)
    contact = _contact(
        ANKLE_HEIGHT_SOURCE, vertical_only=True, world_height_resolved=False
    )

    # Without a measured full range the fixed allowance admits the drift.
    unbounded = bake.source_confirmed_support_stationarity_metrics(
        payload, _contact(
            ANKLE_HEIGHT_SOURCE, vertical_only=True, world_height_resolved=False
        )
    )
    assert unbounded["passed"] is True, unbounded["rejectionReasons"]
    assert unbounded["sides"]["left"]["intervals"][0][
        "supportPlaneRangeRatioThreshold"
    ] == pytest.approx(0.055)

    # A measured source range of 1% body tightens the bound to
    # 0.01 * 1.5 + 0.01 = 0.025, so the same 3% drift now fails.
    contact["feet"] = {"left": {"chunkCenterRangeRatio": 0.01}}
    bounded = bake.source_confirmed_support_stationarity_metrics(payload, contact)
    interval = bounded["sides"]["left"]["intervals"][0]
    assert interval["supportPlaneRangeRatioThreshold"] == pytest.approx(0.025)
    assert bounded["passed"] is False
    assert "left_source_confirmed_support_slides" in bounded["rejectionReasons"]


def test_ankle_height_allowance_never_relaxes_below_fixed_bound():
    """A loose source range must not widen the fallback beyond 5.5% body."""
    frames = _frames()
    payload = _payload(frames)
    contact = _contact(
        ANKLE_HEIGHT_SOURCE, vertical_only=True, world_height_resolved=False
    )
    # 10% body: 0.10 * 1.5 + 0.01 = 0.16, far above the fixed 5.5% bound.
    contact["feet"] = {"left": {"chunkCenterRangeRatio": 0.10}}

    metrics = bake.source_confirmed_support_stationarity_metrics(payload, contact)

    interval = metrics["sides"]["left"]["intervals"][0]
    assert interval["supportPlaneRangeRatioThreshold"] == pytest.approx(0.055)


def test_source_contact_anchor_height_never_floors_an_unresolved_contact():
    """An unresolved anchor keeps its observed height even at the render floor."""
    # Resolved observed-ground contact owns the plane exactly.
    assert bake.source_contact_anchor_height(
        0.2, support_plane_y=0.0, gauge_y=0.0,
        observed_ground=True, unresolved_world_height=False,
    ) == pytest.approx(0.0)
    # Unresolved height is not invented, even when the plane is the render
    # floor: it keeps the observed height plus only the scene gauge.
    assert bake.source_contact_anchor_height(
        0.2, support_plane_y=0.0, gauge_y=0.0,
        observed_ground=True, unresolved_world_height=True,
    ) == pytest.approx(0.2)
    assert bake.source_contact_anchor_height(
        0.2, support_plane_y=0.0, gauge_y=-0.03,
        observed_ground=True, unresolved_world_height=True,
    ) == pytest.approx(0.17)


def test_unresolved_anchor_survives_source_correction_with_render_floor():
    """Integrated guard: the correction must not floor an unresolved anchor.

    With a single ground-labelled fallback contact and no second observed
    ground side, ``observed_ground_support_plane_y`` returns ``renderFloorY``.
    The old correction then overwrote the anchor height with that plane, which
    is exactly the "already-floored anchor" the pinning repair cannot tell
    apart from an observed world height. The observed ankle height here sits
    0.18 m above the floor, so the anchor must keep it.
    """
    frame_count = 8
    frames = []
    for index in range(frame_count):
        frames.append({
            "timeSec": index / 30.0,
            "sourceTimeSec": index / 30.0,
            "joints": {
                "head": [0.0, 1.8, 0.0],
                "pelvis": [0.0, 1.0, 0.0],
                "left_hip": [0.0, 0.95, 0.0],
                "left_knee": [0.0, 0.55, 0.0],
                "left_ankle": [-0.12, 0.20, 0.0],
                "left_foot": [0.0, 0.18, 0.0],
            },
        })
    payload = {
        "frames": frames,
        "jointNames": [
            "head", "pelvis", "left_hip", "left_knee", "left_ankle", "left_foot",
        ],
        "renderFloorY": 0.0,
        "loop": {"enabled": False},
        "fps": 30.0,
        "footRestPitchRadians": {"left": 0.0},
    }
    evidence = _contact(
        ANKLE_HEIGHT_SOURCE, vertical_only=True, world_height_resolved=False
    )
    evidence["contacts"][0]["surfaceKind"] = "ground"

    _corrected, metrics = bake.apply_source_contact_sequence_correction(
        payload, evidence
    )

    intervals = metrics["contactIntervals"]
    assert len(intervals) == 1
    assert intervals[0]["verticalOnly"] is True
    # Observed height preserved, not replaced by renderFloorY (0.0).
    assert intervals[0]["anchor"][1] == pytest.approx(0.18)


def test_unresolved_world_height_pin_keeps_observed_height_not_the_floor():
    """``worldHeightResolved is False`` forbids inventing a support-plane height."""
    heights = [0.20, 0.22, 0.18, 0.20, 0.21, 0.19]
    frames = []
    for foot_y in heights:
        frames.append({
            "joints": {
                "left_hip": [0.0, 0.90, 0.0],
                "left_knee": [0.0, 0.55, 0.0],
                "left_ankle": [-0.12, foot_y, 0.0],
                "left_foot": [0.0, foot_y, 0.0],
            }
        })
    interval = {
        "evaluatedJointName": "left_foot",
        "verticalOnly": True,
        "worldHeightResolved": False,
        "isObservedGroundContact": True,
        "startFrame": 0,
        "endFrame": 5,
        "anchor": [0.0, 0.20, 0.0],
        "confidence": 1.0,
    }

    pin_stationary_contact_chains(
        frames,
        [interval],
        body_span=1.78,
        slide_threshold_ratio=0.002,
        support_plane_y=0.0,
    )

    foot_y = [frame["joints"]["left_foot"][1] for frame in frames]
    # The observed median height is repaired toward, never replaced by the floor.
    assert max(abs(value - 0.20) for value in foot_y) < 0.01
    assert min(foot_y) > 0.1
    # The producer's anchor height is not overwritten with the plane either.
    assert interval["anchor"][1] == pytest.approx(0.20)
