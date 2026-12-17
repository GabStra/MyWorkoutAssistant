"""CPU-only phase-owner controls; pose evidence never grants source admission."""
import copy
import hashlib
import json
from pathlib import Path

import pytest

from exercise_motion_pkg import bake_and_rank as bake
from exercise_motion_pkg.source_frame_clock import load_verified_source_frame_clock


def _pose(values):
    frames = []
    for index, value in enumerate(values):
        joints = {
            "pelvis": [0., 0., 0.],
            "left_shoulder": [0., 1., 0.],
            "left_wrist": [value, .5, 0.],
            "left_ankle": [0., -1., 0.],
        }
        frames.append({"sourceTimeSec": index / 10., "joints": joints,
                       "jointConfidence": {name: .9 for name in joints}})
    return {"rootJoint": "pelvis", "jointNames": list(frames[0]["joints"]), "frames": frames}


def _run(pose):
    return bake.full_repetition_phase_completeness_metrics_from_source_pose_payload(
        pose, exercise_name="", ranking_payload={"exerciseMotionContract": {
            "completionMode": "return_to_start",
            "observableMotionSpec": {
                "primaryMovingRegions": ["upper_limb"], "referenceRegions": ["pelvis"],
                "primaryAxis": "horizontal", "motionPattern": "other",
                "requiresReturnToStart": True, "mustShowFullCycle": True,
            },
        }})


def test_pose_binding_preserves_nonzero_pts_origin_and_rejects_off_grid(tmp_path, monkeypatch):
    from exercise_motion_pkg import source_frame_clock

    video = tmp_path / 'selected.mp4'
    video.write_bytes(b'video')
    source_frame_clock.source_frame_clock_path_for_video(video).write_text('{}')
    digest = hashlib.sha256(video.read_bytes()).hexdigest()
    clock = {
        'outputVideoSha256': digest,
        'frames': [{'sourceFrameIndex': 10 + i} for i in range(3)],
        'outputPtsVerification': {'timestampsSec': [.033, .133, .233], 'timeBaseSec': .001},
    }
    monkeypatch.setattr(source_frame_clock, 'load_verified_source_frame_clock', lambda *_a, **_kw: clock)
    pose = _pose([0., .1, .2])
    pose['sourceTimeOriginSec'] = 0.
    for frame in pose['frames']:
        frame['detectorJoints'] = copy.deepcopy(frame['joints'])
        frame['detectorJointConfidence'] = copy.deepcopy(frame['jointConfidence'])
    joined = bake.bind_cached_pose_association_to_verified_clock(
        source_pose_payload=copy.deepcopy(pose), source_video_path=video, source_video_sha256=digest)
    assert joined is not None
    frames = joined[0]['frames']
    assert [frame['sourceFrameOrdinal'] for frame in frames] == [0, 1, 2]
    assert frames[0]['sourceTimeSec'] == 0.
    assert frames[0]['sourcePtsTimeSec'] == pytest.approx(.033)
    assert frames[0]['sourcePtsOriginSec'] == pytest.approx(.033)
    sparse = copy.deepcopy(pose)
    del sparse['frames'][1]
    bound_sparse = bake.bind_cached_pose_association_to_verified_clock(
        source_pose_payload=sparse, source_video_path=video, source_video_sha256=digest)
    assert bound_sparse is not None
    assert [frame['sourceFrameOrdinal'] for frame in bound_sparse[0]['frames']] == [0, 2]
    grid = bound_sparse[0]['sourceFrameClockEvidence']['exposures']
    assert [row['ordinal'] for row in grid] == [0, 1, 2]
    assert [row['sourceTimeSec'] for row in grid] == pytest.approx([0., .1, .2])
    shifted = copy.deepcopy(pose)
    shifted['frames'][1]['sourceTimeSec'] += .001
    assert bake.bind_cached_pose_association_to_verified_clock(
        source_pose_payload=shifted, source_video_path=video, source_video_sha256=digest) is None


def test_bounded_phase_track_uses_verified_exposure_identity_without_inventing_frames(monkeypatch):
    pose = _pose([0., .2, .4, .6, .8, 1., .8, .6, .4, .2, 0.])
    video_hash, clock_hash = 'a' * 64, 'b' * 64
    pose['sourceVideoSha256'] = video_hash
    pose['sourceFrameClockEvidence'] = {
        'verified': True, 'sourceVideoSha256': video_hash, 'clockSha256': clock_hash,
        'timeBaseSec': 1. / 30., 'ptsOriginSec': 0., 'poseTimeOriginSec': 0.,
        'exposures': [{'ordinal': i, 'sourceTimeSec': i / 30., 'ptsTicks': i}
                      for i in range(len(pose['frames']))],
    }
    for i, frame in enumerate(pose['frames']):
        frame.update(sourceTimeSec=i / 30., sourceFrameOrdinal=i, sourcePtsTicks=i,
                     sourceVideoSha256=video_hash, sourceFrameClockSha256=clock_hash,
                     _verifiedSourcePoseAssociationAuthority=bake._SOURCE_PHASE_ASSOCIATION_AUTHORITY)
    complete_frames = list(pose['frames'])
    del pose['frames'][2]
    frames = pose['frames']
    track = {'joint': 'left_wrist', 'referenceJoint': 'pelvis',
             'sampleFrameIndices': list(range(len(frames))),
             'values': [frame['joints']['left_wrist'][0] for frame in frames]}
    result = bake._bounded_phase_track_on_verified_exposures(pose, frames, track)
    assert result is not None
    assert result['values'][2] == pytest.approx(.4)
    assert result['sampleProvenance'][2] == 'inferred_linear_interpolation'
    assert 2 not in result['frameIndexByExposure']
    assert len(frames) == 10  # no pose frame was fabricated

    cropped = complete_frames[3:9]
    partial = {**track, 'sampleFrameIndices': [0, 1, 3, 4, 5],
               'values': [.6, .8, .8, .6, .4]}
    local = bake._bounded_phase_track_on_verified_exposures(
        pose, cropped, partial, window=range(3, 9))
    assert local['values'][2] == pytest.approx(.8)
    assert local['sampleProvenance'][2] == 'inferred_linear_interpolation'
    assert local['sourceTimesSec'][0] == pytest.approx(3 / 30)
    assert bake._bounded_phase_track_on_verified_exposures(
        pose, cropped, partial, window=range(2, 8)) is None

    # Exercise the actual phase owner. Role indices must refer back to the
    # sparse pose array, not accidentally shift by the missing exposure.
    selected = {**track, 'axis': 0, 'selection': 'test', 'range': 1.}
    monkeypatch.setattr(bake, 'preferred_repetition_phase_track', lambda *_args: selected)
    metrics = _run(pose)
    assert metrics['passed'] is True
    assert metrics['phaseEvidenceCoverage']['reason'] == 'source_phase_bounded_inferred_scalar_track'
    assert metrics['phaseEvidenceCoverage']['inferredExposureIndices'] == [2]
    assert frames[metrics['maxFrameIndex']]['sourceFrameOrdinal'] == 4
    from exercise_motion_pkg.source_evidence import return_cycle_evidence_choices
    inventory = [{'id': f'frame-{i}', 'timestampSeconds': frame['sourceTimeSec'],
                  'sampling': 'motion'} for i, frame in enumerate(frames)]
    choices = return_cycle_evidence_choices(metrics, pose, inventory)
    assert choices is not None
    assert choices['roleTimes']['excursion'] == pytest.approx(4. / 30.)
    selected['sampleFrameIndices'] = [i for i in range(len(frames)) if i != 3]
    selected['values'] = [frame['joints']['left_wrist'][0]
                          for i, frame in enumerate(frames) if i != 3]
    sparse_track_metrics = _run(pose)
    assert sparse_track_metrics['passed'] is True
    assert sparse_track_metrics['sampleFrameIndices'] == list(range(len(frames)))
    assert return_cycle_evidence_choices(sparse_track_metrics, pose, inventory) is not None
    invalid_clock = copy.deepcopy(pose)
    invalid_clock['sourceFrameClockEvidence']['clockSha256'] = 'c' * 64
    assert return_cycle_evidence_choices(metrics, invalid_clock, inventory) is None
    boundary_pose = {**pose, 'frames': [frame for frame in complete_frames
                                        if frame['sourceFrameOrdinal'] != 1]}
    selected['sampleFrameIndices'] = list(range(len(boundary_pose['frames'])))
    selected['values'] = [frame['joints']['left_wrist'][0] for frame in boundary_pose['frames']]
    boundary_metrics = _run(boundary_pose)
    assert boundary_metrics['passed'] is True
    assert boundary_metrics['phaseEvidenceCoverage']['inferredExposureIndices'] == [1]
    assert any(None in (run['startFrameIndex'], run['endFrameIndex'])
               for run in boundary_metrics['majorPhaseRuns'])
    selected['values'] = [float(frame['sourceFrameOrdinal']) for frame in frames]
    assert _run(pose)['passed'] is False  # interpolation cannot make a one-way action return
    role_pose = {**pose, 'frames': [frame for frame in complete_frames
                                    if frame['sourceFrameOrdinal'] != 4]}
    selected['sampleFrameIndices'] = list(range(len(role_pose['frames'])))
    selected['values'] = [frame['joints']['left_wrist'][0] for frame in role_pose['frames']]
    unresolved_role = _run(role_pose)
    assert unresolved_role['passed'] is False
    assert unresolved_role['reason'] == 'source_phase_inferred_role_identity_unresolved'
    assert unresolved_role['unresolvedRoleExposureOrdinals'] == [4]

    forged = dict(pose, sourceVideoSha256='c' * 64)
    assert bake._bounded_phase_track_on_verified_exposures(forged, frames, track) is None
    irregular = copy.deepcopy(pose)
    irregular['sourceFrameClockEvidence']['exposures'][3]['sourceTimeSec'] += .005
    assert bake._bounded_phase_track_on_verified_exposures(irregular, frames, track) is None
    unbound = [dict(frame) for frame in frames]
    unbound[1].pop('_verifiedSourcePoseAssociationAuthority')
    assert bake._bounded_phase_track_on_verified_exposures(pose, unbound, track) is None
    low = [dict(frame) for frame in frames]
    low[1]['jointConfidence'] = {**low[1]['jointConfidence'], 'left_wrist': .1}
    assert bake._bounded_phase_track_on_verified_exposures(pose, low, track) is None
    omitted_low = {**track, 'sampleFrameIndices': [i for i in range(len(low)) if i != 1],
                   'values': [frame['joints']['left_wrist'][0]
                              for i, frame in enumerate(low) if i != 1]}
    assert bake._bounded_phase_track_on_verified_exposures(pose, low, omitted_low) is None
    missing_exposure = copy.deepcopy(pose)
    del missing_exposure['sourceFrameClockEvidence']['exposures'][3]
    assert bake._bounded_phase_track_on_verified_exposures(missing_exposure, frames, track) is None


@pytest.mark.parametrize("values,passed", [
    ([0., 1., 2., 3., 3., 2., 1., 0.], True),
    (list(map(float, range(8))), False),
    (list(map(float, reversed(range(8)))), False),
    ([0.] * 8, False),
])
def test_real_phase_owner_timeline(values, passed):
    result = _run(_pose(values))
    assert result["passed"] is passed
    if values == list(map(float, range(8))):
        assert result["reason"] == "source_pose_one_way_partial_repetition_phase"
        assert result["phaseSignalEvidence"]["endpointNoise"] == 0
        assert result["phaseSignalEvidence"]["positionalUncertaintyBound"] is None


@pytest.mark.parametrize("damage", ["missing_middle", "zero", "absent", "nan", "clock"])
def test_real_phase_owner_refuses_uncertain_return(damage):
    pose = _pose([0., 1., 2., 3., 3., 2., 1., 0.])
    if damage == "missing_middle":
        pose["frames"][3]["joints"] = {}
    elif damage == "clock":
        pose["frames"][3]["sourceTimeSec"] = 0.
    else:
        for frame in pose["frames"]:
            frame["jointConfidence"] = (
                {} if damage == "absent" else
                {name: 0. if damage == "zero" else float("nan")
                 for name in frame["joints"]}
            )
    before = copy.deepcopy(pose)
    result = _run(pose)
    assert not result["passed"]
    assert result["phaseEvidenceCoverage"]["resolved"] is False
    assert result["phaseEvidenceCoverage"]["directVisibilityEstablished"] is False
    assert repr(pose) == repr(before)


def test_retained_independent_and_child_controls_do_not_gain_admission(monkeypatch):
    root = Path(__file__).resolve().parents[1]
    audit = root / ".scratch/wood-dissolve-review"
    if not (audit / "trajectory-witness-controls.json").exists():
        pytest.skip("Retained local source evidence is not distributed with unit tests")
    receipt = json.loads((audit / "trajectory-witness-controls.json").read_bytes())
    phase_path = audit / "exact-child-production-review/phase.json"
    assert hashlib.sha256(phase_path.read_bytes()).hexdigest() == receipt["phaseReceiptSha256"]
    phase = json.loads(phase_path.read_bytes())
    handoff = json.loads((audit / "candidate-handoff.json").read_bytes())
    independent = root / (
        ".scratch/goal-contact-continuation/v902-production-replay/"
        "replay-20261119-0455/workspace/barbell-standing-calf-raise")
    pose_path = independent / "segment_detection/exact_source_pose_reference.json"
    fit_path = independent / "fit-beeedd-e3d58bb4f77a-997ea0.json"
    assert hashlib.sha256(pose_path.read_bytes()).hexdigest() == receipt["independentPoseSha256"]
    assert hashlib.sha256(fit_path.read_bytes()).hexdigest() == receipt["independentFitSha256"]
    clocks = [
        load_verified_source_frame_clock((root / handoff["childPath"]).with_suffix(".source_frame_clock.json")),
        load_verified_source_frame_clock(independent / "input/selected_segment.source_frame_clock.json"),
    ]
    sources = [
        (phase["_sourcePoseReference"], {key: phase[key] for key in
                                       ("movementComplexity", "observableMotionSpec")}),
        (json.loads(pose_path.read_bytes())["pose"],
         json.loads(fit_path.read_bytes())["payload"]["exerciseMotionContract"]),
    ]
    for source_index, ((pose, contract), clock) in enumerate(zip(sources, clocks)):
        for frame in pose["frames"]:
            exposure = round(frame["sourceTimeSec"] * clock["outputFps"])
            assert abs(exposure / clock["outputFps"] - frame["sourceTimeSec"]) < 1e-6
            assert clock["frames"][exposure]
        for variant in ("full", "prefix", "missing_middle", "zero"):
            candidate = copy.deepcopy(pose)
            if variant == "prefix":
                candidate["frames"] = candidate["frames"][:len(candidate["frames"]) // 2]
            elif variant == "missing_middle":
                candidate["frames"][len(candidate["frames"]) // 2]["joints"] = {}
            elif variant == "zero":
                for frame in candidate["frames"]:
                    frame["jointConfidence"] = {name: 0. for name in frame.get("jointConfidence", {})}
            result = bake.full_repetition_phase_completeness_metrics_from_source_pose_payload(
                candidate, exercise_name="", ranking_payload={"exerciseMotionContract": contract})
            assert not result["passed"], (variant, result)
            # Actual production caller, including pose audit and region gating.
            # None explicitly excludes video/landmark inference: this is a
            # retained-payload replay, not fresh exact-video qualification.
            caller = bake.source_pose_phase_completeness_metrics(
                source_pose_payload=copy.deepcopy(candidate), source_video_path=None,
                exercise_name="", ranking_payload={"exerciseMotionContract": contract})
            assert not caller["passed"], (variant, caller)
            if source_index == 0 and variant in ("full", "missing_middle", "zero"):
                # Controlled ablation: the former path had no coverage audit.
                # Demonstrate causality without changing historical receipts.
                with monkeypatch.context() as context:
                    context.setattr(bake, "source_phase_track_evidence_coverage",
                                    lambda *_: {"resolved": True})
                    unguarded = bake.full_repetition_phase_completeness_metrics_from_source_pose_payload(
                        candidate, exercise_name="", ranking_payload={"exerciseMotionContract": contract})
                assert unguarded["passed"], variant


def test_orientation_confidence_is_carried_not_replaced_by_pose_or_floor():
    pose = _pose([0., 1., 2., 3., 3., 2., 1., 0.])
    times = [frame["sourceTimeSec"] for frame in pose["frames"]]
    track = {
        "axisName": "foot_orientation", "values": [0., 1., 2., 3., 3., 2., 1., 0.],
        "sampleFrameIndices": list(range(8)),
        "sourceSampleTimesSec": times, "sourceSampleConfidences": [.85] * 8,
    }
    assert bake.source_phase_track_evidence_coverage(pose["frames"], track)["resolved"]
    track["sourceSampleConfidences"][3] = 0.
    assert not bake.source_phase_track_evidence_coverage(pose["frames"], track)["resolved"]
    track.pop("sourceSampleConfidences")
    track["minimumRayConfidence"] = .8
    assert not bake.source_phase_track_evidence_coverage(pose["frames"], track)["resolved"]


def test_retained_nordic_bilateral_detector_phase_replay():
    root = Path(__file__).resolve().parents[1]
    workspace = root / "build/exercise_motion/library-resume/nordic-source-q45/qualification-422500-428500"
    pose_path = workspace / "exact_source_pose_reference.json"
    validation_path = workspace / "exact_source_phase_validation.json"
    if not pose_path.exists() or not validation_path.exists():
        pytest.skip("Retained Nordic source-pose evidence is not distributed with unit tests")
    pose = json.loads(pose_path.read_bytes())["pose"]
    spec = json.loads(validation_path.read_bytes())["metrics"][
        "targetMotionObservabilityMetrics"]["observableMotionSpec"]
    contract = {"completionMode": "return_to_start", "requiresReturnToStart": True,
                "observableMotionSpec": spec}
    result = bake.full_repetition_phase_completeness_metrics_from_source_pose_payload(
        pose, exercise_name="Nordic hamstring curl",
        ranking_payload={"exerciseMotionContract": contract})
    # This retained pose has detector points and an association "unknown"
    # status, but not a verified owner receipt bound to its source clock/PTS.
    # Keep it incomplete rather than synthesizing provenance from the points.
    assert result["passed"] is False
    coverage = result["phaseEvidenceCoverage"]
    assert coverage["resolved"] is False
    assert coverage["reason"] == "source_phase_missing_sample_coverage"
    assert len(coverage["sampleFrameIndices"]) == 37


def test_nordic_measurement_cache_hit_joins_verified_pts_and_owner(monkeypatch, tmp_path):
    root = Path(__file__).resolve().parents[1]
    workspace = root / "build/exercise_motion/library-resume/nordic-fresh-422500-428500-1ba81d826a6045a9aac4c27772e24a92"
    video = workspace / "input/selected_segment.mp4"
    cache_dir = workspace / "input/exact_source_pose_measurements"
    if not video.is_file() or not cache_dir.is_dir():
        pytest.skip("Fresh Nordic measurement cache and clock are not distributed")
    metadata = bake.read_basic_video_metadata(video)
    identity = bake.exact_source_pose_measurement_identity(
        source_video_path=video, duration_seconds=float(metadata.duration_seconds))
    cache_path = bake.exact_source_pose_measurement_cache_path(
        measurement_dir=cache_dir, identity=identity)
    if bake.load_exact_source_pose_measurement(measurement_path=cache_path, identity=identity) is None:
        pytest.skip("Retained Nordic detector cache predates the current sampling policy")
    spec = {
        "primaryMovingRegions": ["knees", "hips"], "referenceRegions": ["feet", "torso"],
        "primaryAxis": "horizontal", "motionPattern": "body_away_from_anchor",
        "requiresReturnToStart": True, "mustShowFullCycle": True,
    }
    contract = {
        "completionMode": "return_to_start", "requiresReturnToStart": True,
        "bilateralExecutionAuthority": "structured_definition",
        "bilateralExecution": {"legs": "mirrored"}, "observableMotionSpec": spec,
    }
    monkeypatch.setattr(
        bake, "run_yolo_pose_prefilter",
        lambda **_kwargs: pytest.fail("valid measurement cache must avoid detector rerun"),
    )
    monkeypatch.setattr(
        bake, "observe_foot_landmarks",
        lambda *_args, **_kwargs: {"available": False, "frames": []},
    )
    result = bake.source_video_phase_completeness_metrics(
        source_video_path=video, exercise_name="Nordic hamstring curl",
        ranking_payload={"exerciseMotionContract": contract},
        pose_measurement_cache_dir=cache_dir,
    )
    assert result["passed"] is True
    assert result["phaseEvidenceCoverage"]["resolved"] is True
    assert result["phaseEvidenceCoverage"]["sampleFrameIndices"] == list(range(46))
    with monkeypatch.context() as context:
        context.setattr(bake, "bind_cached_pose_association_to_verified_clock",
                        lambda **_kwargs: None)
        without_owner = bake.source_video_phase_completeness_metrics(
            source_video_path=video, exercise_name="Nordic hamstring curl",
            ranking_payload={"exerciseMotionContract": contract},
            pose_measurement_cache_dir=cache_dir,
        )
    assert without_owner["passed"] is False

    # Production authorization is relation-scoped and comes only from the
    # reviewed bilateral definition plus this exact observable contract.
    for changed_contract in (
        {**contract, "bilateralExecutionAuthority": "unresolved"},
        {**contract, "bilateralExecution": {"legs": "unconstrained"}},
        {**contract, "observableMotionSpec": {**spec, "primaryAxis": "vertical"}},
        {**contract, "observableMotionSpec": {**spec, "motionPattern": "joint_flex_extend"}},
        {**contract, "observableMotionSpec": {**spec, "primaryMovingRegions": ["elbows"]}},
        {**contract, "observableMotionSpec": {**spec, "referenceRegions": ["feet"]}},
    ):
        rejected = bake.source_video_phase_completeness_metrics(
            source_video_path=video, exercise_name="Nordic hamstring curl",
            ranking_payload={"exerciseMotionContract": changed_contract},
            pose_measurement_cache_dir=cache_dir,
        )
        assert rejected["passed"] is False

    identity = bake.exact_source_pose_measurement_identity(
        source_video_path=video, duration_seconds=6.0,
    )
    measurement = bake.load_exact_source_pose_measurement(
        measurement_path=bake.exact_source_pose_measurement_cache_path(
            measurement_dir=cache_dir, identity=identity),
        identity=identity,
    )
    assert measurement is not None
    assert bake.exact_source_pose_measurement_has_multiple_people(measurement) is False
    pose = copy.deepcopy(measurement["sourcePosePayload"])
    joined = bake.bind_cached_pose_association_to_verified_clock(
        source_pose_payload=pose, source_video_path=video,
        source_video_sha256=identity["videoSha256"],
    )
    assert joined is not None
    joined_pose, clock_hash = joined
    assert len(joined_pose["frames"]) == 46
    assert joined_pose["frames"][-1]["sourceFrameOrdinal"] == 179
    assert sum(
        frame["bilateralAssociation"]["pairs"]["knee"]["status"] == "unknown"
        for frame in joined_pose["frames"]
    ) == 6

    shifted = copy.deepcopy(measurement["sourcePosePayload"])
    shifted["frames"][4]["sourceTimeSec"] += .001
    assert bake.bind_cached_pose_association_to_verified_clock(
        source_pose_payload=shifted, source_video_path=video,
        source_video_sha256=identity["videoSha256"],
    ) is None
    assert bake.bind_cached_pose_association_to_verified_clock(
        source_pose_payload=copy.deepcopy(measurement["sourcePosePayload"]),
        source_video_path=video, source_video_sha256="0" * 64,
    ) is None
    assert bake.exact_source_pose_measurement_has_multiple_people({
        **measurement, "personCount": {**measurement["personCount"],
                                       "maxSignificantPersonCount": 2,
                                       "multiPersonRatio": .1, "singlePersonRatio": .9},
    })
    mixed_measurement = copy.deepcopy(measurement)
    mixed_measurement["personCount"].update(
        maxSignificantPersonCount=2, multiPersonRatio=.1, singlePersonRatio=.9,
    )
    mixed_cache = tmp_path / "mixed-person-cache"
    mixed_cache.mkdir()
    mixed_path = bake.exact_source_pose_measurement_cache_path(
        measurement_dir=mixed_cache, identity=identity)
    bake.write_json_atomic(mixed_path, mixed_measurement)
    mixed_bytes = mixed_path.read_bytes()
    bake.write_json_atomic(
        mixed_path.with_suffix(".checkpoint"),
        {
            "measurementIdentitySha256": hashlib.sha256(
                json.dumps(identity, sort_keys=True, separators=(",", ":")).encode("utf-8")
            ).hexdigest(),
            "measurementSha256": hashlib.sha256(mixed_bytes).hexdigest(),
        },
    )
    with pytest.raises(bake.SourceCandidateRejected) as rejected:
        bake.source_video_phase_completeness_metrics(
            source_video_path=video, exercise_name="Nordic hamstring curl",
            ranking_payload={"exerciseMotionContract": contract},
            pose_measurement_cache_dir=mixed_cache,
        )
    assert "source_multiple_people_detected" in rejected.value.reason_tags
    no_raw = copy.deepcopy(measurement["sourcePosePayload"])
    no_raw["frames"][0].pop("detectorJoints")
    assert bake.bind_cached_pose_association_to_verified_clock(
        source_pose_payload=no_raw, source_video_path=video,
        source_video_sha256=identity["videoSha256"],
    ) is None

    approved_spec = {
        "primaryMovingRegions": ["knees"], "referenceRegions": ["shoulders"],
        "primaryAxis": "horizontal", "motionPattern": "joint_flex_extend",
        "bilateralPhaseRelations": ["knees_relative_to_shoulders_horizontal"],
        "verifiedSourceVideoSha256": identity["videoSha256"],
        "verifiedSourceFrameClockSha256": clock_hash,
    }
    for joint in ("left_knee", "left_shoulder"):
        changed = copy.deepcopy(joined_pose["frames"])
        changed[10]["detectorJoints"][joint][0] += .01
        track = bake.dominant_observable_motion_phase_track(
            changed, spec=approved_spec, body_span=1.,
            require_audited_evidence=True,
        )
        assert track is None or track.get("sourceEvidence") != "raw_detector_bilateral_midpoints"
    for joint in ("left_knee", "left_shoulder"):
        changed = copy.deepcopy(joined_pose["frames"])
        changed[10]["detectorJointConfidence"][joint] -= .01
        track = bake.dominant_observable_motion_phase_track(
            changed, spec=approved_spec, body_span=1.,
            require_audited_evidence=True,
        )
        assert track is None or track.get("sourceEvidence") != "raw_detector_bilateral_midpoints"
    spike = copy.deepcopy(joined_pose["frames"])
    spike[20]["detectorJoints"]["left_knee"][0] += 1.
    track = bake.dominant_observable_motion_phase_track(
        spike, spec=approved_spec, body_span=1.,
        require_audited_evidence=True,
    )
    assert track is None or track.get("sourceEvidence") != "raw_detector_bilateral_midpoints"
    missing_side = copy.deepcopy(joined_pose["frames"])
    missing_side[10]["detectorJoints"].pop("left_knee")
    track = bake.dominant_observable_motion_phase_track(
        missing_side, spec=approved_spec, body_span=1.,
        require_audited_evidence=True,
    )
    assert track is None or track.get("sourceEvidence") != "raw_detector_bilateral_midpoints"


def _bilateral_phase_pose(values):
    pose = _pose(values)
    for frame, value in zip(pose["frames"], values):
        frame["detectorJoints"] = {
            "left_knee": [value, -.2, 0.], "right_knee": [value + .1, -.2, 0.],
            "left_shoulder": [0., .8, 0.], "right_shoulder": [.1, .8, 0.],
        }
        frame["detectorJointConfidence"] = {
            name: .9 for name in frame["detectorJoints"]
        }
    return pose


def _add_verified_association_receipts(pose):
    source_hash = "1" * 64
    clock_hash = "2" * 64
    pose["sourceVideoSha256"] = source_hash
    pose["sourceFrameClockEvidence"] = {
        "verified": True, "sourceVideoSha256": source_hash, "clockSha256": clock_hash,
    }
    for index, frame in enumerate(pose["frames"]):
        frame.setdefault("bilateralAssociation", {"policy": "test", "pairs": {}})
        frame["sourceVideoSha256"] = source_hash
        frame["sourceFrameClockSha256"] = clock_hash
        frame["sourcePtsTicks"] = index
        frame["sourcePtsTimeBaseSec"] = .1
        frame["sourcePtsTimeSec"] = frame["sourceTimeSec"]
        frame["sourceTimeOriginSec"] = pose["frames"][0]["sourceTimeSec"]
        frame["sourcePoseSampleIntervalSeconds"] = .1
        frame["bilateralAssociation"]["pairs"]["knee"] = {
            "owner": "source_pose_association",
            "status": "unknown",
            "reason": "side_identity_abstained",
            "sameExposureRawContributors": ["left_knee", "right_knee"],
            "rawContributorPoints": {
                name: frame["detectorJoints"][name]
                for name in ("left_knee", "right_knee")
            },
            "sourceVideoSha256": source_hash,
            "sourceFrameClockSha256": clock_hash,
            "sourcePtsTicks": frame["sourcePtsTicks"],
            "sourcePtsTimeBaseSec": frame["sourcePtsTimeBaseSec"],
            "sourceTimeSec": frame["sourceTimeSec"],
        }


def _bilateral_track(pose, *, approved=True):
    spec = {"primaryMovingRegions": ["knees"], "referenceRegions": ["shoulders"],
            "primaryAxis": "horizontal", "motionPattern": "joint_flex_extend",
            "bilateralPhaseRelations": (
                ["knees_relative_to_shoulders_horizontal"] if approved else []
            ),
            "verifiedSourceVideoSha256": "1" * 64,
            "verifiedSourceFrameClockSha256": "2" * 64}
    return bake.dominant_observable_motion_phase_track(
        pose["frames"], spec=spec, body_span=2., require_audited_evidence=True)


def test_bilateral_candidate_requires_both_raw_sides_and_exact_clock():
    values = [*map(float, range(23)), *map(float, reversed(range(23)))]
    pose = _bilateral_phase_pose(values)
    _add_verified_association_receipts(pose)
    # Hashes and receipt-shaped fields authored inside a pose payload cannot
    # impersonate the production cache/clock/association join.
    assert _bilateral_track(pose) is None

    swapped = copy.deepcopy(pose)
    for index, frame in enumerate(swapped["frames"]):
        for side, other in (("left", "right"), ("right", "left")):
            frame["detectorJoints"][f"{side}_knee"] = pose["frames"][index]["detectorJoints"][f"{other}_knee"]
            frame["detectorJoints"][f"{side}_shoulder"] = pose["frames"][index]["detectorJoints"][f"{other}_shoulder"]
    _add_verified_association_receipts(swapped)
    assert _bilateral_track(swapped) is None

    for damage in ("missing", "low_confidence", "nonfinite", "single_side", "duplicate_time"):
        damaged = copy.deepcopy(pose)
        frame = damaged["frames"][3]
        if damage == "missing":
            frame["detectorJoints"].pop("right_knee")
        elif damage == "low_confidence":
            frame["detectorJointConfidence"]["right_knee"] = bake.MIN_KEYPOINT_CONFIDENCE - .01
        elif damage == "nonfinite":
            frame["detectorJoints"]["right_knee"][0] = float("nan")
        elif damage == "single_side":
            frame["detectorJoints"].pop("left_knee")
        else:
            frame["sourceTimeSec"] = damaged["frames"][2]["sourceTimeSec"]
        assert _bilateral_track(damaged) is None, damage


def test_bilateral_phase_requires_verified_receipts_grid_and_coherent_extrema():
    values = [*map(float, range(23)), *map(float, reversed(range(23)))]
    pose = _bilateral_phase_pose(values)
    _add_verified_association_receipts(pose)
    assert _bilateral_track(pose, approved=False) is None

    stripped = copy.deepcopy(pose)
    for frame in stripped["frames"]:
        frame.pop("bilateralAssociation")
    assert _bilateral_track(stripped) is None

    off_grid = copy.deepcopy(pose)
    off_grid["frames"][7]["sourceTimeSec"] += .001
    off_grid["frames"][7]["sourcePtsTimeSec"] += .001
    assert _bilateral_track(off_grid) is None

    spike = _bilateral_phase_pose([0.] * 46)
    _add_verified_association_receipts(spike)
    for frame in spike["frames"]:
        frame["detectorJoints"]["left_knee"][0] = 0.
        frame["detectorJoints"]["right_knee"][0] = .1
    spike_frame = spike["frames"][20]
    spike_frame["detectorJoints"]["left_knee"][0] = 2.
    spike_frame["detectorJoints"]["right_knee"][0] = 2.1
    _add_verified_association_receipts(spike)
    assert _bilateral_track(spike) is None


@pytest.mark.parametrize("values,passed", [
    ([*map(float, range(23)), *map(float, reversed(range(23)))], True),
    (list(map(float, range(46))), False),
    ([0.] * 46, False),
])
def test_bilateral_phase_still_requires_a_complete_nonflat_return(values, passed):
    pose = _bilateral_phase_pose(values)
    if passed:
        _add_verified_association_receipts(pose)
    result = bake.full_repetition_phase_completeness_metrics_from_source_pose_payload(
        pose, exercise_name="",
        ranking_payload={"exerciseMotionContract": {
            "completionMode": "return_to_start",
            "bilateralPhaseRelationApproved": passed,
            "observableMotionSpec": {
                "primaryMovingRegions": ["knees"], "referenceRegions": ["shoulders"],
                "primaryAxis": "horizontal", "motionPattern": "joint_flex_extend",
                "requiresReturnToStart": True, "mustShowFullCycle": True,
            },
        }})
    # The synthetic payload does not pass the production provenance join;
    # even explicitly bilateral math cannot be authorized by self-claims.
    assert result["passed"] is False
