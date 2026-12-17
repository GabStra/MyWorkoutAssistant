from pathlib import Path

import numpy as np
import pytest

from exercise_motion_pkg import bake_and_rank as bake


@pytest.mark.parametrize("dissolve", [True, False])
def test_source_dissolve_excludes_blend_but_not_continuous_motion(tmp_path: Path, dissolve):
    cv2 = pytest.importorskip("cv2")
    pytest.importorskip("scenedetect")
    path = tmp_path / "source.mp4"
    fps = 30
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (320, 180))
    assert writer.isOpened()
    rng = np.random.default_rng(42)
    outgoing, incoming = (
        cv2.resize(rng.integers(30, 226, (36, 64, 3), dtype=np.uint8), (320, 180))
        for _ in range(2)
    )
    try:
        for i in range(90):
            if dissolve:
                alpha = max(0, min(1, (i - 34) / 22))
                frame = cv2.addWeighted(outgoing, 1 - alpha, incoming, alpha, 0)
            else:
                frame = np.roll(outgoing, i, axis=1)
            cv2.circle(frame, (120 + int(22 * np.sin(i / 5)), 90), 14, (25, 50, 225), -1)
            writer.write(frame)
    finally:
        writer.release()

    timeline = bake.DetectionWindow(index=0, start_seconds=0, end_seconds=3)
    analysis = bake.detect_source_scene_boundaries(path, timeline_window=timeline)
    assert analysis["status"] == "ok"
    intervals = analysis["transitionIntervals"]
    if not dissolve:
        assert not intervals
        assert bake.source_cut_scene_integrity_metrics(analysis, candidate_window=timeline)["passed"]
        return

    interval, = intervals
    start, end = interval["startSeconds"], interval["endSeconds"]
    assert 0.6 < start <= 35 / fps < 55 / fps <= end < 2.5
    # A short overlap near an edge must not inherit the hard-cut tolerance.
    overlap = bake.DetectionWindow(index=0, start_seconds=start - 0.5, end_seconds=start + 0.05)
    integrity = bake.source_cut_scene_integrity_metrics(analysis, candidate_window=overlap)
    assert not integrity["passed"]
    assert integrity["overlappingTransitionIntervals"] == [interval]
    windows = bake.cut_free_source_scene_windows(analysis, timeline_window=timeline)
    assert [(w.start_seconds, w.end_seconds) for w in windows] == [(0, start), (end, 3)]

def test_missing_scene_runtime_cannot_be_recorded_as_a_bad_source(tmp_path, monkeypatch):
    import sys
    from exercise_motion_pkg.runtime_preflight import MotionRuntimeError

    monkeypatch.setitem(sys.modules, "scenedetect", None)
    video = tmp_path / "source.mp4"
    video.write_bytes(b"retained input")
    cache = tmp_path / "analysis.json"
    with pytest.raises(MotionRuntimeError, match="Scene detection unavailable"):
        bake.detect_source_scene_boundaries(
            video, timeline_window=bake.DetectionWindow(0, 0, 5), cache_path=cache)
    assert not cache.exists()


def test_unavailable_scene_evidence_reopens_only_unresolved_sources(tmp_path):
    import json
    from exercise_motion_pkg import source_review_authority as authority, source_outcomes

    path = tmp_path / "segment_detection" / "segment_selection.json"
    path.parent.mkdir()
    scene = {"status": "dependency_unavailable", "passed": False}
    payload = {"selectedSpan": None, "sourceCutRanking": {"payload": {
        "sourceReviewAuthorityVersion": authority.SOURCE_REVIEW_AUTHORITY_VERSION,
        "sourceCutCandidates": [{"visualIntegrity": {"sceneDetection": scene}}],
    }}}
    path.write_text(json.dumps(payload))
    result = {"candidateWorkspace": str(tmp_path), "candidate": {"videoId": "clip"},
              "status": "skipped_pre_reconstruction_source_validation"}
    assert authority.candidate_needs_authority_replay(tmp_path)
    assert source_outcomes.update_source_outcome_index(tmp_path / "stats.json", [result]) is None
    payload["selectedSpan"] = {"startSeconds": 0, "endSeconds": 3}
    assert not authority.rejection_needs_authority_replay(payload)
    payload["selectedSpan"] = None
    scene.update(status="ok", internalBoundarySeconds=[2.5])
    path.write_text(json.dumps(payload))
    assert not authority.candidate_needs_authority_replay(tmp_path)
    assert source_outcomes.update_source_outcome_index(tmp_path / "stats.json", [result])
