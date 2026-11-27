"""Regression coverage for exact ankle-height provenance in the source-confirmed
support stationarity gate.

Pins the current change in ``bake_and_rank``:
``source_contact_intervals_from_evidence`` preserves the contact ``source``
provenance on every emitted interval, and
``source_confirmed_support_stationarity_metrics`` measures the *ankle* only
when that provenance is exactly
``"exact_visual_contact_and_independent_stationary_ankle_height_only"``
together with ``verticalOnly``. Missing or other provenance must stay on the
strict toe path (material sampler when the patch is toe-only). A merged
evidence set with distinct provenance values must keep each interval on its
own anchor; the provenance must not leak across intervals.
"""

import numpy as np
import pytest

from exercise_motion_pkg import bake_and_rank as bake
from exercise_motion_pkg import foot_geometry

ANKLE_HEIGHT_PROVENANCE = (
    "exact_visual_contact_and_independent_stationary_ankle_height_only"
)
STATIONARY_TOE_PROVENANCE = "exact_visual_contact_and_independent_stationary_toe"

JOINT_NAMES = [
    "head",
    "pelvis",
    "left_hip",
    "left_knee",
    "left_ankle",
    "left_foot",
]

FRAME_COUNT = 12


def _frames(
    *,
    ankle_y=None,
    foot_path=None,
    frame_count: int = FRAME_COUNT,
) -> list[dict]:
    """Standing skeleton with scripted ankle/foot tracks for decoy evidence.

    ``ankle_y=None`` keeps the ankle perfectly still; a callable returns its
    ``[x, y, z]`` per frame index. ``foot_path`` does the same for the foot
    landmark, which must not influence an exact ankle-height interval.
    """
    frames = []
    for index in range(frame_count):
        ankle = list([-0.12, 0.08, 0.0]) if ankle_y is None else list(ankle_y(index))
        foot = list([0.0, 0.02, 0.0]) if foot_path is None else list(foot_path(index))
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


def _payload(frames: list[dict]) -> dict:
    return {
        "frames": frames,
        "jointNames": JOINT_NAMES,
        "footRestPitchRadians": {"left": 0.0},
        "loop": {"enabled": False},
        "renderFloorY": 0.0,
        "fps": 30.0,
    }


def _patch_contact(
    *,
    source=None,
    vertical_only=True,
    joint_name="left_foot",
    start_frame=0,
    end_frame=FRAME_COUNT - 1,
    contact_state="toe_only",
) -> dict:
    contact = {
        "jointName": joint_name,
        "supportKind": "observed_foot_patch",
        "contactState": contact_state,
        "contactMotion": "stationary",
        "verticalOnly": vertical_only,
        "surfaceKind": "mat",
        "startFrame": start_frame,
        "endFrame": end_frame,
        "confidence": 1.0,
    }
    if source is not None:
        contact["source"] = source
    return contact


def _evidence(contacts: list[dict]) -> dict:
    return {"contacts": contacts}


class _PlantedToeSampler:
    """Sampler stub returning a still material toe; records every call."""

    def __init__(self, frame_count: int = FRAME_COUNT):
        self.calls = 0
        self._toe = np.asarray(
            [[0.05, 0.02, 0.0] for _ in range(frame_count)], dtype=float
        )

    def __call__(self, payload, cursors, *, points=None):
        self.calls += 1
        return {"left": {"toe": self._toe}}


@pytest.fixture()
def planted_sampler(monkeypatch):
    sampler = _PlantedToeSampler()
    monkeypatch.setattr(
        foot_geometry, "sample_material_foot_points", sampler
    )
    return sampler


def _left_interval(metrics: dict, index: int = 0) -> dict:
    return metrics["sides"]["left"]["intervals"][index]


def test_intervals_preserve_contact_source_provenance():
    """source_contact_intervals_from_evidence carries source through verbatim."""
    contacts = [
        _patch_contact(source=ANKLE_HEIGHT_PROVENANCE, start_frame=0, end_frame=5),
        _patch_contact(source=STATIONARY_TOE_PROVENANCE, start_frame=6, end_frame=11),
        _patch_contact(start_frame=0, end_frame=5),  # no provenance at all
    ]
    intervals = bake.source_contact_intervals_from_evidence(
        _evidence(contacts), frame_count=FRAME_COUNT
    )

    assert len(intervals) == 3
    assert [interval["source"] for interval in intervals] == [
        ANKLE_HEIGHT_PROVENANCE,
        STATIONARY_TOE_PROVENANCE,
        None,
    ], "distinct provenance must survive normalization without merging or leaking"


def test_exact_ankle_provenance_measures_stationary_ankle_despite_vertical_slide_of_foot(planted_sampler):
    """With exact provenance the anchor is the ankle: still ankle y passes even
    when the foot landmark lifts through the interval and a planted material
    toe is available."""
    frames = _frames(
        foot_path=lambda index: [0.0, 0.02 + 0.04 * index, 0.0]
    )
    payload = _payload(frames)
    evidence = _evidence([_patch_contact(source=ANKLE_HEIGHT_PROVENANCE)])

    metrics = bake.source_confirmed_support_stationarity_metrics(payload, evidence)

    assert metrics["evaluated"] is True
    assert metrics["passed"] is True, metrics["rejectionReasons"]
    interval = _left_interval(metrics)
    assert interval["source"] == ANKLE_HEIGHT_PROVENANCE
    assert interval["evaluatedJointName"] == "left_ankle", (
        "exact ankle-height provenance must evaluate the ankle itself"
    )
    assert interval["stationary"] is True
    assert planted_sampler.calls == 0, (
        "the material toe sampler must not run for an exact ankle-height interval"
    )


def test_exact_ankle_provenance_fails_on_real_ankle_vertical_drift(planted_sampler):
    """The verdict tracks actual ankle vertical movement: a rising ankle fails
    even though the planted material-toe sampler would have passed."""
    frames = _frames(ankle_y=lambda index: [-0.12, 0.08 + 0.03 * index, 0.0])
    payload = _payload(frames)
    evidence = _evidence([_patch_contact(source=ANKLE_HEIGHT_PROVENANCE)])

    metrics = bake.source_confirmed_support_stationarity_metrics(payload, evidence)

    assert metrics["evaluated"] is True
    assert metrics["passed"] is False
    assert "left_source_confirmed_support_slides" in metrics["rejectionReasons"]
    interval = _left_interval(metrics)
    assert interval["evaluatedJointName"] == "left_ankle"
    assert interval["stationary"] is False
    assert interval["verticalRangeRatio"] > interval["supportPlaneRangeRatioThreshold"]
    assert planted_sampler.calls == 0


def test_exact_ankle_provenance_on_ankle_joint_skips_foot_proxy_swap(planted_sampler):
    """A jointName ending in _ankle keeps the ankle anchor; the pre-existing
    foot-proxy swap must not steal it while the foot landmark slides upward."""
    frames = _frames(
        foot_path=lambda index: [0.0, 0.02 + 0.04 * index, 0.0]
    )
    payload = _payload(frames)
    evidence = _evidence(
        [_patch_contact(source=ANKLE_HEIGHT_PROVENANCE, joint_name="left_ankle")]
    )

    metrics = bake.source_confirmed_support_stationarity_metrics(payload, evidence)

    assert metrics["evaluated"] is True
    assert metrics["passed"] is True, metrics["rejectionReasons"]
    interval = _left_interval(metrics)
    assert interval["sourceJointName"] == "left_ankle"
    assert interval["evaluatedJointName"] == "left_ankle"
    assert interval["stationary"] is True
    assert planted_sampler.calls == 0


@pytest.mark.parametrize(
    "contact_overrides",
    [
        # Missing provenance: strict toe path (material sampler).
        {},
        # The other exact provenance is not the ankle-height claim.
        {"source": STATIONARY_TOE_PROVENANCE},
        # Right provenance without verticalOnly stays on the strict toe path.
        {"source": ANKLE_HEIGHT_PROVENANCE, "vertical_only": False},
    ],
    ids=["missing_source", "stationary_toe_source", "ankle_source_without_vertical_only"],
)
def test_non_ankle_height_provenance_keeps_strict_material_toe_path(
    planted_sampler, contact_overrides
):
    """Only exact provenance *and* verticalOnly may redirect to the ankle; every
    other combination keeps the toe-only material-sampling behavior."""
    vertical_only = contact_overrides.pop("vertical_only", True)
    frames = _frames()
    payload = _payload(frames)
    evidence = _evidence(
        [_patch_contact(vertical_only=vertical_only, **contact_overrides)]
    )

    metrics = bake.source_confirmed_support_stationarity_metrics(payload, evidence)

    assert metrics["evaluated"] is True
    assert metrics["passed"] is True, metrics["rejectionReasons"]
    interval = _left_interval(metrics)
    assert planted_sampler.calls == 1, (
        "toe-only patches without ankle-height authority must material-sample"
    )
    assert interval["evaluatedJointName"] == "left_material_toe"
    assert interval["stationary"] is True


def test_merged_distinct_provenance_evaluates_each_interval_on_its_own_anchor(planted_sampler):
    """One side with two adjacent patch runs of different provenance keeps each
    interval independent: the ankle-height run measures the ankle, the ordinary
    toe run keeps the strict material-toe path."""
    frames = _frames(
        ankle_y=lambda index: [-0.12, 0.08, 0.0],
        # Foot landmark rises during the first run; neither interval should
        # measure it (first uses ankle, second uses the material toe).
        foot_path=lambda index: [0.0, 0.02 + 0.05 * index, 0.0],
    )
    payload = _payload(frames)
    evidence = _evidence([
        _patch_contact(source=ANKLE_HEIGHT_PROVENANCE, start_frame=0, end_frame=5),
        _patch_contact(
            source="observed_heel_and_forefoot",
            vertical_only=False,
            start_frame=6,
            end_frame=11,
        ),
    ])

    metrics = bake.source_confirmed_support_stationarity_metrics(payload, evidence)

    assert metrics["evaluated"] is True
    assert metrics["passed"] is True, metrics["rejectionReasons"]
    intervals = metrics["sides"]["left"]["intervals"]
    assert len(intervals) == 2
    assert intervals[0]["source"] == ANKLE_HEIGHT_PROVENANCE
    assert intervals[1]["source"] == "observed_heel_and_forefoot"
    assert intervals[0]["evaluatedJointName"] == "left_ankle"
    assert intervals[1]["evaluatedJointName"] == "left_material_toe"
    assert all(interval["stationary"] for interval in intervals)
    assert planted_sampler.calls == 1, (
        "material sampling is attempted once and only for the ordinary toe run"
    )
