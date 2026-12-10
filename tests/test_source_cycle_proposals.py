import math

from exercise_motion_pkg import bake_and_rank
from exercise_motion_pkg import loop_cycles
import pytest


@pytest.fixture(autouse=True)
def phase_only_boundary_fixture(monkeypatch):
    # These phase fixtures omit joint geometry; boundary behavior is tested separately.
    monkeypatch.setattr(loop_cycles, 'cycle_boundary_motion_metrics',
                        lambda *_args, **_kwargs: {'passed': True})


@pytest.mark.parametrize(('boundary_passed', 'support_verified', 'boundary_reasons', 'endpoint_gap'), [
    (True, False, [], 0.0),
    (True, True, [], 0.0),
    (False, False, ['source_support_wrap_unrepairable'], 0.0),
    (False, True, ['source_support_wrap_unrepairable'], 0.0),
    (False, True, ['source_boundary_tangents_incompatible'], 0.0),
    (False, True, ['source_support_wrap_unrepairable', 'source_boundary_tangents_incompatible'], 0.0),
    (True, False, [], 0.2),
    (False, True, ['source_support_wrap_unrepairable'], 0.2),
])
def test_source_validated_cycle_proposals_defers_only_supported_wrap_failures(
        monkeypatch, boundary_passed, support_verified, boundary_reasons, endpoint_gap):
    payload = {"frames": [{"joints": {"pelvis": [endpoint_gap if i == 6 else 0., 0., 0.]}}
                           for i in range(7)], "jointNames": ["pelvis"]}
    monkeypatch.setattr(bake_and_rank, "observable_motion_spec_for_contract", lambda _contract: object())
    monkeypatch.setattr(bake_and_rank, "dominant_observable_motion_phase_track", lambda *_args, **_kwargs: {})
    monkeypatch.setattr(bake_and_rank, "body_height_from_payload_frames", lambda _frames: 1.0)
    def no_cycle(*_args, **kwargs):
        kwargs['diagnostics']['endpointGapLimitMeters'] = 0.1
        return []
    monkeypatch.setattr(loop_cycles, "rank_loop_cycles", no_cycle)
    monkeypatch.setattr(loop_cycles, "slice_loop_cycle", lambda original, _choice: original)
    monkeypatch.setattr(loop_cycles, 'cycle_boundary_motion_metrics',
                        lambda *_args, **_kwargs: {
                            'passed': boundary_passed,
                            'rejectionReasons': boundary_reasons,
                        })
    from exercise_motion_pkg import controlled_motion
    monkeypatch.setattr(controlled_motion, '_verified_support_wrap_deferral',
                        lambda *_args, **_kwargs: support_verified)
    def boundary_reference(*_args, include_adjacent_boundary_evidence=False):
        assert include_adjacent_boundary_evidence is True
        return {}
    monkeypatch.setattr(bake_and_rank, "source_pose_reference_for_motion", boundary_reference)
    monkeypatch.setattr(
        bake_and_rank,
        "full_repetition_phase_completeness_metrics_from_source_pose_payload",
        lambda *_args, **_kwargs: {
            "required": True, "passed": True, "hasSingleMajorCycle": True,
        },
    )
    monkeypatch.setattr(
        bake_and_rank,
        "full_repetition_phase_completeness_metrics_from_payload",
        lambda *_args, **_kwargs: {
            "required": True, "passed": True, "hasSingleMajorCycle": True,
        },
    )

    accepted, diagnostics = bake_and_rank.source_validated_cycle_proposals(
        payload, source_pose={}, contract={}
    )

    assert accepted == ([{
        "startFrame": 0,
        "stopFrameExclusive": 7,
        "score": 1.0,
        "endpointGapMeters": 0.0,
        **({"sourceWrapDeferredToSupportInitialization": True} if support_verified and not boundary_passed else {}),
    }] if endpoint_gap <= 0.1 and (boundary_passed or (
        support_verified and boundary_reasons == ['source_support_wrap_unrepairable'])) else [])
    assert diagnostics[-1]["selectionSource"] == "whole_interval_source_and_output_phase"
    assert diagnostics[-1]['boundaryMotion']['passed'] is boundary_passed


def test_source_validated_cycle_proposals_rejects_unconfirmed_full_interval(monkeypatch):
    payload = {"frames": [{} for _ in range(7)], "jointNames": []}
    monkeypatch.setattr(bake_and_rank, "observable_motion_spec_for_contract", lambda _contract: object())
    monkeypatch.setattr(bake_and_rank, "dominant_observable_motion_phase_track", lambda *_args, **_kwargs: {})
    monkeypatch.setattr(bake_and_rank, "body_height_from_payload_frames", lambda _frames: 1.0)
    monkeypatch.setattr(loop_cycles, "rank_loop_cycles", lambda *_args, **_kwargs: [])
    monkeypatch.setattr(loop_cycles, "slice_loop_cycle", lambda original, _choice: original)
    monkeypatch.setattr(bake_and_rank, "source_pose_reference_for_motion", lambda *_args, **_kwargs: {})
    monkeypatch.setattr(
        bake_and_rank,
        "full_repetition_phase_completeness_metrics_from_source_pose_payload",
        lambda *_args, **_kwargs: {"required": True, "passed": False},
    )
    monkeypatch.setattr(
        bake_and_rank,
        "full_repetition_phase_completeness_metrics_from_payload",
        lambda *_args, **_kwargs: {"required": True, "passed": True},
    )

    accepted, diagnostics = bake_and_rank.source_validated_cycle_proposals(
        payload, source_pose={}, contract={}
    )

    assert accepted == []
    assert all(item.get('passed') is False for item in diagnostics)


def test_source_validated_cycle_proposals_rejects_partial_crop_and_keeps_full_interval_first(monkeypatch):
    payload = {"frames": [{"joints": {"pelvis": [0., 0., 0.]}} for _ in range(9)],
               "jointNames": ["pelvis"]}
    monkeypatch.setattr(bake_and_rank, "observable_motion_spec_for_contract", lambda _contract: object())
    monkeypatch.setattr(bake_and_rank, "dominant_observable_motion_phase_track", lambda *_args, **_kwargs: {})
    monkeypatch.setattr(bake_and_rank, "body_height_from_payload_frames", lambda _frames: 1.0)
    def one_crop(*_args, **kwargs):
        kwargs['diagnostics']['endpointGapLimitMeters'] = 0.1
        return [{"startFrame": 2, "stopFrameExclusive": 7, "score": 3.0}]
    monkeypatch.setattr(loop_cycles, "rank_loop_cycles", one_crop)
    monkeypatch.setattr(
        loop_cycles,
        "slice_loop_cycle",
        lambda original, selection: {
            **original,
            "frames": original["frames"] if selection["startFrame"] == 0 else original["frames"][2:7],
        },
    )
    monkeypatch.setattr(
        bake_and_rank,
        "source_pose_reference_for_motion",
        lambda _source, motion, **_kwargs: {"frames": motion["frames"], "jointNames": []},
    )

    def phase_metrics(actual, **_kwargs):
        full = len(actual["frames"]) == 9
        return {
            "required": True,
            "passed": True,
            "hasSingleMajorCycle": True,
            "dominantMotionRangeRatio": 1.0 if full else 0.5,
            "phaseSignalSignature": "same-approved-repetition",
        }

    monkeypatch.setattr(
        bake_and_rank, "full_repetition_phase_completeness_metrics_from_source_pose_payload", phase_metrics
    )
    monkeypatch.setattr(
        bake_and_rank, "full_repetition_phase_completeness_metrics_from_payload", phase_metrics
    )
    monkeypatch.setattr(
        bake_and_rank,
        "comparable_phase_motion_capture_ratio",
        lambda child, parent: child["dominantMotionRangeRatio"] / parent["dominantMotionRangeRatio"],
    )

    accepted, diagnostics = bake_and_rank.source_validated_cycle_proposals(
        payload, source_pose={}, contract={}
    )

    assert accepted[0]["startFrame"] == 0
    assert accepted[0]["stopFrameExclusive"] == 9
    assert all(choice.get("startFrame") != 2 for choice in accepted)
    rejected_crop = next(item for item in diagnostics if item.get("selection", {}).get("startFrame") == 2)
    assert rejected_crop["parentPhaseCaptureRatio"] == 0.5
    assert rejected_crop["passed"] is False


def test_multi_repetition_parent_without_approved_phase_envelope_stays_unresolved(monkeypatch):
    payload = {"frames": [{} for _ in range(18)], "jointNames": []}
    crop_choice = {
        "startFrame": 2,
        "stopFrameExclusive": 7,
        "score": 3.0,
        "minimumRetainedRangeRatio": 0.92,
    }
    monkeypatch.setattr(bake_and_rank, "observable_motion_spec_for_contract", lambda _contract: object())
    monkeypatch.setattr(bake_and_rank, "dominant_observable_motion_phase_track", lambda *_args, **_kwargs: {})
    monkeypatch.setattr(bake_and_rank, "body_height_from_payload_frames", lambda _frames: 1.0)
    monkeypatch.setattr(loop_cycles, "rank_loop_cycles", lambda *_args, **_kwargs: [crop_choice])
    monkeypatch.setattr(
        loop_cycles,
        "slice_loop_cycle",
        lambda original, selection: {
            **original,
            "frames": original["frames"][selection["startFrame"]:selection["stopFrameExclusive"]],
        },
    )
    monkeypatch.setattr(
        bake_and_rank,
        "source_pose_reference_for_motion",
        lambda _source, motion: {"frames": motion["frames"], "jointNames": []},
    )

    def phase_metrics(actual, **_kwargs):
        single = len(actual["frames"]) < 18
        return {
            "required": True,
            "passed": True,
            "hasSingleMajorCycle": single,
            "dominantMotionRangeRatio": 1.0 if single else 2.0,
            "phaseSignalSignature": "same-approved-repetition",
        }

    monkeypatch.setattr(
        bake_and_rank, "full_repetition_phase_completeness_metrics_from_source_pose_payload", phase_metrics
    )
    monkeypatch.setattr(
        bake_and_rank, "full_repetition_phase_completeness_metrics_from_payload", phase_metrics
    )
    monkeypatch.setattr(
        bake_and_rank,
        "comparable_phase_motion_capture_ratio",
        lambda child, parent: child["dominantMotionRangeRatio"] / parent["dominantMotionRangeRatio"],
    )

    accepted, diagnostics = bake_and_rank.source_validated_cycle_proposals(
        payload, source_pose={}, contract={}
    )

    assert accepted == []
    crop_diagnostic = next(item for item in diagnostics if item.get("selection") == crop_choice)
    assert crop_diagnostic["parentSourcePhase"]["hasSingleMajorCycle"] is False
    assert crop_diagnostic["parentPhaseCaptureSource"] is None
    assert crop_diagnostic["parentPhaseCaptureRatio"] is None
    assert crop_diagnostic["needsReview"] is True
    assert crop_diagnostic["reason"] == "parent_phase_coverage_unresolved"


def test_multi_repetition_source_phase_uses_independently_validated_execution_ranges():
    contract = {
        "movementType": "repetition", "completionMode": "return_to_start",
        "requiresReturnToStart": True,
        "observableMotionSpec": {
            "schemaVersion": 1, "primaryMovingRegions": ["hands"],
            "referenceRegions": ["torso"], "primaryAxis": "vertical",
            "motionPattern": "joint_travel", "requiresReturnToStart": True,
            "oneWayPartialIsInvalid": True, "mustShowFullCycle": True,
            "mustBeVisibleRegions": ["hands", "torso"],
        },
    }

    for values in (
        [.5, .6, 1, .7, .2, 0, .2, .7, 1, .7, .2, 0],
        [.5, .4, 0, .3, .8, 1, .8, .3, 0, .3, .8, 1],
    ):
        frames = []
        for index, value in enumerate(values):
            joints = {
                "pelvis": [0, .5, 0], "hips": [0, .5, 0],
                "left_shoulder": [-.1, .8, 0], "right_shoulder": [.1, .8, 0],
                "left_hip": [-.1, .5, 0], "right_hip": [.1, .5, 0],
                "left_knee": [-.1, .3, 0], "right_knee": [.1, .3, 0],
                "left_ankle": [-.1, 0, 0], "right_ankle": [.1, 0, 0],
                "left_wrist": [-.1, .5 + value * .4, 0],
                "right_wrist": [.1, .5 + value * .4, 0],
            }
            frames.append({"sourceTimeSec": float(index), "joints": joints})
        source = {"frames": frames, "jointNames": list(frames[0]["joints"]), "rootJoint": "pelvis"}
        parent = bake_and_rank.full_repetition_phase_completeness_metrics_from_source_pose_payload(
            source, exercise_name="", ranking_payload={"exerciseMotionContract": contract})
        assert parent["passed"] is False
        assert parent["hasSingleMajorCycle"] is False
        assert parent["hasCompleteMajorCycle"] is True

        references = bake_and_rank.source_phase_reference_intervals(source, contract, parent)

        assert len(references) == 2
        assert all(item["source"] == "validated_source_execution" for item in references)


def test_source_execution_reference_requires_time_overlap_and_matching_phase(monkeypatch):
    source = {"frames": [{"sourceTimeSec": float(index)} for index in range(13)]}
    references = [{"startFrame": 0, "stopFrameExclusive": 7,
                   "metrics": {"dominantMotionRangeRatio": 1.0}}]
    candidate = {"frames": [{"sourceTimeSec": float(index)} for index in range(7)]}
    parent_metrics = {"required": True, "passed": True, "hasSingleMajorCycle": True}
    monkeypatch.setattr(bake_and_rank, "comparable_phase_motion_capture_ratio", lambda *_args: .8)

    reference, details = bake_and_rank.source_phase_reference_for_interval(
        references, candidate, source, parent_metrics)

    assert reference is references[0]
    assert details["phaseMotionCaptureRatio"] == .8
    assert details["sourceExecutionOverlapRatio"] == 1.0
    crossing = {"frames": [{"sourceTimeSec": float(index)} for index in range(2, 11)]}
    reference, details = bake_and_rank.source_phase_reference_for_interval(
        references, crossing, source, parent_metrics)
    assert reference is None
    assert details is None
    ambiguous_references = [
        {"startFrame": 0, "stopFrameExclusive": 11, "metrics": {"dominantMotionRangeRatio": 1.0}},
        {"startFrame": 2, "stopFrameExclusive": 13, "metrics": {"dominantMotionRangeRatio": 1.0}},
    ]
    ambiguous_candidate = {"frames": [{"sourceTimeSec": float(index)} for index in range(1, 12)]}
    reference, details = bake_and_rank.source_phase_reference_for_interval(
        ambiguous_references, ambiguous_candidate, source, parent_metrics)
    assert reference is None
    assert details is None


def test_multi_repetition_reference_requires_contract_observable_target():
    source = {"frames": [{"sourceTimeSec": float(index), "joints": {}}
                          for index in range(12)], "jointNames": [], "rootJoint": "pelvis"}
    parent = {"required": True, "passed": False, "hasSingleMajorCycle": False,
              "hasCompleteMajorCycle": True}

    references = bake_and_rank.source_phase_reference_intervals(
        source, {"requiresReturnToStart": True}, parent)

    assert references == []
    approved_single = {**parent, "passed": True, "hasSingleMajorCycle": True}
    references = bake_and_rank.source_phase_reference_intervals(
        source, {"requiresReturnToStart": True}, approved_single)
    assert references[0]["source"] == "approved_single_repetition_phase"


def test_selected_cycle_interval_preflight_checks_the_exact_declared_interval(monkeypatch):
    payload = {
        "frames": [{} for _ in range(7)],
        "artifactState": {
            "selectionEvidence": {
                "cycleSelection": {
                    "interval": {"startFrame": 4, "endFrame": 10},
                },
            },
        },
    }
    source = {"frames": ["source"]}
    observed = {"frames": ["matched-source"]}
    monkeypatch.setattr(
        bake_and_rank,
        "source_pose_reference_for_motion",
        lambda actual_source, actual_motion: observed
        if actual_source is source and actual_motion is payload
        else None,
    )
    monkeypatch.setattr(
        bake_and_rank,
        "full_repetition_phase_completeness_metrics_from_source_pose_payload",
        lambda actual, **_kwargs: {"required": True, "passed": False}
        if actual is observed
        else {"required": True, "passed": True},
    )
    monkeypatch.setattr(
        bake_and_rank,
        "full_repetition_phase_completeness_metrics_from_payload",
        lambda actual, **_kwargs: {"required": True, "passed": True}
        if actual is payload
        else {"required": True, "passed": False},
    )

    result = bake_and_rank.selected_interval_source_phase_preflight(
        payload, source_pose=source, contract={}
    )

    assert result["selection"]["source"] == (
        "artifactState.selectionEvidence.cycleSelection"
    )
    assert result["sourcePhase"] == {"required": True, "passed": False}
    assert result["outputPhase"] == {"required": True, "passed": True}
    assert result["passed"] is False


def test_selected_interval_output_phase_near_miss_remains_repairable(monkeypatch):
    payload = {"frames": [{} for _ in range(7)], "loopCycleSelection": {"startFrame": 0}}
    monkeypatch.setattr(bake_and_rank, "source_pose_reference_for_motion", lambda *_args: {})
    monkeypatch.setattr(
        bake_and_rank,
        "full_repetition_phase_completeness_metrics_from_source_pose_payload",
        lambda *_args, **_kwargs: {"required": True, "passed": True},
    )
    monkeypatch.setattr(
        bake_and_rank,
        "full_repetition_phase_completeness_metrics_from_payload",
        lambda *_args, **_kwargs: {"required": True, "passed": False},
    )

    result = bake_and_rank.selected_interval_source_phase_preflight(
        payload, source_pose={}, contract={}
    )

    assert result["outputPhase"]["passed"] is False
    assert result["passed"] is True


def test_source_cut_allows_separated_complete_pair_only_with_explicit_bilateral_once_requirement(monkeypatch):
    from exercise_motion_pkg import kinematic_cut

    frames = [kinematic_cut.PoseFrame(float(index), 1.0, {}) for index in range(10)]
    signal = kinematic_cut.SignalResult(
        times=tuple(float(index) for index in range(10)),
        signal=tuple(float(index) for index in range(10)),
        energy=tuple(0.0 for _ in range(10)),
        explained_variance_ratio=1.0,
        body_scale=1.0,
        mean_confidence=1.0,
        joint_coverage=1.0,
    )
    cycles = [
        kinematic_cut.Cycle(0.0, 3.0, 0.8, 3.0, 1.0),
        kinematic_cut.Cycle(5.0, 8.0, 0.8, 3.0, 6.0),
    ]
    monkeypatch.setattr(kinematic_cut, "detect_cycles", lambda _signal: cycles)
    monkeypatch.setattr(kinematic_cut, "_boundary_state_score", lambda *_args: 1.0)
    monkeypatch.setattr(kinematic_cut, "_peak_state_score", lambda *_args: 0.0)
    monkeypatch.setattr(kinematic_cut, "_has_usable_pose_constraints", lambda _constraints: False)

    base = {"completionMode": "return_to_start", "playbackMode": "once"}
    explicit = {
        **base,
        "bilateralExecution": {"required": True, "coverage": "both_sides"},
    }

    proposal = kinematic_cut._cycle_proposals(
        frames, signal, explicit, max_proposals=2, include_complete_pairs=True
    )
    assert any(item.policy == "once_pair" and
               item.stats["completeMemberIntervals"] == [
                   {"startSeconds": 0.0, "peakSeconds": 1.0, "endSeconds": 3.0},
                   {"startSeconds": 5.0, "peakSeconds": 6.0, "endSeconds": 8.0},
               ] for item in proposal)

    missing_requirement = kinematic_cut._cycle_proposals(
        frames, signal, base, max_proposals=2, include_complete_pairs=True
    )
    invalid_pair = kinematic_cut._cycle_proposals(
        frames, signal,
        {**explicit, "bilateralExecution": {"required": False, "coverage": "both_sides"}},
        max_proposals=2, include_complete_pairs=True,
    )
    assert not any(item.policy == "once_pair" for item in missing_requirement)
    assert not any(item.policy == "once_pair" for item in invalid_pair)


# ---------------------------------------------------------------------------
# Astra-proven candidate-local parent execution reference (bake_and_rank.py)
#
# Exact 419-frame source input: the whole-clip dominant (shoulder) signal
# carries the approved one-cycle label for the full 13.95s while the proposals
# pass on the right-arm track.  Both retained intervals [0,59) and [342,403)
# pass their own source/output phase and must resolve parent coverage through
# the candidate's SAME moving/reference group and axis re-observed in the
# independent surrounding parent frames (native timestamps, observed turns,
# unique overlap).  Truncating the parent pose below the second execution must
# keep that proposal unresolved: no gap bridging, no self-normalized range,
# no relaxed coverage.
# ---------------------------------------------------------------------------

ASTRA_CONTRACT = {
    "movementType": "repetition", "completionMode": "return_to_start",
    "requiresReturnToStart": True,
    "observableMotionSpec": {
        "schemaVersion": 1,
        "primaryMovingRegions": ["shoulders", "upper_limb"],
        "referenceRegions": ["hips"], "primaryAxis": "vertical",
        "motionPattern": "joint_travel", "requiresReturnToStart": True,
        "oneWayPartialIsInvalid": True, "mustShowFullCycle": True,
        "mustBeVisibleRegions": ["shoulders", "upper_limb", "hips"],
    },
}
ASTRA_FRAME_COUNT = 419
ASTRA_FPS = 30.0
ASTRA_REP_STARTS = [0, 59, 118, 177, 236, 295, 342, 403]
# The final rep keeps rising past the pose horizon: video tail 419-483 has no
# pose, which is source-coverage evidence, not proof that executions stopped.
ASTRA_REP_ENDS = [59, 118, 177, 236, 295, 342, 403, 10 ** 6]
ASTRA_JOINT_NAMES = [
    "pelvis", "hips", "left_hip", "right_hip", "left_knee", "right_knee",
    "left_ankle", "right_ankle", "left_shoulder", "right_shoulder",
    "left_elbow", "left_wrist", "left_hand",
    "right_elbow", "right_wrist", "right_hand",
]


def _astra_arm_y(t, amp, base=1.02):
    for s, e in zip(ASTRA_REP_STARTS, ASTRA_REP_ENDS):
        if s <= t < e:
            if t < s + 2:
                return base
            if t < s + 17:
                return base + amp * (t - (s + 2)) / 15.0
            if t < e - 12:
                return base + amp
            if t < e - 2:
                return base + amp * (1 - (t - (e - 12)) / 10.0)
            return base
    return base


def _astra_shoulders_y(t):
    return 1.35 + 0.62 * math.sin(math.pi * t / (ASTRA_FRAME_COUNT - 1)) ** 2


def _astra_frames(hole_start=None):
    frames = []
    for index in range(ASTRA_FRAME_COUNT):
        right = _astra_arm_y(index, 0.40)
        left = _astra_arm_y(index, 0.34)
        shoulder = _astra_shoulders_y(index)
        if index == ASTRA_FRAME_COUNT - 1:
            shoulder += 0.002
        joints = {
            "pelvis": [0.0, 0.95, 0.0], "hips": [0.0, 0.95, 0.0],
            "left_hip": [-0.1, 0.95, 0.0], "right_hip": [0.1, 0.95, 0.0],
            "left_knee": [-0.1, 0.5, 0.0], "right_knee": [0.1, 0.5, 0.0],
            "left_ankle": [-0.1, 0.05, 0.0], "right_ankle": [0.1, 0.05, 0.0],
            "left_shoulder": [-0.1, shoulder, 0.0],
            "right_shoulder": [0.1, shoulder, 0.0],
        }
        truncated = hole_start is not None and index >= hole_start
        if not truncated:
            joints["right_elbow"] = [0.15, right, 0.0]
            joints["right_wrist"] = [0.18, right, 0.0]
            joints["right_hand"] = [0.20, right, 0.0]
            joints["left_elbow"] = [-0.15, left, 0.0]
            joints["left_wrist"] = [-0.18, left, 0.0]
            joints["left_hand"] = [-0.20, left, 0.0]
        frames.append({"sourceTimeSec": index / ASTRA_FPS, "joints": joints})
    return frames


def _install_astra_replay(monkeypatch, hole_start=None):
    frames = _astra_frames(hole_start)
    source_pose = {"frames": frames, "jointNames": ASTRA_JOINT_NAMES,
                   "rootJoint": "pelvis", "sourceVideoSha256": "exact-419f"}
    payload = {"frames": frames, "jointNames": ASTRA_JOINT_NAMES, "rootJoint": "pelvis"}
    monkeypatch.setattr(
        loop_cycles, "rank_loop_cycles",
        lambda *_args, **kwargs: (kwargs["diagnostics"].update({"endpointGapLimitMeters": 0.0}) or [
            {"startFrame": 0, "stopFrameExclusive": 59, "score": 4.0},
            {"startFrame": 342, "stopFrameExclusive": 403, "score": 3.5},
        ]),
    )
    monkeypatch.setattr(
        loop_cycles, "slice_loop_cycle",
        lambda original, selection: {
            **original,
            "frames": original["frames"][
                selection["startFrame"]:selection["stopFrameExclusive"]],
        },
    )
    from exercise_motion_pkg import controlled_motion
    monkeypatch.setattr(controlled_motion, "_verified_support_wrap_deferral",
                        lambda *_args, **_kwargs: False)
    monkeypatch.setattr(
        bake_and_rank, "source_pose_reference_for_motion",
        lambda _source, motion, **_kwargs: {
            "frames": motion["frames"], "jointNames": motion["jointNames"],
            "rootJoint": "pelvis",
        },
    )
    return payload, source_pose


def test_single_cycle_parent_label_accepts_both_retained_intervals_via_candidate_local_reference(monkeypatch):
    payload, source_pose = _install_astra_replay(monkeypatch)

    accepted, diagnostics = bake_and_rank.source_validated_cycle_proposals(
        payload, source_pose=source_pose, contract=ASTRA_CONTRACT)

    assert [(item["startFrame"], item["stopFrameExclusive"]) for item in accepted] == [
        (0, 59), (342, 403)]
    by_start = {item["selection"]["startFrame"]: item
                for item in diagnostics if isinstance(item.get("selection"), dict)
                and "reason" in item}
    assert set(by_start) == {0, 342}
    for start, reference_interval in ((0, (0, 66)), (342, (338, 410))):
        item = by_start[start]
        assert item["passed"] is True and item["reason"] is None
        assert item["needsReview"] is False
        # The whole-clip gate still owns the one-cycle label; it was kept, not
        # relaxed, and is no longer treated as the coverage reference.
        assert item["parentSourcePhase"]["hasSingleMajorCycle"] is True
        assert item["parentSourcePhase"]["dominantJoint"] == "left_shoulder+right_shoulder"
        # The candidate passes on its own right-arm signal...
        assert item["sourcePhase"]["passed"] is True
        assert item["sourcePhase"]["hasSingleMajorCycle"] is True
        assert item["sourcePhase"]["dominantJoint"] == "right_hand+right_wrist+right_elbow"
        # ...resolved against an execution independently observed in the parent
        # on that same group/axis/reference, never the candidate's own range.
        assert item["parentPhaseCaptureSource"] == "candidate_local_parent_execution_reference"
        assert (item["parentPhaseCaptureRatio"]
                >= bake_and_rank.MOVEMENT_CUT_MIN_SOURCE_MOTION_COVERAGE_RATIO)
        reference = item["sourceExecutionReference"]
        interval = reference["sourceExecutionInterval"]
        assert (interval["startFrame"], interval["stopFrameExclusive"]) == reference_interval
        assert interval["startTimeSec"] == pytest.approx(reference_interval[0] / ASTRA_FPS)
        assert interval["endTimeSec"] == pytest.approx((reference_interval[1] - 1) / ASTRA_FPS)


def test_truncated_parent_pose_keeps_dependent_interval_unresolved(monkeypatch):
    # Pose data stops mid second execution: the parent can no longer observe
    # the surrounding turns continuously, so bridging to the candidate's own
    # range (or a partial parent scan) must not fake coverage.
    payload, source_pose = _install_astra_replay(monkeypatch, hole_start=388)

    accepted, diagnostics = bake_and_rank.source_validated_cycle_proposals(
        payload, source_pose=source_pose, contract=ASTRA_CONTRACT)

    assert accepted == []
    by_start = {item["selection"]["startFrame"]: item
                for item in diagnostics if isinstance(item.get("selection"), dict)
                and "reason" in item}
    for item in by_start.values():
        assert item["passed"] is False
        assert item["reason"] == "parent_phase_coverage_unresolved"
        assert item["needsReview"] is True


def test_candidate_local_reference_requires_loop_required_passing_candidate_signal():
    frames = _astra_frames()
    source_pose = {"frames": frames, "jointNames": ASTRA_JOINT_NAMES, "rootJoint": "pelvis"}
    parent = {
        "required": True, "passed": True, "hasSingleMajorCycle": True,
        "hasCompleteMajorCycle": True, "dominantJoint": "left_shoulder+right_shoulder",
        "dominantAxis": 1, "dominantMotionRangeRatio": 0.33,
    }
    # One-shot/non-required candidate: no candidate-local scan at all.
    assert bake_and_rank.source_phase_reference_intervals(
        source_pose, ASTRA_CONTRACT, parent,
        candidate_signal={"required": False, "passed": True}) == []
    assert bake_and_rank.source_phase_reference_intervals(
        source_pose, ASTRA_CONTRACT, parent,
        candidate_signal={"required": True, "passed": False}) == []
    # A root-relative or joint-angle track has no moving/reference group to
    # project onto the parent; the whole-parent comparison remains the gate.
    assert bake_and_rank.source_phase_reference_intervals(
        source_pose, ASTRA_CONTRACT, parent,
        candidate_signal={
            "required": True, "passed": True, "hasSingleMajorCycle": True,
            "dominantJoint": "right_elbow_flexion", "dominantAxis": "angle",
            "dominantJointSelection": "returning_joint_angle",
        }) == []
    # Without a candidate signal the approved single-cycle parent shortcut is
    # unchanged (the pre-defect contract).
    whole = bake_and_rank.source_phase_reference_intervals(source_pose, ASTRA_CONTRACT, parent)
    assert whole[0]["source"] == "approved_single_repetition_phase"
    assert whole[0]["stopFrameExclusive"] == ASTRA_FRAME_COUNT


def test_candidate_local_execution_references_cut_from_parent_turns_with_comparable_ranges():
    frames = _astra_frames()
    source_pose = {"frames": frames, "jointNames": ASTRA_JOINT_NAMES, "rootJoint": "pelvis"}
    parent = {
        "required": True, "passed": True, "hasSingleMajorCycle": True,
        "hasCompleteMajorCycle": True, "dominantJoint": "left_shoulder+right_shoulder",
        "dominantAxis": 1, "dominantMotionRangeRatio": 0.33,
    }
    candidate_signal = {
        "required": True, "passed": True, "hasSingleMajorCycle": True,
        "dominantJoint": "right_hand+right_wrist+right_elbow", "dominantAxis": 1,
        "dominantJointSelection": "observable_motion_spec_relative",
        "dominantReferenceJoint": "pelvis+root+hips+left_hip+right_hip",
        "dominantMotionRangeRatio": 0.29,
    }

    references = bake_and_rank.source_phase_reference_intervals(
        source_pose, ASTRA_CONTRACT, parent, candidate_signal=candidate_signal)

    assert references
    assert all(item["source"] == "candidate_local_parent_execution_reference"
               for item in references)
    # Every reference is strictly inside the parent observation - never the
    # whole 419-frame clip - and is measured on the candidate signal itself.
    assert max(item["stopFrameExclusive"] for item in references) <= ASTRA_FRAME_COUNT
    assert all(item["stopFrameExclusive"] - item["startFrame"] < ASTRA_FRAME_COUNT
               for item in references)
    for item in references:
        assert item["metrics"]["dominantJoint"] == candidate_signal["dominantJoint"]
        assert item["metrics"]["dominantAxis"] == 1
        assert item["metrics"]["measuredOn"] == "candidate_signal_parent_observation"
        assert item["metrics"]["hasSingleMajorCycle"] is True
    # The proven retained intervals resolve to their own parent executions.
    assert any(item["startFrame"] == 0 for item in references)
    assert any(item["startFrame"] <= 342 and item["stopFrameExclusive"] >= 403
               for item in references)
