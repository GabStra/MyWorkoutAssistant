import copy
import math
from types import SimpleNamespace

import pytest

from exercise_motion_pkg import bake_and_rank as bake
from exercise_motion_pkg import wave_pipeline as wave
from exercise_motion_pkg.artifact_state import (
    CYCLIC_REBAKE, FULL_CLIP_BAKE, build_artifact_state, baked_payload_identity,
)
from exercise_motion_pkg.contact_pinning import (
    apply_surface_support_anchor,
    pin_stationary_contact_chains,
)


def test_contact_corrected_cycle_rebinds_full_clip_lineage_to_materialized_source_interval():
    parent_frames = [
        {"sourceFrameIndex": index, "sourceTimeSec": index / 3., "timeSec": index / 3.,
         "joints": {"pelvis": [0., float(index), 0.]}}
        for index in range(10)
    ]
    parent = {
        "jointNames": ["pelvis"], "frames": parent_frames, "frameCount": 10,
        "fps": 3.,
        "loop": {"enabled": False, "sourceStartFrame": 0, "sourceEndFrame": 9,
                 "sourceStartTimeSec": 0., "sourceEndTimeSec": 3.},
    }
    child_frames = copy.deepcopy(parent_frames[2:8])
    child = {
        "jointNames": ["pelvis"], "frames": child_frames, "frameCount": len(child_frames),
        "fps": 3.,
        "loop": {"enabled": True, "sourceStartFrame": 2, "sourceEndFrame": 7,
                 "sourceStartTimeSec": 2 / 3., "sourceEndTimeSec": 7 / 3.,
                 "startFrame": 0, "endFrame": 5},
    }

    evidence = bake.corrected_contact_selection_lineage(
        parent_selection_evidence={"fullClipBake": baked_payload_identity(parent)},
        movement_payload=child,
        selection_class=FULL_CLIP_BAKE,
        source_parent_payload=parent,
    )
    state = build_artifact_state(
        artifact_class=CYCLIC_REBAKE,
        selection_class=FULL_CLIP_BAKE,
        required_class=CYCLIC_REBAKE,
        selection_evidence={**evidence, "cyclicRebake": baked_payload_identity(child)},
    )

    assert evidence["cycleSelection"]["interval"]["startFrame"] == 2
    assert evidence["cycleSelection"]["interval"]["endFrame"] == 7
    assert child["loop"]["sourceStartFrame"] == 2
    assert child["loop"]["sourceEndFrame"] == 7
    assert state["lineageComplete"] is True


def test_yaw_translation_track_fills_unconstrained_frame_translations():
    anchors = [[-.2, 0., 0.], [.2, 0., 0.]]

    def constraints(angle):
        import math

        return [
            (1., anchor, [
                math.cos(angle) * anchor[0] + math.sin(angle) * anchor[2],
                anchor[1],
                -math.sin(angle) * anchor[0] + math.cos(angle) * anchor[2],
            ])
            for anchor in anchors
        ]

    result = bake._solve_yaw_translation_track({0: constraints(0.), 2: constraints(.12)}, 3, 1.)

    assert result is not None
    yaws, translations, _pivot = result
    assert len(yaws) == len(translations) == 3
    assert all(len(translation) == 3 for translation in translations)


def test_periodic_yaw_track_does_not_extrapolate_sparse_loop_samples():
    # Sparse observations near one end of a loop used to be extrapolated by a
    # global cubic: the true sine reached -8.55 rad at the seam. A periodic
    # track must stay bounded and close by one frame's derivative.
    count = 61
    true_yaw = [0.35 * math.sin(2.0 * math.pi * index / 60.0) for index in range(count)]
    solved = list(range(45, count))
    yaws = [None] * count
    for index in solved:
        yaws[index] = true_yaw[index]

    track = bake._periodic_yaw_track(solved, yaws, count)

    assert len(track) == count
    assert all(math.isfinite(value) for value in track)
    assert max(abs(value) for value in track) < 1.0
    assert abs(track[0] - track[-1]) < 0.1
    assert max(abs(track[index] - true_yaw[index]) for index in range(count)) < 0.08


def test_cyclic_yaw_track_interpolates_unsolved_frames_across_the_seam():
    anchors = [[-.2, 0., 0.], [.2, 0., 0.]]

    def constraints(angle):
        return [
            (1., anchor, [
                math.cos(angle) * anchor[0] + math.sin(angle) * anchor[2],
                anchor[1],
                -math.sin(angle) * anchor[0] + math.cos(angle) * anchor[2],
            ])
            for anchor in anchors
        ]

    result = bake._solve_yaw_translation_track(
        {0: constraints(0.0), 60: constraints(0.3)}, 61, 1.0, cyclic=True,
    )

    assert result is not None
    yaws, translations, _pivot = result
    assert len(yaws) == len(translations) == 61
    assert all(math.isfinite(value) for value in yaws)
    assert max(abs(value) for value in yaws) < 1.0
    assert min(yaws) - 1e-9 <= yaws[30] <= max(yaws) + 1e-9
    assert abs(yaws[30]) > 1e-6


def test_periodic_yaw_track_preserves_full_turn_winding():
    """A genuine 360-degree loop turn must survive the periodic fit.

    Fitting an unwrapped full-turn ramp with a Fourier basis used to spread
    wrapped error into the body yaw (up to ~162 degrees for a synthetic
    turn). Removing the integer winding and adding it back as the exact
    per-frame ramp must reproduce the turn while keeping the seam closed.
    """
    count = 60
    true_yaw = [-2.0 * math.pi * index / count for index in range(count)]

    track = bake._periodic_yaw_track(
        list(range(count)), list(true_yaw), count,
    )

    assert track is not None
    for index, expected in enumerate(true_yaw):
        wrapped_error = math.atan2(
            math.sin(track[index] - expected), math.cos(track[index] - expected)
        )
        assert abs(wrapped_error) < 1e-6

    metrics = bake.yaw_track_metrics(track, cyclic=True)
    assert metrics["yawTrackWindingTurns"] == pytest.approx(-1.0, abs=1e-6)
    assert metrics["yawTrackNetTurnDegrees"] == pytest.approx(-360.0, abs=1e-6)
    # The seam is one real frame interval of the same turn, not a gap.
    assert metrics["yawSeamStepDegrees"] == pytest.approx(360.0 / count, abs=1e-6)
    assert metrics["maxFrameYawDegrees"] == pytest.approx(360.0 / count, abs=1e-6)


def test_solve_yaw_translation_track_preserves_full_turn_on_a_loop():
    anchors = [[-0.2, 0.0, 0.0], [0.2, 0.0, 0.0]]
    count = 60

    def constraints(angle):
        return [
            (
                1.0,
                anchor,
                [
                    math.cos(angle) * anchor[0] + math.sin(angle) * anchor[2],
                    anchor[1],
                    -math.sin(angle) * anchor[0] + math.cos(angle) * anchor[2],
                ],
            )
            for anchor in anchors
        ]

    frame_constraints = {
        index: constraints(2.0 * math.pi * index / count)
        for index in range(count)
    }

    result = bake._solve_yaw_translation_track(
        frame_constraints, count, 1.0, cyclic=True,
    )

    assert result is not None
    yaws, translations, _pivot = result
    for index in range(count):
        expected = -2.0 * math.pi * index / count
        wrapped_error = math.atan2(
            math.sin(yaws[index] - expected), math.cos(yaws[index] - expected)
        )
        assert abs(wrapped_error) < 1e-6
        assert math.dist([0.0, 0.0, 0.0], translations[index]) < 1e-6
    metrics = bake.yaw_track_metrics(yaws, cyclic=True)
    assert metrics["yawTrackWindingTurns"] == pytest.approx(-1.0, abs=1e-6)
    assert metrics["yawSeamStepDegrees"] < 10.0


def test_periodic_yaw_track_fails_closed_for_unrepresentable_winding():
    # Alternating 0 / 3 rad every frame is far outside a 3-harmonic circular
    # fit. Applying the resulting body yaw would visibly add motion the
    # contacts never observed, so the track must be refused.
    count = 20
    yaws = [0.0 if index % 2 == 0 else 3.0 for index in range(count)]

    track = bake._periodic_yaw_track(
        list(range(count)), list(yaws), count,
    )

    assert track is None


def test_cyclic_full_turn_reports_seam_and_winding_in_correction_metrics():
    rest = {
        "head": [0.0, 1.8, 0.5],
        "left_shoulder": [-0.2, 1.6, 0.5],
        "right_shoulder": [0.2, 1.6, 0.5],
        "pelvis": [0.0, 1.0, 0.5],
        "left_hip": [-0.2, 1.0, 0.5],
        "right_hip": [0.2, 1.0, 0.5],
        "left_knee": [-0.2, 0.5, 0.5],
        "right_knee": [0.2, 0.5, 0.5],
        "left_ankle": [-0.05, 0.0, 0.0],
        "right_ankle": [0.05, 0.0, 1.0],
        "left_foot": [-0.05, -0.05, 0.1],
        "right_foot": [0.05, -0.05, 1.1],
    }
    count = 60
    frames = []
    for index in range(count):
        angle = 2.0 * math.pi * index / count
        cos, sin = math.cos(angle), math.sin(angle)
        frames.append({
            "frameIndex": index,
            "timeSec": index / 30.0,
            "joints": {
                name: [
                    point[0] * cos + point[2] * sin,
                    point[1],
                    -point[0] * sin + point[2] * cos,
                ]
                for name, point in rest.items()
            },
        })
    evidence = {
        "feet": {
            "left": {"jointName": "left_ankle", "continuousSupport": True},
            "right": {"jointName": "right_ankle", "continuousSupport": True},
        }
    }

    _corrected, metrics = bake.apply_source_contact_sequence_correction(
        {"frames": frames, "loop": {"enabled": True}},
        evidence,
    )

    assert metrics["applied"] is True
    assert metrics["yawTranslationApplied"] is True
    # The full turn is preserved, not flattened, and its seam is measured.
    assert metrics["yawTrackWindingTurns"] == pytest.approx(-1.0, abs=1e-3)
    assert metrics["yawSeamStepDegrees"] < 10.0
    assert metrics["maxFrameYawDegrees"] < 10.0
    # No material sole or pinning target was measurable in this fixture, so
    # the correction must not claim validated contact.
    assert metrics["contactValidated"] is False
    assert metrics["contactValidation"]["validated"] is False


def test_yaw_track_metrics_include_loop_seam_step():
    # Small internal steps (0.2 rad) but a 1 rad last->first wrap: the seam is
    # the largest per-frame rotation and must be included in the maximum.
    yaws = [0.2 * index for index in range(6)]

    loop_metrics = bake.yaw_track_metrics(yaws, cyclic=True)
    open_metrics = bake.yaw_track_metrics(yaws, cyclic=False)

    assert loop_metrics["yawSeamStepDegrees"] == pytest.approx(
        math.degrees(1.0), abs=1e-9
    )
    assert loop_metrics["maxFrameYawDegrees"] == pytest.approx(
        math.degrees(1.0), abs=1e-9
    )
    assert open_metrics["yawSeamStepDegrees"] == 0.0
    assert open_metrics["maxFrameYawDegrees"] == pytest.approx(
        math.degrees(0.2), abs=1e-9
    )


def test_contact_correction_validation_separates_applied_from_validated():
    failing = bake.contact_correction_validation(
        corrected_surface_contact_error=0.02705,
        pinning_report={
            "joints": {
                "left_foot": [
                    {
                        "applied": True,
                        "stationarityThresholdMet": False,
                    }
                ]
            }
        },
        correction_has_effect=True,
    )

    assert failing["validated"] is False
    assert failing["materialSoleWithinPlaybackLimit"] is False
    assert failing["stationarityValidated"] is False
    assert set(failing["blockers"]) == {
        "material_sole_exceeds_playback_contact_limit",
        "stationarity_threshold_not_met_after_pinning",
    }
    assert failing["appliedSemantics"] == "moved_and_not_worsened_measured_target"

    passing = bake.contact_correction_validation(
        corrected_surface_contact_error=0.002,
        pinning_report={
            "joints": {
                "left_foot": [
                    {
                        "applied": True,
                        "stationarityThresholdMet": True,
                    }
                ]
            }
        },
        correction_has_effect=True,
    )

    assert passing["validated"] is True
    assert passing["blockers"] == []


def test_contact_correction_validation_blocks_unmeasured_required_material_target():
    validation = bake.contact_correction_validation(
        corrected_surface_contact_error=None,
        material_support_measurement={
            "status": "measurement_failed",
            "applicable": True,
            "measured": False,
            "valueMeters": None,
            "reason": "measurement_raised_ValueError",
            "evaluatedSides": ["left"],
        },
        pinning_report={
            "joints": {
                "left_foot": [
                    {"applied": True, "stationarityThresholdMet": True},
                ]
            }
        },
        correction_has_effect=True,
        overall_correction_applied=True,
    )

    assert validation["validated"] is False
    assert validation["materialSoleStatus"] == "measurement_failed"
    assert validation["materialSoleMeasured"] is False
    assert validation["materialSoleApplicable"] is True
    assert "material_sole_measurement_unavailable" in validation["blockers"]

    unknown = bake.contact_correction_validation(
        corrected_surface_contact_error=None,
        material_support_measurement={
            "status": "unavailable",
            "applicable": None,
            "measured": False,
            "valueMeters": None,
            "reason": "frames_or_joint_names_unavailable",
            "evaluatedSides": [],
        },
        pinning_report={"joints": {}},
        correction_has_effect=True,
        overall_correction_applied=True,
    )

    assert unknown["validated"] is False
    assert unknown["materialSoleStatus"] == "unavailable"
    assert "material_sole_measurement_unavailable" in unknown["blockers"]


def test_contact_correction_validation_rejects_when_overall_correction_not_applied():
    validation = bake.contact_correction_validation(
        corrected_surface_contact_error=0.002,
        material_support_measurement={
            "status": "measured",
            "applicable": True,
            "measured": True,
            "valueMeters": 0.002,
            "reason": None,
            "evaluatedSides": ["left"],
        },
        pinning_report={
            "joints": {
                "left_foot": [
                    {"applied": True, "stationarityThresholdMet": True},
                ]
            }
        },
        correction_has_effect=True,
        overall_correction_applied=False,
    )

    assert validation["validated"] is False
    assert validation["overallCorrectionApplied"] is False
    assert "overall_correction_not_applied" in validation["blockers"]


def test_contact_correction_validation_distinguishes_not_applicable_material_target():
    validation = bake.contact_correction_validation(
        corrected_surface_contact_error=None,
        material_support_measurement={
            "status": "not_applicable",
            "applicable": False,
            "measured": False,
            "valueMeters": None,
            "reason": "material_sole_not_required",
            "evaluatedSides": [],
        },
        pinning_report={
            "joints": {
                "left_foot": [
                    {"applied": True, "stationarityThresholdMet": True},
                ]
            }
        },
        correction_has_effect=True,
        overall_correction_applied=True,
    )

    # No material target applies, so its absence is not a blocker; the
    # measured stationarity target still decides the verdict.
    assert validation["validated"] is True
    assert validation["materialSoleStatus"] == "not_applicable"
    assert validation["materialSoleWithinPlaybackLimit"] is None
    assert validation["blockers"] == []


def test_material_support_contact_measurement_classifies_not_applicable_and_failure(
    monkeypatch,
):
    payload = {
        "frames": [{
            "joints": {
                "left_ankle": [0.0, 0.0, 0.0],
                "left_foot": [0.0, 0.0, 0.1],
            }
        }],
        "jointNames": ["left_ankle", "left_foot"],
        "renderFloorY": 0.0,
    }

    not_applicable = bake.material_support_contact_measurement({
        "frames": payload["frames"],
        "jointNames": payload["jointNames"],
    })
    assert not_applicable["status"] == "not_applicable"
    assert not_applicable["applicable"] is False
    assert not_applicable["measured"] is False
    assert not_applicable["valueMeters"] is None

    def broken_measurement(*_args, **_kwargs):
        raise ValueError("synthetic measurement failure")

    monkeypatch.setattr(
        "exercise_motion_pkg.foot_geometry.validate_material_shoes",
        broken_measurement,
    )
    failed = bake.material_support_contact_measurement(payload)
    assert failed["status"] == "measurement_failed"
    assert failed["applicable"] is None
    assert failed["measured"] is False
    assert failed["reason"] == "measurement_raised_ValueError"

    monkeypatch.setattr(
        "exercise_motion_pkg.foot_geometry.validate_material_shoes",
        lambda *_args, **_kwargs: {
            "required": True,
            "evaluatedSides": ["left"],
            "maximumSupportSurfaceContactErrorMeters": None,
        },
    )
    missing_value = bake.material_support_contact_measurement(payload)
    assert missing_value["status"] == "measurement_failed"
    assert missing_value["applicable"] is True
    assert missing_value["measured"] is False
    assert missing_value["reason"] == "support_surface_contact_error_unavailable"


def test_periodic_yaw_track_refuses_two_sample_loop_winding():
    # Two samples cannot distinguish a no-turn loop from a full turn whose
    # samples land on opposite sides of the circle.
    sparse_yaws: list[float | None] = [None] * 20
    sparse_yaws[0] = 0.0
    sparse_yaws[10] = math.pi
    assert bake._periodic_yaw_track([0, 10], sparse_yaws, 20) is None

    anchors = [[-0.2, 0.0, 0.0], [0.2, 0.0, 0.0]]

    def constraints(angle):
        return [
            (
                1.0,
                anchor,
                [
                    math.cos(angle) * anchor[0] + math.sin(angle) * anchor[2],
                    anchor[1],
                    -math.sin(angle) * anchor[0] + math.cos(angle) * anchor[2],
                ],
            )
            for anchor in anchors
        ]

    result = bake._solve_yaw_translation_track(
        {0: constraints(0.0), 10: constraints(math.pi)},
        20,
        1.0,
        cyclic=True,
    )
    assert result is None


def test_yaw_track_metrics_report_not_evaluated_for_refused_track():
    metrics = bake.yaw_track_metrics(None, cyclic=True)

    assert metrics["yawTrackEvaluated"] is False
    assert metrics["yawTrackStatus"] == "not_evaluated"
    assert metrics["maxFrameYawDegrees"] is None
    assert metrics["yawSeamStepDegrees"] is None
    assert metrics["yawTrackNetTurnDegrees"] is None
    assert metrics["yawTrackWindingTurns"] is None


def test_contact_validation_reconciliation_withdraws_validation_when_applied_false():
    reconciled = bake.reconcile_contact_validation_with_applied(
        {
            "applied": True,
            "contactValidated": True,
            "contactValidation": {"validated": True, "blockers": []},
        },
        applied=False,
        reason="contact_transition_introduces_root_spikes",
    )

    assert reconciled["applied"] is False
    assert reconciled["contactValidated"] is False
    assert reconciled["contactValidation"]["validated"] is False
    assert reconciled["contactValidation"]["overallCorrectionApplied"] is False
    assert reconciled["contactValidation"]["overallCorrectionReason"] == (
        "contact_transition_introduces_root_spikes"
    )
    assert "overall_correction_not_applied" in (
        reconciled["contactValidation"]["blockers"]
    )


def test_contact_pinning_reports_unmet_stationarity_after_partial_repair(monkeypatch):
    # A partial leg solve improves the measured slide enough to be "applied"
    # but leaves the pin above its own stationarity threshold. That must be
    # reported as not stationarity-validated, not presented as success.
    frames = _sliding_planted_leg_frames(9)
    monkeypatch.setattr(
        "exercise_motion_pkg.contact_pinning._solve_leg_chain",
        lambda hip, knee, ankle, target: (
            knee,
            [(ankle[axis] + target[axis]) * 0.5 for axis in range(3)],
        ),
    )

    report = pin_stationary_contact_chains(
        frames,
        [{
            "jointName": "left_foot",
            "evaluatedJointName": "left_foot",
            "startFrame": 0,
            "endFrame": len(frames) - 1,
            "anchor": [0.05, 0.1, 0.0],
            "isObservedGroundContact": True,
        }],
        body_span=1.0,
        slide_threshold_ratio=0.01,
        joint_names=["left_hip", "left_knee", "left_ankle", "left_foot"],
        support_plane_y=0.1,
    )

    entry = report["joints"]["left_foot"][0]
    assert entry["applied"] is True
    assert entry["verticalOnly"] is False
    assert entry["stationarityRatioAfter"] > entry["slideThresholdRatio"]
    assert entry["stationarityThresholdMet"] is False
    assert entry["appliedSemantics"] == "moved_and_measured_improved"


def test_contact_pinning_fully_pins_confirmed_interval_at_clip_boundaries():
    frames = []
    for index in range(15):
        shift = index / 14 * 0.1
        frames.append({
            "timeSec": index / 30,
            "joints": {
                "left_hip": [shift, 1.0, 0.0],
                "left_knee": [shift + 0.1, 0.55, 0.0],
                "left_ankle": [shift, 0.2, 0.0],
                "left_foot": [shift, 0.1, 0.0],
            },
        })

    anchor = [0.05, 0.1, 0.0]
    report = pin_stationary_contact_chains(
        frames,
        [{
            "jointName": "left_foot",
            "evaluatedJointName": "left_foot",
            "startFrame": 0,
            "endFrame": len(frames) - 1,
            "anchor": anchor,
            "isObservedGroundContact": True,
        }],
        body_span=1.0,
        slide_threshold_ratio=0.0,
        joint_names=["left_hip", "left_knee", "left_ankle", "left_foot"],
        support_plane_y=anchor[1],
    )

    assert report["joints"]["left_foot"][0]["applied"]
    assert all(frame["joints"]["left_foot"] == pytest.approx(anchor) for frame in frames)


def test_contact_pinning_uses_patch_threshold_below_ankle_proxy_allowance():
    frames = []
    for index in range(9):
        shift = index / 8 * 0.02
        frames.append({
            "timeSec": index / 30,
            "joints": {
                "left_hip": [shift, 1.0, 0.0],
                "left_knee": [shift + 0.1, 0.55, 0.0],
                "left_ankle": [shift, 0.2, 0.0],
                "left_foot": [shift, 0.1, 0.0],
            },
        })

    report = pin_stationary_contact_chains(
        frames,
        [{
            "jointName": "left_foot",
            "evaluatedJointName": "left_foot",
            "supportKind": "observed_foot_patch",
            "startFrame": 0,
            "endFrame": len(frames) - 1,
            "anchor": [0.01, 0.1, 0.0],
            "isObservedGroundContact": True,
            "slideThresholdRatio": 0.005,
        }],
        body_span=1.0,
        slide_threshold_ratio=0.055,
        joint_names=["left_hip", "left_knee", "left_ankle", "left_foot"],
        support_plane_y=0.1,
    )

    result = report["joints"]["left_foot"][0]
    assert result["applied"] is True
    assert result["rangeRatioBefore"] > 0.005
    assert result["slideThresholdRatio"] == pytest.approx(0.005)


def _sliding_planted_leg_frames(frame_count):
    """Left foot travels in x while its sole floats 10cm above the plane.

    The horizontal x travel is genuine motion that a full-3D pin would erase;
    the constant vertical gap to the plane is the only evidence-stable target.
    Bone lengths are reachable so the two-bone solve is exercised, not clamped.
    """
    frames = []
    for index in range(frame_count):
        shift = index / (frame_count - 1) * 0.1
        frames.append({
            "timeSec": index / 30,
            "joints": {
                "left_hip": [shift, 1.0, 0.0],
                "left_knee": [shift + 0.1, 0.5, 0.0],
                "left_ankle": [shift, 0.15, 0.0],
                "left_foot": [shift, 0.0, 0.0],
            },
        })
    return frames


def _planted_leg_pinning_kwargs():
    return dict(
        body_span=1.0,
        slide_threshold_ratio=0.0,
        joint_names=["left_hip", "left_knee", "left_ankle", "left_foot"],
        support_plane_y=0.1,
    )


def test_contact_pinning_vertical_only_preserves_observed_horizontal_motion():
    # verticalOnly=true, worldHeightResolved=false: the source confirms the
    # foot rests on the plane but never observed its horizontal stability.
    # The pin may only correct the vertical axis; observed x/z motion must
    # survive (it was proven to be real travel, not drift).
    frames = _sliding_planted_leg_frames(9)
    original_x = [frame["joints"]["left_foot"][0] for frame in frames]
    original_z = [frame["joints"]["left_foot"][2] for frame in frames]

    report = pin_stationary_contact_chains(
        frames,
        [{
            "jointName": "left_foot",
            "evaluatedJointName": "left_foot",
            "startFrame": 0,
            "endFrame": len(frames) - 1,
            "anchor": [0.05, 0.1, 0.0],
            "isObservedGroundContact": True,
            "verticalOnly": True,
        }],
        **_planted_leg_pinning_kwargs(),
    )

    assert report["joints"]["left_foot"][0]["applied"] is True
    for frame, expected_x, expected_z in zip(frames, original_x, original_z):
        foot = frame["joints"]["left_foot"]
        # Vertical support is still corrected onto the observed plane.
        assert foot[1] == pytest.approx(0.1, abs=1e-6)
        # Horizontal motion is preserved, not flattened to the anchor x.
        assert foot[0] == pytest.approx(expected_x, abs=1e-6)
        assert foot[2] == pytest.approx(expected_z, abs=1e-6)


def test_contact_pinning_full_three_d_contact_still_pins_horizontal_unchanged():
    # A contact with stable patch anchor identity (no verticalOnly) keeps the
    # authoritative full-3D pin, so this regression proves the new vertical
    # masking did not weaken genuine 3D contacts.
    frames = _sliding_planted_leg_frames(9)

    report = pin_stationary_contact_chains(
        frames,
        [{
            "jointName": "left_foot",
            "evaluatedJointName": "left_foot",
            "startFrame": 0,
            "endFrame": len(frames) - 1,
            "anchor": [0.05, 0.1, 0.0],
            "isObservedGroundContact": True,
        }],
        **_planted_leg_pinning_kwargs(),
    )

    assert report["joints"]["left_foot"][0]["applied"] is True
    for frame in frames:
        assert frame["joints"]["left_foot"] == pytest.approx([0.05, 0.1, 0.0], abs=1e-6)


def test_contact_pinning_does_not_claim_success_without_measured_improvement(monkeypatch):
    frames = _sliding_planted_leg_frames(9)
    monkeypatch.setattr(
        "exercise_motion_pkg.contact_pinning._solve_leg_chain",
        lambda hip, knee, ankle, target: (knee, ankle),
    )

    report = pin_stationary_contact_chains(
        frames,
        [{
            "jointName": "left_foot",
            "evaluatedJointName": "left_foot",
            "startFrame": 0,
            "endFrame": len(frames) - 1,
            "anchor": [0.05, 0.1, 0.0],
            "isObservedGroundContact": True,
        }],
        **_planted_leg_pinning_kwargs(),
    )

    entry = report["joints"]["left_foot"][0]
    assert entry["correctedFrameCount"] > 0
    assert entry["applied"] is False
    assert entry["reason"] == "no_measurable_improvement"
    assert report["applied"] is False


def test_confirmed_body_support_replaces_sparse_foot_contacts_with_full_clip_intervals():
    evidence = {
        "sharedSupportPlaneY": 0.0,
        "contacts": [{
            "jointName": "left_foot",
            "startRatio": 0.25,
            "endRatio": 0.5,
            "contactMotion": "stationary",
        }],
        "bodySupport": {
            "required": True,
            "status": "confirmed",
            "stationaryJoints": ["left_foot", "right_ankle"],
        },
    }

    intervals = bake.source_contact_intervals_from_evidence(
        evidence,
        frame_count=20,
    )

    by_joint = {row["jointName"]: row for row in intervals}
    assert set(by_joint) == {"left_foot", "right_ankle"}
    assert (by_joint["left_foot"]["startFrame"], by_joint["left_foot"]["endFrame"]) == (0, 19)
    assert (by_joint["right_ankle"]["startFrame"], by_joint["right_ankle"]["endFrame"]) == (0, 19)
    assert by_joint["left_foot"]["supportKind"] == "observed_foot_patch"


def test_reconstructed_support_fusion_preserves_explicit_airborne_release():
    frame_count = 60
    frames = [
        {"joints": {
            "head": [0.0, 1.8, 0.0],
            "pelvis": [0.0, 1.0, 0.0],
            "left_ankle": [0.0, 0.1, 0.0],
            "left_foot": [0.0, 0.0, 0.0],
        }}
        for _ in range(frame_count)
    ]
    evidence = {
        "contacts": [
            {"jointName": "left_ankle", "startFrame": 0, "endFrame": 27,
             "contactMotion": "stationary"},
            {"jointName": "left_ankle", "startFrame": 31, "endFrame": 59,
             "contactMotion": "stationary"},
        ],
        "feet": {"left": {
            "jointName": "left_ankle",
            "continuousSupport": False,
            "supportSplitByObservedAirborne": True,
            "chunkCenterRangeRatio": 0.0,
            "endpointDisplacementRatio": 0.0,
        }},
        "footPatchEvidence": {"feet": {"left": {
            "states": ["full_sole"] * 28 + ["airborne"] * 3 + ["full_sole"] * 29,
        }}},
    }

    fused, inference = bake.fuse_reconstructed_support_evidence(
        {"frames": frames}, evidence,
    )

    assert fused is not None
    assert fused["feet"]["left"]["continuousSupport"] is False
    assert fused.get("supportContacts", []) == []
    assert inference["applied"] is False

    # A single whole-clip stance claim must be split at the observed flight
    # frames by the pipeline, rather than the fixture pre-splitting it.
    full_clip_stance = bake.source_contact_intervals_from_evidence(
        {
            "contacts": [{
                "jointName": "left_ankle",
                "startFrame": 0,
                "endFrame": frame_count - 1,
                "contactMotion": "stationary",
            }],
            "footPatchEvidence": evidence["footPatchEvidence"],
        },
        frame_count=frame_count,
    )
    assert [(row["startFrame"], row["endFrame"]) for row in full_clip_stance] == [
        (0, 27), (31, 59),
    ]


@pytest.mark.parametrize("anchor_ids", [
    ("shared", "shared"),
    ("before-flight", "after-flight"),
    (None, None),
])
def test_explicit_airborne_epochs_split_source_correction_anchors(anchor_ids):
    frame_count = 60
    frames = []
    for index in range(frame_count):
        if index <= 27:
            foot_x = 0.0
        elif index >= 31:
            foot_x = 1.0
        else:
            foot_x = 0.5
        frames.append({"joints": {
            "head": [0.0, 1.8, 0.0],
            "pelvis": [0.0, 1.0, 0.0],
            "left_hip": [-0.1, 1.0, 0.0],
            "left_knee": [-0.1, 0.5, 0.0],
            "left_ankle": [foot_x, 0.1, 0.0],
            "left_foot": [foot_x, 0.0, 0.0],
        }})
    first_contact = {
        "jointName": "left_foot", "supportKind": "foot",
        "startFrame": 0, "endFrame": 27,
        "contactMotion": "stationary", "contactState": "full_sole",
        "confidence": 1.0,
    }
    second_contact = {
        "jointName": "left_foot", "supportKind": "foot",
        "startFrame": 31, "endFrame": 59,
        "contactMotion": "stationary", "contactState": "full_sole",
        "confidence": 1.0,
    }
    if anchor_ids[0] is not None:
        first_contact["anchorGroupId"] = anchor_ids[0]
    if anchor_ids[1] is not None:
        second_contact["anchorGroupId"] = anchor_ids[1]
    evidence = {
        "contacts": [first_contact, second_contact],
        "feet": {"left": {"continuousSupport": False}},
        "footPatchEvidence": {"feet": {"left": {
            "states": ["full_sole"] * 28 + ["airborne"] * 3 + ["full_sole"] * 29,
        }}},
    }
    payload = {"frames": frames, "fps": 30.0}

    intervals = bake.source_contact_intervals_from_evidence(
        evidence,
        frame_count=frame_count,
    )
    correction, correction_metrics = bake.apply_source_contact_sequence_correction(
        payload,
        evidence,
    )
    support_metrics = bake.source_confirmed_support_stationarity_metrics(
        payload,
        evidence,
    )

    foot_intervals = [row for row in intervals if row["jointName"] == "left_foot"]
    corrected_intervals = correction_metrics["contactIntervals"]
    assert [(row["startFrame"], row["endFrame"]) for row in foot_intervals] == [
        (0, 27), (31, 59),
    ]
    assert [row["airborneEpoch"] for row in foot_intervals] == [0, 1]
    assert corrected_intervals[0]["airborneEpoch"] == 0
    assert corrected_intervals[1]["airborneEpoch"] == 1
    assert corrected_intervals[0]["anchor"][0] == pytest.approx(0.0)
    assert corrected_intervals[1]["anchor"][0] == pytest.approx(1.0)
    assert support_metrics["passed"] is True
    assert len(support_metrics["sides"]["left"]["anchorGroups"]) == sum(
        anchor_id is not None for anchor_id in anchor_ids
    )
    assert correction["frames"][28]["joints"]["left_foot"][0] == pytest.approx(0.5)


def test_ground_plane_uses_confirmed_support_geometry_before_drifting_reconstruction():
    source_video_sha256 = "0123456789abcdef" * 4
    frames = [
        {"joints": {"left_foot": [0.0, 0.3, 0.0], "right_foot": [0.2, 0.4, 0.0]}}
        for _ in range(3)
    ]
    intervals = [
        {"jointName": name, "startFrame": 0, "endFrame": 2,
         "supportKind": "observed_foot_patch", "surfaceKind": "ground"}
        for name in ("left_foot", "right_foot")
    ]
    evidence = {
        "bodySupport": {
            "required": True,
            "status": "confirmed",
            "stationaryJoints": ["left_foot", "right_foot"],
            "sourceVideoSha256": source_video_sha256,
            "coplanarGroups": [{
                "joints": ["left_foot", "right_foot"],
                "normal": [0.0, 2.0, 0.0],
                "planeOffsetMeters": 0.05,
            }],
        },
        "bodySupportObservation": {
            "status": "observed",
            "source": "exact_source_visual_support_observation",
            "sourceVideoSha256": source_video_sha256,
            "policyVersion": 7,
            "observation": {
                "leftFoot": "stationary_full_sole",
                "leftFootSurface": "ground",
                "rightFoot": "stationary_full_sole",
                "rightFootSurface": "ground",
            },
        },
    }

    plane_y, source = bake.observed_ground_support_plane_y(
        frames,
        intervals,
        evidence,
        render_floor_y=0.2,
    )

    assert plane_y == pytest.approx(0.05)
    assert source == "confirmed_body_support_geometry"


def test_swapped_source_support_is_mapped_for_correction_and_final_gate(monkeypatch):
    evidence = {
        "supportContacts": [{
            "jointName": "left_foot",
            "startRatio": 0.0,
            "endRatio": 1.0,
            "continuousSupport": True,
        }],
    }
    payload = {
        "frames": [],
        "sourceFootSupportEvidence": evidence,
        "sourcePoseCameraReference": {
            "camera": {"bilateralAssignment": "swapped"},
        },
    }
    observed = {}

    def record_intervals(value, **kwargs):
        observed.setdefault("intervalEvidence", value)
        return []

    monkeypatch.setattr(bake, "source_contact_intervals_from_evidence", record_intervals)
    corrected, report = bake.apply_source_contact_sequence_correction(payload, evidence)
    assert [row["jointName"] for row in observed["intervalEvidence"]["supportContacts"]] == [
        "right_foot"
    ]
    assert report["contactIntervals"] == []
    assert corrected["sourceFootSupportEvidence"] == evidence

    observed.clear()
    metrics = bake.source_confirmed_support_stationarity_metrics(payload, evidence)
    assert [row["jointName"] for row in observed["intervalEvidence"]["supportContacts"]] == [
        "right_foot"
    ]
    assert metrics["required"] is False
    assert payload["sourceFootSupportEvidence"] == evidence


@pytest.mark.parametrize("rigid_passes,loop_required,selection_class", [
    (True, True, bake.FULL_CLIP_BAKE),
    (True, False, bake.FULL_CLIP_BAKE),
    (False, True, bake.FULL_CLIP_BAKE),
    (False, False, bake.FULL_CLIP_BAKE),
    (False, True, bake.BOUNDED_MOVEMENT_SELECTION),
])
def test_source_contact_correction_preserves_artifact_interval_and_baseline(
        tmp_path, monkeypatch, rigid_passes, loop_required, selection_class):
    baseline = {"frames": [{"joints": {"left_ankle": [0, 0, 0]}} for _ in range(10)],
                "jointNames": ["left_ankle"], "frameCount": 10, "fps": 30}
    calls = []
    fit_payload_states = []

    class Page:
        def goto(self, *args, **kwargs): pass
        def wait_for_function(self, *args): pass
        def evaluate(self, script, args=None):
            if args is None:
                return {"motionTuningEnabled": True}
            is_full_clip_seed = args["loopIndex"] == -1
            if is_full_clip_seed:
                assert args["explicitTimeRange"] is False
                assert (args["startSeconds"], args["endSeconds"]) == (0.0, 0.0)
            elif selection_class == bake.FULL_CLIP_BAKE:
                # Synthetic exact-source clips have no corresponding detected loop.
                assert args["explicitTimeRange"] is True
                assert "? window.exerciseMotionAutomation.bakeTimeRange" in script
            else:
                assert args["explicitTimeRange"] is False
                assert args["explicitFrameRange"] is False
            if not is_full_clip_seed:
                assert (args["startSeconds"], args["endSeconds"]) == (2.0, 5.0)
                calls.append(args["options"])
            result = copy.deepcopy(baseline)
            if selection_class == bake.BOUNDED_MOVEMENT_SELECTION:
                result["loop"] = {
                    "enabled": False,
                    "sourceStartFrame": 10,
                    "sourceEndFrame": 19,
                    "sourceStartTimeSec": 2.0,
                    "sourceEndTimeSec": 5.0,
                }
                for frame_index, frame in enumerate(result["frames"]):
                    frame["sourceFrameIndex"] = 10 + frame_index
                    frame["sourceTimeSec"] = 2.0 + frame_index / 3.0
            if args["options"].get("contactSequenceCorrection"):
                result["corrected"] = True
            return result

    class Context:
        def __enter__(self): return SimpleNamespace(new_page=lambda **kwargs: Page(), close=lambda: None)
        def __exit__(self, *args): pass

    monkeypatch.setattr(bake, "browser_session", lambda launch: Context())
    monkeypatch.setattr(bake, "stage_preview_for_browser_if_needed", lambda path: (path, None))
    monkeypatch.setattr(bake, "plan_adaptive_preview_settings_variants", lambda **kwargs: [
        {"id": "adaptive-baseline", "label": "Baseline", "options": {}}])
    monkeypatch.setattr(bake, "select_readable_preview_camera_options",
                        lambda payload, options: (options, {}, False))
    monkeypatch.setattr(bake, "deterministic_post_bake_scene_orientation_correction",
                        lambda payload, options: (options, {}, False))
    monkeypatch.setattr(
        bake,
        "load_baked_source_camera_reference",
        lambda *args: {"camera": {"bilateralAssignment": "swapped"}},
    )
    def record_fit_payload(payload, **kwargs):
        if payload.get("corrected"):
            fit_payload_states.append(copy.deepcopy(payload.get("artifactState")))
        elif selection_class == bake.FULL_CLIP_BAKE:
            payload["controlledMotionFit"] = {"applied": True}
        return payload, {}

    monkeypatch.setattr(bake, "constrain_baked_payload_to_source_articulation", record_fit_payload)
    monkeypatch.setattr(bake, "render_baked_wear_frames_with_playwright", lambda *args, **kwargs: ["frame"])
    monkeypatch.setattr(bake, "write_validated_review_video_from_data_urls",
                        lambda frames, path, **kwargs: (path, {"passed": True}))
    monkeypatch.setattr(bake, "fuse_reconstructed_support_evidence",
                        lambda payload, evidence: (evidence, {"applied": True}))
    monkeypatch.setattr(bake, "source_contact_intervals_from_evidence",
                        lambda evidence, **kwargs: [{"jointName": "left_ankle"}])
    monkeypatch.setattr(bake, "apply_source_contact_sequence_correction",
                        lambda payload, evidence, **kwargs: (
                            {**copy.deepcopy(payload), "corrected": True}, {"applied": True}))
    monkeypatch.setattr(bake, "source_confirmed_support_stationarity_metrics",
                        lambda *args, **kwargs: {"passed": rigid_passes})
    monkeypatch.setattr(bake, "payload_loop_seam_joint_rms", lambda payload: 2 if payload.get("corrected") else 1)
    monkeypatch.setattr(bake, "exercise_requires_loop_continuity",
                        lambda *args, **kwargs: loop_required)
    selected_loop = (
        {"type": "exact_source_movement_instance"}
        if selection_class == bake.FULL_CLIP_BAKE
        else {
            "type": "bounded_movement_selection",
            "startFrame": 10,
            "endFrame": 19,
            "startTimeSec": 2.0,
            "endTimeSec": 5.0,
            "durationSec": 3.0,
        }
    )
    artifacts = bake.bake_preview_loops_with_playwright(
        tmp_path / "preview.html", [bake.EligibleLoop(
            0, selected_loop, 3, 2, 5, artifact_class=selection_class)],
        tmp_path / "candidate", 6, adaptive_preview_settings=True,
        source_foot_support_evidence={"supportContacts": [{
            "jointName": "left_foot",
            "startRatio": 0.0,
            "endRatio": 1.0,
            "continuousSupport": True,
        }]})
    assert calls[0]["sourceFootSupportEvidence"]["supportContacts"][0]["jointName"] == (
        "left_foot"
    )
    assert calls[0]["motionSpaceSupportEvidence"]["supportContacts"][0]["jointName"] == (
        "right_foot"
    )
    assert len(calls) == (1 if rigid_passes else 2)
    assert artifacts[0].settings_variant_id == "adaptive-baseline"
    assert len(artifacts) == (
        1 if loop_required or (rigid_passes and selection_class == bake.FULL_CLIP_BAKE) else 2
    )
    if not rigid_passes:
        assert calls[-1]["contactSequenceCorrection"] is True
        if selection_class == bake.BOUNDED_MOVEMENT_SELECTION:
            assert len(fit_payload_states) == 1
            selected = fit_payload_states[0]["selectionEvidence"]["boundedMovementSelection"]
            assert selected["interval"] == {
                "type": "bounded_movement_selection",
                "startFrame": 10,
                "endFrame": 19,
                "startTimeSec": 2.0,
                "endTimeSec": 5.0,
                "durationSec": 3.0,
            }


@pytest.mark.parametrize("status,failure_stage,expected", [
    ("rejected_raw_reconstruction_validation", None, "raw_reconstruction_validation"),
    ("rejected_baked_motion_validation", None, "baked_motion_validation"),
    ("skipped_no_baked_clip", None, "baked_motion_validation"),
    ("failed", "browser_bake", "browser_bake"),
    ("failed", None, "processing_error"),
])
def test_final_diagnostics_distinguish_quality_from_processing_errors(status, failure_stage, expected):
    manifest = {"candidateResults": [{"status": status, "failureStage": failure_stage,
        "failures": [{"reason": "test_failure"}],
        "timings": {"previewBakeSeconds": 12.5, "nested": {"secret": 1}}}]}
    diagnostics = wave.final_processing_diagnostics(manifest)
    candidate = diagnostics["candidateDiagnostics"][0]
    assert candidate["stage"] == expected
    assert candidate["reasons"] == ["test_failure"]
    assert candidate["timings"] == {"previewBakeSeconds": 12.5}


def test_final_diagnostics_surface_concrete_baked_rejection_codes():
    diagnostics = wave.final_processing_diagnostics({
        "candidateResults": [{
            "status": "rejected_baked_motion_validation",
            "failures": [{
                "reason": "baked_motion_validation_failed",
                "rejectionReasons": [
                    "materialized_pre_render_rejected",
                    "materialized_source_endpoint_pose_mismatch",
                ],
            }],
            "rejectedSourceClips": [{
                "reason": "materialized_pre_render_rejected",
                "rejectionReasons": ["materialized_source_endpoint_pose_mismatch"],
            }],
        }]
    })
    assert diagnostics["candidateDiagnostics"][0]["stage"] == "baked_motion_validation"
    assert diagnostics["candidateDiagnostics"][0]["reasons"] == [
        "baked_motion_validation_failed",
        "materialized_pre_render_rejected",
        "materialized_source_endpoint_pose_mismatch",
    ]


def test_final_diagnostics_surface_fit_timeout_under_incomplete_processing():
    diagnostics = wave.final_processing_diagnostics({
        "candidateResults": [{
            "status": "needs_motion_processing",
            "failures": [{
                "reason": "controlled_motion_processing_incomplete",
                "rejectionReasons": ["no_validated_loop_cycle"],
            }],
            "controlledMotionFit": {"applied": False, "reason": "fit_timeout"},
        }]
    })
    assert diagnostics["candidateDiagnostics"][0]["stage"] == "controlled_motion_processing"
    assert diagnostics["candidateDiagnostics"][0]["reasons"] == [
        "controlled_motion_processing_incomplete",
        "no_validated_loop_cycle",
        "fit_timeout",
    ]


def test_final_diagnostics_identify_model_rejection():
    diagnostics = wave.final_processing_diagnostics({
        "candidateResults": [{"status": "ready_for_selection"}],
        "timings": {"candidateSelectionAttempts": [{"rejectionReasons": ["final_output_model_rejected"]}],
                    "reviewRankingSeconds": 3.2}})
    assert diagnostics["candidateDiagnostics"][0]["stage"] == "model_review"
    assert diagnostics["reviewTimings"] == {"reviewRankingSeconds": 3.2}


def _surface_anchor_test_payload(count=7):
    """Left leg plants on the ground with the sole ~5 cm above the floor plane.

    The leg keeps enough bend slack (segment sum 0.60 m vs hip-ankle 0.39 m)
    for the bone-preserving chain solve to reach the plane without clamping;
    the right leg has no observed contact and must stay completely free.
    """
    frames = []
    for index in range(count):
        rise = index / max(1, count - 1) * 0.004
        frames.append({"timeSec": index / 30.0, "joints": {
            "left_hip": [0.0, 0.45, 0.0],
            "left_knee": [0.30, 0.25 + rise, 0.0],
            "left_ankle": [0.15, 0.065 + rise, 0.0],
            "left_foot": [0.30, 0.045 + rise, 0.0],
            "right_hip": [0.2, 0.45, 0.0],
            "right_knee": [0.5, 0.25, 0.0],
            "right_ankle": [0.35, 0.15, 0.0],
            "right_foot": [0.50, 0.13, 0.0],
        }})
    return {
        "frames": frames,
        "jointNames": ["left_hip", "left_knee", "left_ankle", "left_foot",
                       "right_hip", "right_knee", "right_ankle", "right_foot"],
        "renderFloorY": 0.0,
        "loop": {"enabled": False},
        "footRestPitchRadians": {},
        "sourceFootSupportEvidence": {"contacts": [{
            "jointName": "left_foot", "contactState": "toe_only",
            "contactMotion": "stationary", "surfaceKind": "ground",
            "startRatio": 0.0, "endRatio": 1.0,
        }]},
    }


def _surface_anchor_material_heights(payload):
    import numpy as np
    from exercise_motion_pkg.foot_geometry import (
        _sample_material_foot_geometry, foot_scale_from_pose, shoe_vertices)
    names, frames = payload["jointNames"], payload["frames"]
    points = np.asarray([[f["joints"][n] for n in names] for f in frames], float)
    cursors = np.arange(len(frames), dtype=float)
    geometry = _sample_material_foot_geometry(payload, cursors, points)
    scale = foot_scale_from_pose(points[0], names)
    lowest = {}
    for side in geometry:
        ankle, toe = names.index(f"{side}_ankle"), names.index(f"{side}_foot")
        vertices = shoe_vertices(points[:, ankle], points[:, toe],
                                 geometry[side]["lateral"], None, scale,
                                 orientation=geometry[side]["orientation"],
                                 native_geometry=geometry[side].get("nativeGeometry"))
        lowest[side] = vertices[:, :, 1].min(axis=1)
    return lowest


def test_surface_support_anchor_lands_ground_contact_on_the_floor_plane():
    payload = _surface_anchor_test_payload()
    before = _surface_anchor_material_heights(payload)
    assert 0.03 < before["left"].min() < 0.06  # sole floats ~4-5 cm off the floor
    from exercise_motion_pkg.foot_geometry import validate_material_shoes
    import numpy as np
    names = payload["jointNames"]
    points = np.asarray([[f["joints"][n] for n in names] for f in payload["frames"]], float)
    cursors = np.arange(len(payload["frames"]), dtype=float)
    guard_before = validate_material_shoes(
        payload, points, cursors, floor_limit=.002, contact_limit=.003)
    assert guard_before["passed"] is False
    assert guard_before["maximumSupportSurfaceContactErrorMeters"] > 0.03

    import math
    segments_before = [
        (math.dist(f["joints"]["left_hip"], f["joints"]["left_knee"]),
         math.dist(f["joints"]["left_knee"], f["joints"]["left_ankle"]))
        for f in payload["frames"]]

    def knee_angle(frame, side):
        u = np.asarray(frame["joints"][f"{side}_hip"]) - np.asarray(frame["joints"][f"{side}_knee"])
        v = np.asarray(frame["joints"][f"{side}_ankle"]) - np.asarray(frame["joints"][f"{side}_knee"])
        cosine = float(np.dot(u, v) / (np.linalg.norm(u) * np.linalg.norm(v)))
        return math.degrees(math.acos(max(-1.0, min(1.0, cosine))))

    left_knee_before = [knee_angle(f, "left") for f in payload["frames"]]
    right_knee_before = [knee_angle(f, "right") for f in payload["frames"]]
    report = apply_surface_support_anchor(payload)
    assert report["applied"] is True
    assert report["sides"]["left"]["movedFrames"] == len(payload["frames"])

    after = _surface_anchor_material_heights(payload)
    assert abs(after["left"].max()) < 1e-9
    assert abs(after["left"].min()) < 1e-9
    # The uncontacted foot moves with the body rather than through the floor:
    # a whole-body vertical shift grounds the sole without bending either
    # knee to absorb the sole-to-joint offset.
    assert after["right"].min() >= -0.002 - 1e-9
    # The guard now certifies the contact instead of passing it vacuously.
    points = np.asarray([[f["joints"][n] for n in names] for f in payload["frames"]], float)
    guard_after = validate_material_shoes(
        payload, points, cursors, floor_limit=.002, contact_limit=.003)
    assert guard_after["passed"] is True
    assert guard_after["maximumSupportSurfaceContactErrorMeters"] < 1e-9
    # The body height changes, not limb articulation: both bone lengths and
    # both knee angles are preserved.
    for frame, (hip_knee, knee_ankle) in zip(payload["frames"], segments_before):
        assert math.dist(frame["joints"]["left_hip"],
                         frame["joints"]["left_knee"]) == pytest.approx(hip_knee, abs=1e-12)
        assert math.dist(frame["joints"]["left_knee"],
                         frame["joints"]["left_ankle"]) == pytest.approx(knee_ankle, abs=1e-12)
    for frame, left_before, right_before in zip(
            payload["frames"], left_knee_before, right_knee_before):
        assert knee_angle(frame, "left") == pytest.approx(left_before, abs=1e-9)
        assert knee_angle(frame, "right") == pytest.approx(right_before, abs=1e-9)


def test_surface_support_anchor_leaves_uncontacted_clips_untouched():
    payload = _surface_anchor_test_payload()
    payload["sourceFootSupportEvidence"] = {"contacts": []}
    snapshot = copy.deepcopy(payload["frames"])
    report = apply_surface_support_anchor(payload)
    assert report["applied"] is False
    assert report["reason"] == "no_observed_ground_support"
    assert payload["frames"] == snapshot


def test_surface_support_anchor_closes_cyclic_blend_without_worsening_seam():
    from exercise_motion_pkg.loop_cycles import cycle_boundary_motion_metrics

    payload = _surface_anchor_test_payload(count=16)
    payload["fps"] = 30.0
    payload["loop"] = {"enabled": True}
    # Grounded run ends before the seam, so its carry-over taper wraps across
    # frames 15 -> 0. That is the cyclic blend that used to open the seam.
    payload["sourceFootSupportEvidence"] = {"contacts": [{
        "jointName": "left_foot", "contactState": "toe_only",
        "contactMotion": "stationary", "surfaceKind": "ground",
        "startRatio": 0.30, "endRatio": 0.70,
    }]}
    baseline_seam = bake.payload_loop_seam_joint_rms(payload)
    baseline_boundary = cycle_boundary_motion_metrics(payload, support_aware=False)

    report = apply_surface_support_anchor(payload)

    assert report["applied"] is True
    assert bake.payload_loop_seam_joint_rms(payload) <= baseline_seam + 1e-9
    corrected_boundary = cycle_boundary_motion_metrics(payload, support_aware=False)
    assert corrected_boundary["passed"] is True
    assert (
        corrected_boundary["maximumEndpointVelocityDifferenceMetersPerSecond"]
        <= corrected_boundary["endpointVelocityDifferenceLimitMetersPerSecond"]
    )
    material_heights = _surface_anchor_material_heights(payload)["left"]
    assert baseline_boundary["passed"] is True
    assert material_heights[4:11] == pytest.approx(0.0, abs=1e-6)


def _rigid_grip_test_payload(count=5, *, fixed_rig=None):
    """Two hands on one handle whose spacing drifts 30 mm across the clip."""
    frames = []
    for index in range(count):
        spacing = 0.22 + 0.06 * (index / max(1, count - 1))
        frames.append({"timeSec": index / 30.0, "joints": {
            "left_shoulder": [-0.2, 1.5, 0.0], "right_shoulder": [0.2, 1.5, 0.0],
            "left_elbow": [-0.15, 1.35, 0.06], "right_elbow": [0.15, 1.35, 0.06],
            "left_wrist": [-0.13, 1.27, 0.03], "right_wrist": [0.13, 1.27, 0.03],
            "left_hand": [-spacing / 2, 1.2, 0.0],
            "right_hand": [spacing / 2, 1.2, 0.0],
        }})
    payload = {
        "fps": 30.0,
        "jointNames": ["left_shoulder", "right_shoulder", "left_elbow", "right_elbow",
                       "left_wrist", "right_wrist", "left_hand", "right_hand"],
        "frames": frames,
        "equipmentConstraints": {"handRelationship": "rigid_pair"},
        "exerciseMotionContract": {
            "handRelationship": "rigid_pair",
            "implementSupportMode": "hands_only",
            "motionContext": {"primaryEquipment": {"type": "DUMBBELL"}},
        },
    }
    if fixed_rig is not None:
        payload["fixedRig"] = fixed_rig
    return payload


def _grip_max_spacing_error(payload):
    import numpy as np
    from exercise_motion_pkg.equipment_constraints import (
        calibrated_grip_constraint, validate_grip)
    names = payload["jointNames"]
    points = np.asarray(
        [[frame["joints"][name] for name in names] for frame in payload["frames"]], float)
    constraint = calibrated_grip_constraint(payload, points, names)
    return validate_grip(points, names, constraint)


def test_contract_rigid_grip_enforced_with_arm_bone_lengths_preserved():
    import numpy as np
    from exercise_motion_pkg import bake_and_rank as bake

    payload = _rigid_grip_test_payload()
    names = payload["jointNames"]
    points_before = np.asarray(
        [[frame["joints"][name] for name in names] for frame in payload["frames"]], float)
    before = _grip_max_spacing_error(payload)
    assert not before["passed"] and before["maximumSpacingErrorMeters"] > 0.005

    report = bake._enforce_contract_rigid_grip(payload)

    assert report["applied"] is True
    assert report["passedAfter"] is True
    after = _grip_max_spacing_error(payload)
    assert after["passed"] and after["maximumSpacingErrorMeters"] <= 0.005
    points_after = np.asarray(
        [[frame["joints"][name] for name in names] for frame in payload["frames"]], float)
    for upper, lower in (("left_shoulder", "left_elbow"), ("left_elbow", "left_hand"),
                         ("right_shoulder", "right_elbow"), ("right_elbow", "right_hand")):
        iu, il = names.index(upper), names.index(lower)
        length_before = np.linalg.norm(points_before[:, iu] - points_before[:, il], axis=1)
        length_after = np.linalg.norm(points_after[:, iu] - points_after[:, il], axis=1)
        assert np.allclose(length_before, length_after, atol=1e-9)


def test_contract_rigid_grip_is_a_noop_when_already_satisfied():
    from exercise_motion_pkg import bake_and_rank as bake

    payload = _rigid_grip_test_payload()
    for frame in payload["frames"]:
        frame["joints"]["left_hand"] = [-0.125, 1.2, 0.0]
        frame["joints"]["right_hand"] = [0.125, 1.2, 0.0]
    assert _grip_max_spacing_error(payload)["passed"]

    report = bake._enforce_contract_rigid_grip(payload)

    assert report["applied"] is False
    assert report["reason"] == "grip_already_satisfied"


def test_contract_rigid_grip_defers_to_fixed_rig_authority():
    from exercise_motion_pkg import bake_and_rank as bake

    payload = _rigid_grip_test_payload()
    payload["fixedRig"] = {"version": 1}

    report = bake._enforce_contract_rigid_grip(payload)

    assert report["applied"] is False
    assert report["reason"] == "fixed_rig_cannot_carry_non_rigid_arm_solve"
    # The keyframes must not be mutated when the rig owns articulation.
    assert not _grip_max_spacing_error(payload)["passed"]


def _spine_grip_payload():
    payload = _surface_anchor_test_payload()
    for frame in payload["frames"]:
        frame["joints"].update({
            "pelvis": [0.0, 0.55, 0.0], "spine1": [0.0, 0.66, 0.02],
            "spine2": [0.0, 0.80, 0.03], "spine3": [0.0, 0.92, 0.02],
            "neck": [0.0, 1.05, 0.0],
        })
    payload["jointNames"] = payload["jointNames"] + [
        "pelvis", "spine1", "spine2", "spine3", "neck"]
    return payload


def test_correction_skips_nonrigid_spine_repair_when_fixed_rig_present(monkeypatch):
    from exercise_motion_pkg import bake_and_rank as bake, anatomical_repair, contact_pinning

    calls = []
    monkeypatch.setattr(
        anatomical_repair, "enforce_spine_axis_alignment",
        lambda points, names: (calls.append(1), (points, {"applied": False, "reason": "test"}))[1])
    monkeypatch.setattr(contact_pinning, "apply_surface_support_anchor",
                        lambda payload: {"applied": False})

    rigless = _spine_grip_payload()
    bake.apply_source_contact_sequence_correction(
        rigless, rigless.get("sourceFootSupportEvidence"))
    assert calls  # the serialized-rig-free path still salvages the spine

    calls.clear()
    rigged = _spine_grip_payload()
    rigged["fixedRig"] = {"version": 1}
    bake.apply_source_contact_sequence_correction(
        rigged, rigged.get("sourceFootSupportEvidence"))
    assert not calls  # the rig is the articulation authority; never diverge keyframes
