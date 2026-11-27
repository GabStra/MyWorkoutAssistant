"""Regression coverage for the toe-only observed-foot-patch material sampling seam
inside ``bake_and_rank.source_confirmed_support_stationarity_metrics``.

Pins the narrow change that, without a serialized ``fixedRig``, the gate hands the
raw candidate keyframe points to ``foot_geometry.sample_material_foot_points`` so
the stationarity decision measures the rendered material toe instead of silently
falling back to the foot joint. With a ``fixedRig`` the override stays absent so
rig playback sampling is preserved, and an unusable material result falls back to
the prior joint-sample evaluation without the candidate stack corrupting or
crashing that measurement.
"""

import math

import numpy as np
import pytest

from exercise_motion_pkg import bake_and_rank as bake
from exercise_motion_pkg import foot_geometry

JOINT_NAMES = [
    "head",
    "pelvis",
    "left_hip",
    "left_knee",
    "left_ankle",
    "left_foot",
]


def _planted_frames(frame_count: int = 12) -> list[dict]:
    """Standing pose held perfectly still; every foot landmark is planted."""
    return [
        {
            "joints": {
                "head": [0.0, 1.8, 0.0],
                "pelvis": [0.0, 1.0, 0.0],
                "left_hip": [0.0, 0.95, 0.0],
                "left_knee": [0.0, 0.5, 0.0],
                "left_ankle": [-0.12, 0.08, 0.0],
                "left_foot": [0.0, 0.02, 0.0],
            }
        }
        for _ in range(frame_count)
    ]


def _toe_only_patch_evidence(frame_count: int) -> dict:
    return {
        "contacts": [
            {
                "jointName": "left_foot",
                "supportKind": "observed_foot_patch",
                "contactState": "toe_only",
                "contactMotion": "stationary",
                "surfaceKind": "mat",
                "startFrame": 0,
                "endFrame": frame_count - 1,
                "confidence": 1.0,
            }
        ]
    }


def _motion_payload(frames: list[dict]) -> dict:
    return {
        "frames": frames,
        "jointNames": JOINT_NAMES,
        "footRestPitchRadians": {"left": 0.0},
        "loop": {"enabled": False},
        "renderFloorY": 0.0,
        "fps": 30.0,
    }


class _SamplerSpy:
    """Records every sampler call and returns a canned material result."""

    def __init__(self, result=None):
        self.calls: list[dict] = []
        self._result = result

    def __call__(self, payload, cursors, *, points=None):
        self.calls.append({"payload": payload, "cursors": cursors, "points": points})
        return self._result(payload, cursors, points) if callable(self._result) else self._result


def test_missing_fixed_rig_sends_raw_candidate_points_to_material_sampler(monkeypatch):
    """No fixedRig: the sampler receives the actual candidate keyframe stack."""
    frames = _planted_frames()
    payload = _motion_payload(frames)
    evidence = _toe_only_patch_evidence(len(frames))
    real_sampler = foot_geometry.sample_material_foot_points
    calls: list[dict] = []

    def recording(payload_arg, cursors, *, points=None):
        calls.append({"payload": payload_arg, "cursors": cursors, "points": points})
        return real_sampler(payload_arg, cursors, points=points)

    monkeypatch.setattr(foot_geometry, "sample_material_foot_points", recording)

    metrics = bake.source_confirmed_support_stationarity_metrics(payload, evidence)

    assert len(calls) == 1, "material sampling is attempted exactly once per evaluation"
    expected_candidates = np.asarray(
        [[frame["joints"][name] for name in JOINT_NAMES] for frame in frames],
        dtype=float,
    )
    assert calls[0]["points"] is not None, (
        "without fixedRig the sampler must receive explicit candidate points"
    )
    np.testing.assert_allclose(calls[0]["points"], expected_candidates)
    assert calls[0]["cursors"] == list(range(len(frames)))
    assert calls[0]["payload"] is payload

    assert metrics["evaluated"] is True
    assert metrics["passed"] is True
    interval = metrics["sides"]["left"]["intervals"][0]
    assert interval["evaluatedJointName"] == "left_material_toe"
    assert interval["evaluated"] is True
    assert interval["stationary"] is True
    assert interval["sampleCount"] == len(frames)


def test_gate_measures_material_toe_drift_even_when_foot_joint_is_planted(monkeypatch):
    """A planted joint track must not mask skating material toes."""
    frames = _planted_frames()
    payload = _motion_payload(frames)
    evidence = _toe_only_patch_evidence(len(frames))
    # Joint landmarks stay perfectly still (joint-based evaluation would pass),
    # while the sampled material toe slides half a metre along x.
    sliding_toe = np.asarray(
        [[0.05 * index, 0.02, 0.0] for index in range(len(frames))], dtype=float
    )
    spy = _SamplerSpy(result={"left": {"toe": sliding_toe}})
    monkeypatch.setattr(foot_geometry, "sample_material_foot_points", spy)

    metrics = bake.source_confirmed_support_stationarity_metrics(payload, evidence)

    assert len(spy.calls) == 1
    assert spy.calls[0]["points"] is not None
    assert metrics["evaluated"] is True
    assert metrics["passed"] is False
    assert "left_source_confirmed_support_slides" in metrics["rejectionReasons"]
    interval = metrics["sides"]["left"]["intervals"][0]
    assert interval["evaluatedJointName"] == "left_material_toe"
    assert interval["stationary"] is False
    body_span = metrics["bodySpan"]
    assert interval["rangeRatio"] == pytest.approx(
        math.sqrt(
            sum(
                (float(np.max(sliding_toe[:, axis]) - np.min(sliding_toe[:, axis]))) ** 2
                for axis in range(3)
            )
        )
        / body_span
    )
    assert interval["rangeRatio"] > interval["rangeRatioThreshold"]


def test_fixed_rig_path_passes_no_candidate_override(monkeypatch):
    """With a serialized fixedRig the rig-sampling path stays untouched (points=None)."""
    frames = _planted_frames()
    payload = _motion_payload(frames)
    payload["fixedRig"] = {"jointNames": JOINT_NAMES, "tracks": {}}
    evidence = _toe_only_patch_evidence(len(frames))
    planted_toe = np.asarray(
        [[0.0, 0.02, 0.0] for _ in range(len(frames))], dtype=float
    )
    spy = _SamplerSpy(result={"left": {"toe": planted_toe}})
    monkeypatch.setattr(foot_geometry, "sample_material_foot_points", spy)

    metrics = bake.source_confirmed_support_stationarity_metrics(payload, evidence)

    assert len(spy.calls) == 1
    assert spy.calls[0]["points"] is None, (
        "fixedRig payloads must not receive the raw-candidate override"
    )
    assert spy.calls[0]["cursors"] == list(range(len(frames)))
    interval = metrics["sides"]["left"]["intervals"][0]
    assert interval["evaluatedJointName"] == "left_material_toe"
    assert interval["stationary"] is True
    assert metrics["passed"] is True


def test_unusable_material_result_falls_back_to_joint_samples(monkeypatch):
    """A failed material sample preserves the prior joint-point fallback.

    Without a fixedRig the gate hands the raw candidate keyframe stack to the
    sampler, but when the sampler still yields nothing usable the evaluation
    must continue on the joint samples captured before sampling instead of
    crashing on, or measuring, the candidate stack itself.
    """
    frames = _planted_frames()
    payload = _motion_payload(frames)
    evidence = _toe_only_patch_evidence(len(frames))
    spy = _SamplerSpy(result=None)
    monkeypatch.setattr(foot_geometry, "sample_material_foot_points", spy)

    metrics = bake.source_confirmed_support_stationarity_metrics(payload, evidence)

    assert len(spy.calls) == 1
    expected_candidates = np.asarray(
        [[frame["joints"][name] for name in JOINT_NAMES] for frame in frames],
        dtype=float,
    )
    np.testing.assert_allclose(spy.calls[0]["points"], expected_candidates)
    assert metrics["evaluated"] is True
    assert metrics["passed"] is True
    interval = metrics["sides"]["left"]["intervals"][0]
    assert interval["evaluatedJointName"] == "left_foot", (
        "unusable material results must evaluate the joint track, not the candidate stack"
    )
    assert interval["evaluated"] is True
    assert interval["stationary"] is True
    assert interval["sampleCount"] == len(frames)


def test_raising_sampler_on_fixed_rig_falls_back_without_candidate_override(monkeypatch):
    """A raising sampler on the fixedRig path keeps no override and joint fallback."""
    frames = _planted_frames()
    payload = _motion_payload(frames)
    payload["fixedRig"] = {"contactFootTracks": {"version": 2}}
    evidence = _toe_only_patch_evidence(len(frames))

    def raising(payload_arg, cursors, *, points=None):
        raise ValueError("malformed rig")

    spy = _SamplerSpy(result=raising)
    monkeypatch.setattr(foot_geometry, "sample_material_foot_points", spy)

    metrics = bake.source_confirmed_support_stationarity_metrics(payload, evidence)

    assert len(spy.calls) == 1
    assert spy.calls[0]["points"] is None, (
        "the fixedRig seam must not be handed raw candidate points"
    )
    assert metrics["evaluated"] is True
    assert metrics["passed"] is True
    interval = metrics["sides"]["left"]["intervals"][0]
    assert interval["evaluatedJointName"] == "left_foot"
    assert interval["evaluated"] is True
    assert interval["stationary"] is True
