"""Focused regression tests for the v1143 source-window evidence handoff.

The bake produces content-addressed exact-source pose measurements during
pre-RECONSTRUCTION validation, but source-window selection previously never
read them, so a prepared fixed-source candidate without a pose prefilter could
only fall back to the parent window. These tests pin the new fail-closed
loader, the measurement-to-pose-prefilter timebase conversion, and the
selection wiring, using the real identity/cache/load producer functions with
no GPU, model execution, or network access.

v1147 hardening covered here:
- Timeline rebase must land evidence at the *absolute* candidate-source
  position (``startSecondsInOriginalSource``), never the detection-relative
  ``startSeconds``, and must fail closed when the absolute position cannot be
  proven (padded-chunk siblings, inconsistent or out-of-range anchors).
- Sibling evidence must be bound to the current candidate's source *bytes*
  (producer-recorded ``sourceVideoSha256``; older manifests only when the
  recorded source copy still hashes to the current candidate's bytes), never
  to the slug/title/exercise/cut-sha lineage alone.
"""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from exercise_motion_pkg import bake_and_rank as br

DURATION_SECONDS = 7.0
WINDOW_START_SECONDS = 2.5
WINDOW_END_SECONDS = 9.5
CANDIDATE_DURATION_SECONDS = 14.0
CURRENT_SOURCE_BYTES = b"candidate-source-bytes"
PARENT_SLUG = br.slugify("test-ex-001-vid123")

_AUTO = object()


def _pose_prefilter_payload() -> dict:
    samples = []
    for index in range(12):
        x = 0.4 + 0.01 * index
        samples.append(
            {
                "timeSeconds": index * 0.5,
                "keypoints": {
                    "left_shoulder": [x, 0.3, 0.9],
                    "right_shoulder": [x + 0.1, 0.31, 0.9],
                    "left_hip": [x, 0.6, 0.85],
                    "right_hip": [x + 0.05, 0.61, 0.85],
                    "left_knee": [x, 0.8, 0.8],
                    "right_knee": [x + 0.02, 0.81, 0.8],
                },
            }
        )
    return {
        "dominantPoseSamples": samples,
        "sampleFps": 2.0,
        "dominantPoseSampleCoordinateSpace": "normalized_image_xy",
        "imageWidth": 640,
        "imageHeight": 360,
        "sampledFrameCount": len(samples),
        "maxSignificantPersonCount": 1,
        "multiPersonRatio": 0.0,
        "singlePersonRatio": 1.0,
        "resolvedModelPath": "fake-model.pt",
    }


def _measurement_cache_dir(workspace: Path) -> Path:
    return (
        workspace
        / "source-review-cache"
        / "exact-source-phase"
        / "exact_source_pose_measurements"
    )


def _current_source(workspace: Path) -> Path:
    return workspace / "candidate-source.mp4"


def _fake_workspace(tmp_path: Path, monkeypatch) -> Path:
    """Bake workspace with pose-model/media-duration fakes and current source bytes."""
    model_dir = tmp_path / "pose_models"
    model_dir.mkdir()
    fake_model = model_dir / "yolo26x-pose.pt"
    fake_model.write_bytes(b"fake-model-bytes")
    import exercise_motion_pkg.pose_prefilter as pp

    monkeypatch.setattr(pp, "POSE_MODEL_CACHE_DIR", model_dir)
    monkeypatch.setattr(pp, "resolve_pose_model_path", lambda model: str(fake_model))
    monkeypatch.setattr(
        br,
        "read_basic_video_metadata",
        lambda path: SimpleNamespace(duration_seconds=DURATION_SECONDS),
    )
    workspace = tmp_path / "bake"
    workspace.mkdir()
    _current_source(workspace).write_bytes(CURRENT_SOURCE_BYTES)
    return workspace


def _add_measured_sibling(
    workspace: Path,
    *,
    name: str,
    cut_bytes: bytes,
    relative_window: tuple[float, float] = (WINDOW_START_SECONDS, WINDOW_END_SECONDS),
    absolute_window: object = _AUTO,
    exercise_name: str = "Test Ex",
    source_video: object = _AUTO,
    detection_source_video: object = _AUTO,
    source_video_sha256: object = _AUTO,
) -> Path:
    """Create a sibling window workspace with a real cache entry plus a lineage manifest.

    ``absolute_window=None`` models a manifest written before the producer recorded
    ``startSecondsInOriginalSource``; ``_AUTO`` source-binding defaults record the
    current candidate's source file with its real bytes sha.
    """
    sibling = workspace / name
    (sibling / "input").mkdir(parents=True)
    (sibling / "segment_detection").mkdir(parents=True)
    cut_path = sibling / "input" / "selected_segment.mp4"
    cut_path.write_bytes(cut_bytes)

    pose_prefilter = _pose_prefilter_payload()
    source_pose_payload = br.source_pose_skeleton_payload_for_window(
        pose_prefilter,
        candidate_window=br.DetectionWindow(
            index=0, start_seconds=0.0, end_seconds=DURATION_SECONDS
        ),
    )
    assert source_pose_payload is not None
    identity = br.exact_source_pose_measurement_identity(
        source_video_path=cut_path, duration_seconds=DURATION_SECONDS
    )
    measurement = br.exact_source_pose_measurement_from_prefilter(
        pose_prefilter=pose_prefilter,
        source_pose_payload=source_pose_payload,
        identity=identity,
    )
    cache_dir = _measurement_cache_dir(workspace)
    cache_dir.mkdir(parents=True, exist_ok=True)
    measurement_path = br.exact_source_pose_measurement_cache_path(
        measurement_dir=cache_dir, identity=identity
    )
    measurement_path.write_text(json.dumps(measurement), encoding="utf-8")

    window_payload: dict = {
        "startSeconds": relative_window[0],
        "endSeconds": relative_window[1],
    }
    if absolute_window is _AUTO:
        absolute_window = relative_window
    if absolute_window is not None:
        window_payload["startSecondsInOriginalSource"] = absolute_window[0]
        window_payload["endSecondsInOriginalSource"] = absolute_window[1]

    if source_video is _AUTO:
        source_video = _current_source(workspace)
    if detection_source_video is _AUTO:
        detection_source_video = source_video
    if source_video_sha256 is _AUTO:
        source_video_sha256 = (
            br.file_sha256(source_video)
            if isinstance(source_video, Path) and source_video.is_file()
            else None
        )

    selection = {
        "exerciseName": exercise_name,
        "selectedSegmentSha256": br.file_sha256(cut_path),
        "selectedSegmentPath": str(cut_path.resolve()),
        "candidateSourceWindow": window_payload,
    }
    if source_video is not None:
        selection["sourceVideoPath"] = str(source_video)
    if detection_source_video is not None:
        selection["detectionSourceVideoPath"] = str(detection_source_video)
    if source_video_sha256 is not None:
        selection["sourceVideoSha256"] = source_video_sha256
    (sibling / "segment_detection" / "segment_selection.json").write_text(
        json.dumps(selection), encoding="utf-8"
    )
    return sibling


@pytest.fixture()
def measurement_workspace(tmp_path, monkeypatch):
    """Fake bake workspace whose sibling window dir binds a real cached measurement."""
    workspace = _fake_workspace(tmp_path, monkeypatch)
    _add_measured_sibling(
        workspace,
        name=f"{PARENT_SLUG}-window-01-2500-9500",
        cut_bytes=b"exact-cut-bytes",
    )
    return workspace


def _ranked_candidate(
    workspace: Path, candidate_payload: dict | None = None
) -> br.RankedCandidate:
    candidate = {
        "videoId": "vid123",
        "durationSeconds": CANDIDATE_DURATION_SECONDS,
        "videoPath": str(_current_source(workspace)),
        "sourceWindowHint": {"startSeconds": 0.0, "endSeconds": 1.9},
    }
    candidate.update(candidate_payload or {})
    return br.RankedCandidate(
        exercise_index=0,
        candidate_rank=0,
        exercise_id="test-ex",
        exercise_name="Test Ex",
        exercise_slug="test-ex",
        candidate=candidate,
    )


def _request(workspace: Path) -> br.BakeAndRankRequest:
    return br.BakeAndRankRequest(
        candidates_json=workspace / "youtube_candidates.json",
        workspace=workspace,
        body_model_root=None,
    )


def test_loader_reuses_real_measurement_with_window_timebase_offset(measurement_workspace):
    payload = br.retained_source_window_pose_measurement_payload(
        _ranked_candidate(measurement_workspace), _request(measurement_workspace)
    )
    assert payload is not None
    samples = payload["dominantPoseSamples"]
    assert samples
    # Cut-relative 0.0s must land on the parent window start in candidate
    # source time; nothing may be emitted outside the measured extent.
    assert samples[0]["timeSeconds"] == pytest.approx(WINDOW_START_SECONDS)
    assert samples[-1]["timeSeconds"] <= WINDOW_END_SECONDS + 1e-6
    binding = payload["sourcePoseMeasurementEvidence"]["bindings"][0]
    assert binding["videoSha256"] == br.file_sha256(
        measurement_workspace
        / binding["workspace"]
        / "input"
        / "selected_segment.mp4"
    )
    assert binding["sourceBinding"] == "sourceVideoSha256"
    assert binding["sourceVideoSha256"] == br.file_sha256(
        _current_source(measurement_workspace)
    )


def test_converted_payload_round_trips_through_forward_projection(measurement_workspace):
    measurement_path = next(_measurement_cache_dir(measurement_workspace).glob("*.json"))
    measurement = json.loads(measurement_path.read_text(encoding="utf-8"))
    evidence = br.source_pose_prefilter_payload_from_pose_measurement(
        measurement, time_offset_seconds=WINDOW_START_SECONDS
    )
    reprojected = br.source_pose_skeleton_payload_for_window(
        evidence,
        candidate_window=br.DetectionWindow(
            index=0,
            start_seconds=WINDOW_START_SECONDS,
            end_seconds=WINDOW_END_SECONDS,
        ),
    )
    assert reprojected is not None
    original_frames = measurement["sourcePosePayload"]["frames"]
    assert len(reprojected["frames"]) == len(original_frames)
    for original, rebuilt in zip(original_frames, reprojected["frames"]):
        assert rebuilt["sourceTimeSec"] == pytest.approx(
            original["sourceTimeSec"] + WINDOW_START_SECONDS
        )
        for joint, point in original["joints"].items():
            rebuilt_point = rebuilt["joints"][joint]
            assert rebuilt_point[0] == pytest.approx(point[0], abs=1e-6)
            assert rebuilt_point[1] == pytest.approx(point[1], abs=1e-6)
            confidence = original.get("jointConfidence", {}).get(joint)
            if confidence is not None:
                assert rebuilt["jointConfidence"][joint] == pytest.approx(
                    confidence, abs=1e-6
                )


def test_loader_fails_closed_when_cut_bytes_are_stale(measurement_workspace):
    cut_path = next(
        measurement_workspace.glob("*-window-01-2500-9500/input/selected_segment.mp4")
    )
    cut_path.write_bytes(b"re-encoded-cut-bytes")
    assert (
        br.retained_source_window_pose_measurement_payload(
            _ranked_candidate(measurement_workspace), _request(measurement_workspace)
        )
        is None
    )


def test_loader_fails_closed_when_cache_entry_is_missing(measurement_workspace):
    for entry in _measurement_cache_dir(measurement_workspace).glob("*.json"):
        entry.unlink()
    assert (
        br.retained_source_window_pose_measurement_payload(
            _ranked_candidate(measurement_workspace), _request(measurement_workspace)
        )
        is None
    )


def test_loader_fails_closed_when_measurement_identity_mismatches(measurement_workspace):
    cache_dir = _measurement_cache_dir(measurement_workspace)
    entry = next(cache_dir.glob("*.json"))
    payload = json.loads(entry.read_text(encoding="utf-8"))
    payload["measurementIdentity"]["durationSeconds"] = 6.5
    entry.write_text(json.dumps(payload), encoding="utf-8")
    assert (
        br.retained_source_window_pose_measurement_payload(
            _ranked_candidate(measurement_workspace), _request(measurement_workspace)
        )
        is None
    )


def test_loader_fails_closed_when_media_duration_shifts(measurement_workspace, monkeypatch):
    # A re-encoded cut keeps the lineage record but changes the media duration;
    # the recomputed identity must no longer match the retained cache key.
    monkeypatch.setattr(
        br,
        "read_basic_video_metadata",
        lambda path: SimpleNamespace(duration_seconds=DURATION_SECONDS + 0.25),
    )
    assert (
        br.retained_source_window_pose_measurement_payload(
            _ranked_candidate(measurement_workspace), _request(measurement_workspace)
        )
        is None
    )


def test_loader_fails_closed_on_multiple_people_evidence(measurement_workspace):
    cache_dir = _measurement_cache_dir(measurement_workspace)
    entry = next(cache_dir.glob("*.json"))
    payload = json.loads(entry.read_text(encoding="utf-8"))
    payload["personCount"] = {
        "personCountPolicyVersion": payload["personCount"]["personCountPolicyVersion"],
        "samplingPolicyVersion": payload["personCount"]["samplingPolicyVersion"],
        "sampledFrameCount": payload["personCount"]["sampledFrameCount"],
        "maxSignificantPersonCount": 2,
        "multiPersonRatio": 0.25,
        "singlePersonRatio": 0.75,
    }
    entry.write_text(json.dumps(payload), encoding="utf-8")
    assert (
        br.retained_source_window_pose_measurement_payload(
            _ranked_candidate(measurement_workspace), _request(measurement_workspace)
        )
        is None
    )


def test_loader_fails_closed_without_local_pose_model(measurement_workspace, monkeypatch):
    import exercise_motion_pkg.pose_prefilter as pp

    monkeypatch.setattr(pp, "POSE_MODEL_CACHE_DIR", measurement_workspace / "no-models")
    assert (
        br.retained_source_window_pose_measurement_payload(
            _ranked_candidate(measurement_workspace), _request(measurement_workspace)
        )
        is None
    )


def test_loader_fails_closed_on_foreign_exercise_sibling(measurement_workspace):
    selection_path = next(
        measurement_workspace.glob(
            "*-window-01-2500-9500/segment_detection/segment_selection.json"
        )
    )
    selection = json.loads(selection_path.read_text(encoding="utf-8"))
    selection["exerciseName"] = "Other Exercise"
    selection_path.write_text(json.dumps(selection), encoding="utf-8")
    assert (
        br.retained_source_window_pose_measurement_payload(
            _ranked_candidate(measurement_workspace), _request(measurement_workspace)
        )
        is None
    )


def test_selection_consults_loader_only_without_candidate_pose(
    measurement_workspace, monkeypatch
):
    calls: list[tuple] = []
    sentinel = {"dominantPoseSamples": [], "sampleFps": 2.0}

    def fake_loader(ranked_candidate, request):
        calls.append(request)
        return sentinel

    monkeypatch.setattr(br, "retained_source_window_pose_measurement_payload", fake_loader)
    br.collect_source_window_variants(
        _ranked_candidate(measurement_workspace), request=_request(measurement_workspace)
    )
    assert len(calls) == 1

    calls.clear()
    with_pose = _ranked_candidate(
        measurement_workspace,
        {"visionPayload": {"posePrefilter": _pose_prefilter_payload()}},
    )
    br.collect_source_window_variants(
        with_pose, request=_request(measurement_workspace)
    )
    assert calls == []


def test_selection_passes_evidence_into_phase_helpers(measurement_workspace, monkeypatch):
    evidence = br.retained_source_window_pose_measurement_payload(
        _ranked_candidate(measurement_workspace), _request(measurement_workspace)
    )
    assert evidence is not None
    captured: list[dict | None] = []

    def capture_observed(ranked_candidate, *, pose_prefilter=None):
        captured.append(pose_prefilter)
        return []

    def capture_phase(ranked_candidate, *, pose_prefilter=None):
        captured.append(pose_prefilter)
        return False

    monkeypatch.setattr(br, "observed_complete_source_window_variants", capture_observed)
    monkeypatch.setattr(br, "source_window_pose_phase_is_complete", capture_phase)
    br.collect_source_window_variants(
        _ranked_candidate(measurement_workspace), request=_request(measurement_workspace)
    )
    # Without a return-requiring contract the phase helper is short-circuited,
    # so only the observed-variants helper sees the evidence in this state.
    assert captured == [evidence]

    captured.clear()
    monkeypatch.setattr(br, "observable_motion_spec_requires_return", lambda contract: True)
    br.collect_source_window_variants(
        _ranked_candidate(measurement_workspace), request=_request(measurement_workspace)
    )
    assert captured == [evidence, evidence]


# ---------------------------------------------------------------------------
# Finding 1 (v1147): padded-chunk detection offsets must rebase to absolute
# candidate-source time, and unprovable rebases must fail closed.
# ---------------------------------------------------------------------------


def test_loader_rebases_padded_chunk_sibling_to_absolute_source_time(tmp_path, monkeypatch):
    """Sibling ran on a padded chunk: startSeconds is detection-relative only."""
    workspace = _fake_workspace(tmp_path, monkeypatch)
    _add_measured_sibling(
        workspace,
        name=f"{PARENT_SLUG}-window-01-1500-8500",
        cut_bytes=b"padded-chunk-cut-bytes",
        relative_window=(1.5, 8.5),
        absolute_window=(4.5, 11.5),
        detection_source_video=workspace / "padded" / "source_ranked_best_chunk.mp4",
    )
    payload = br.retained_source_window_pose_measurement_payload(
        _ranked_candidate(workspace), _request(workspace)
    )
    assert payload is not None
    samples = payload["dominantPoseSamples"]
    # Cut-relative 0.0s must land at the absolute window start (4.5s), never
    # at the detection-relative 1.5s (the v1146 reviewer's misplacement).
    assert samples[0]["timeSeconds"] == pytest.approx(4.5)
    assert samples[-1]["timeSeconds"] == pytest.approx(10.0)
    binding = payload["sourcePoseMeasurementEvidence"]["bindings"][0]
    assert binding["windowStartSeconds"] == pytest.approx(4.5)
    assert binding["windowEndSeconds"] == pytest.approx(11.5)
    assert binding["detectionRelativeStartSeconds"] == pytest.approx(1.5)


def test_loader_fails_closed_when_absolute_rebase_is_unprovable(tmp_path, monkeypatch):
    """Manifest without absolute anchors + a different detection source: offset unknown."""
    workspace = _fake_workspace(tmp_path, monkeypatch)
    _add_measured_sibling(
        workspace,
        name=f"{PARENT_SLUG}-window-01-1500-8500",
        cut_bytes=b"padded-chunk-cut-bytes",
        relative_window=(1.5, 8.5),
        absolute_window=None,
        detection_source_video=workspace / "padded" / "source_ranked_best_chunk.mp4",
    )
    assert (
        br.retained_source_window_pose_measurement_payload(
            _ranked_candidate(workspace), _request(workspace)
        )
        is None
    )


def test_loader_accepts_legacy_zero_offset_with_path_identity_proof(tmp_path, monkeypatch):
    """Manifest without absolute anchors is accepted only when the detection
    source *is* the candidate source, proving a zero offset."""
    workspace = _fake_workspace(tmp_path, monkeypatch)
    _add_measured_sibling(
        workspace,
        name=f"{PARENT_SLUG}-window-01-2500-9500",
        cut_bytes=b"exact-cut-bytes",
        relative_window=(WINDOW_START_SECONDS, WINDOW_END_SECONDS),
        absolute_window=None,
        source_video_sha256=None,
    )
    payload = br.retained_source_window_pose_measurement_payload(
        _ranked_candidate(workspace), _request(workspace)
    )
    assert payload is not None
    samples = payload["dominantPoseSamples"]
    assert samples[0]["timeSeconds"] == pytest.approx(WINDOW_START_SECONDS)
    binding = payload["sourcePoseMeasurementEvidence"]["bindings"][0]
    assert binding["sourceBinding"] == "sourceVideoPathBytes"


def test_loader_fails_closed_on_inconsistent_absolute_window_anchors(tmp_path, monkeypatch):
    workspace = _fake_workspace(tmp_path, monkeypatch)
    # Endpoints shifted by different amounts: one anchor contradicts the other.
    _add_measured_sibling(
        workspace,
        name=f"{PARENT_SLUG}-window-01-2500-9500",
        cut_bytes=b"exact-cut-bytes",
        relative_window=(2.5, 9.5),
        absolute_window=(2.5, 10.5),
    )
    assert (
        br.retained_source_window_pose_measurement_payload(
            _ranked_candidate(workspace), _request(workspace)
        )
        is None
    )
    # A negative detection offset is impossible; that must fail closed too.
    workspace2 = tmp_path / "bake2"
    workspace2.mkdir()
    _current_source(workspace2).write_bytes(CURRENT_SOURCE_BYTES)
    _add_measured_sibling(
        workspace2,
        name=f"{PARENT_SLUG}-window-01-2500-9500",
        cut_bytes=b"exact-cut-bytes",
        relative_window=(2.5, 9.5),
        absolute_window=(1.0, 8.0),
    )
    assert (
        br.retained_source_window_pose_measurement_payload(
            _ranked_candidate(workspace2), _request(workspace2)
        )
        is None
    )


def test_loader_fails_closed_when_absolute_window_exceeds_candidate_duration(
    tmp_path, monkeypatch
):
    workspace = _fake_workspace(tmp_path, monkeypatch)
    _add_measured_sibling(
        workspace,
        name=f"{PARENT_SLUG}-window-02-8000-15000",
        cut_bytes=b"past-end-cut-bytes",
        relative_window=(8.0, 15.0),
        absolute_window=(8.0, 15.0),
    )
    assert (
        br.retained_source_window_pose_measurement_payload(
            _ranked_candidate(workspace), _request(workspace)
        )
        is None
    )


def test_loader_merges_overlapping_siblings_at_absolute_positions(tmp_path, monkeypatch):
    """Zero-offset and padded siblings interleave by absolute time, not footage."""
    workspace = _fake_workspace(tmp_path, monkeypatch)
    _add_measured_sibling(
        workspace,
        name=f"{PARENT_SLUG}-window-01-2500-9500",
        cut_bytes=b"exact-cut-bytes",
    )
    _add_measured_sibling(
        workspace,
        name=f"{PARENT_SLUG}-window-02-1500-8500",
        cut_bytes=b"padded-chunk-cut-bytes",
        relative_window=(1.5, 8.5),
        absolute_window=(4.5, 11.5),
        detection_source_video=workspace / "padded" / "source_ranked_best_chunk.mp4",
    )
    payload = br.retained_source_window_pose_measurement_payload(
        _ranked_candidate(workspace), _request(workspace)
    )
    assert payload is not None
    samples = payload["dominantPoseSamples"]
    times = [sample["timeSeconds"] for sample in samples]
    assert times == sorted(times)
    assert times[0] == pytest.approx(WINDOW_START_SECONDS)
    assert times[-1] == pytest.approx(10.0)
    bindings = payload["sourcePoseMeasurementEvidence"]["bindings"]
    assert [binding["windowStartSeconds"] for binding in bindings] == pytest.approx(
        [WINDOW_START_SECONDS, 4.5]
    )


# ---------------------------------------------------------------------------
# Finding 2 (v1147): sibling evidence must be bound to current source bytes.
# ---------------------------------------------------------------------------


def test_loader_fails_closed_for_foreign_video_with_matching_lineage_sha(tmp_path, monkeypatch):
    """Same exercise, internally-consistent sibling from a *different* source video."""
    workspace = _fake_workspace(tmp_path, monkeypatch)
    foreign_source = workspace / "foreign-video.mp4"
    foreign_source.write_bytes(b"foreign-video-bytes")
    _add_measured_sibling(
        workspace,
        name=f"{PARENT_SLUG}-window-01-2500-9500",
        cut_bytes=b"exact-cut-bytes",
        source_video=foreign_source,
        source_video_sha256=br.file_sha256(foreign_source),
    )
    assert (
        br.retained_source_window_pose_measurement_payload(
            _ranked_candidate(workspace), _request(workspace)
        )
        is None
    )


def test_loader_fails_closed_for_legacy_manifest_pointing_at_foreign_bytes(tmp_path, monkeypatch):
    workspace = _fake_workspace(tmp_path, monkeypatch)
    foreign_source = workspace / "recorded-source.mp4"
    foreign_source.write_bytes(b"foreign-video-bytes")
    _add_measured_sibling(
        workspace,
        name=f"{PARENT_SLUG}-window-01-2500-9500",
        cut_bytes=b"exact-cut-bytes",
        source_video=foreign_source,
        source_video_sha256=None,
    )
    assert (
        br.retained_source_window_pose_measurement_payload(
            _ranked_candidate(workspace), _request(workspace)
        )
        is None
    )


def test_loader_accepts_legacy_manifest_when_recorded_copy_hashes_to_current_bytes(
    tmp_path, monkeypatch
):
    """Retained v1103/v1131 pattern: no recorded sha, but the copy proves identity."""
    workspace = _fake_workspace(tmp_path, monkeypatch)
    recorded_copy = workspace / "sibling-source-copy.mp4"
    recorded_copy.write_bytes(CURRENT_SOURCE_BYTES)
    _add_measured_sibling(
        workspace,
        name=f"{PARENT_SLUG}-window-01-2500-9500",
        cut_bytes=b"exact-cut-bytes",
        source_video=recorded_copy,
        source_video_sha256=None,
    )
    payload = br.retained_source_window_pose_measurement_payload(
        _ranked_candidate(workspace), _request(workspace)
    )
    assert payload is not None
    binding = payload["sourcePoseMeasurementEvidence"]["bindings"][0]
    assert binding["sourceBinding"] == "sourceVideoPathBytes"


def test_loader_fails_closed_without_current_source_bytes(tmp_path, monkeypatch):
    """URL-only candidate: nothing on disk can prove the binding, so reuse stays off."""
    workspace = _fake_workspace(tmp_path, monkeypatch)
    _add_measured_sibling(
        workspace,
        name=f"{PARENT_SLUG}-window-01-2500-9500",
        cut_bytes=b"exact-cut-bytes",
    )
    url_only = _ranked_candidate(workspace)
    url_only.candidate.pop("videoPath")
    assert (
        br.retained_source_window_pose_measurement_payload(
            url_only, _request(workspace)
        )
        is None
    )


def test_loader_fails_closed_when_current_source_bytes_change(tmp_path, monkeypatch):
    workspace = _fake_workspace(tmp_path, monkeypatch)
    _add_measured_sibling(
        workspace,
        name=f"{PARENT_SLUG}-window-01-2500-9500",
        cut_bytes=b"exact-cut-bytes",
    )
    assert (
        br.retained_source_window_pose_measurement_payload(
            _ranked_candidate(workspace), _request(workspace)
        )
        is not None
    )
    _current_source(workspace).write_bytes(CURRENT_SOURCE_BYTES + b"-replaced")
    assert (
        br.retained_source_window_pose_measurement_payload(
            _ranked_candidate(workspace), _request(workspace)
        )
        is None
    )


def test_loader_fails_closed_on_malformed_source_video_sha(tmp_path, monkeypatch):
    workspace = _fake_workspace(tmp_path, monkeypatch)
    _add_measured_sibling(
        workspace,
        name=f"{PARENT_SLUG}-window-01-2500-9500",
        cut_bytes=b"exact-cut-bytes",
        source_video_sha256="deadbeef",
    )
    assert (
        br.retained_source_window_pose_measurement_payload(
            _ranked_candidate(workspace), _request(workspace)
        )
        is None
    )


def test_selection_manifest_records_current_source_video_sha(tmp_path):
    """Producer metadata: the lineage manifest must carry the candidate source bytes sha."""
    workspace = tmp_path / "candidate"
    source_video = tmp_path / "source.mp4"
    source_video.write_bytes(CURRENT_SOURCE_BYTES)
    (workspace / "input").mkdir(parents=True)
    (workspace / "input" / "selected_segment.mp4").write_bytes(b"cut-bytes")
    br.write_pre_reconstruction_source_selection_manifest(
        ranked_candidate=_ranked_candidate(tmp_path),
        candidate_workspace=workspace,
        source_video_path=source_video,
        detection_source_video_path=source_video,
        source_window=br.DetectionWindow(index=0, start_seconds=0.0, end_seconds=7.0),
        detection_source_offset_seconds=0.0,
        source_chunk_hint=None,
        ranking=None,
        render_seconds=0.0,
        vlm_seconds=0.0,
        exercise_motion_contract=None,
        source_detection_result=None,
        chunk_estimate=SimpleNamespace(),
        segment_settings=None,
    )
    manifest = json.loads(
        (workspace / "segment_detection" / "segment_selection.json").read_text(
            encoding="utf-8"
        )
    )
    assert manifest["sourceVideoSha256"] == br.file_sha256(source_video)
