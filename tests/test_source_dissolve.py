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
