from __future__ import annotations

import hashlib
import json
from pathlib import Path

from exercise_motion_pkg import source_frame_clock as clocks

FPS = 2.0


def _write(path: Path, payload: bytes | dict) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = payload if isinstance(payload, bytes) else json.dumps(payload).encode("utf-8")
    path.write_bytes(data)
    return hashlib.sha256(data).hexdigest()


def _clock(*, source: Path, output: Path, source_sha: str, output_sha: str,
           source_count: int, frame_indices: list[int], crop_start: float = 0.0,
           crop_end: float | None = None) -> dict:
    return {
        "schemaVersion": 2,
        "sourceVideoPath": str(source.resolve()),
        "sourceVideoSha256": source_sha,
        "sourceFps": FPS,
        "sourceFrameCount": source_count,
        "sourceOriginTimeSec": 0.0,
        "outputVideoPath": str(output.resolve()),
        "outputVideoSha256": output_sha,
        "outputFps": FPS,
        "outputFrameCount": len(frame_indices),
        "cropStartSeconds": crop_start,
        "cropEndSeconds": crop_end if crop_end is not None else len(frame_indices) / FPS,
        "sourcePtsVerification": {"timeBaseSec": 0.5},
        "outputPtsVerification": {"timeBaseSec": 0.5},
        "frames": [{
            "outputFrameIndex": index,
            "sourceFrameIndex": source_index,
            "sourceTimeSec": source_index / FPS,
        } for index, source_index in enumerate(frame_indices)],
    }


def _scenario(tmp_path: Path, monkeypatch, *, mismatched_source: bool):
    cand = tmp_path / "cand"
    retained = tmp_path / "retained"
    original = tmp_path / "original.mp4"
    original_sha = _write(original, b"shared original source bytes")
    other = tmp_path / "other.mp4"
    other_sha = _write(other, b"a different original source")

    # New cut: a 61-frame-style prefix chunk of the shared original.
    sel_chunk = cand / "source" / "source_ranked_best_chunk.mp4"
    sel_chunk_sha = _write(sel_chunk, b"new cut chunk bytes")
    sel_cut = cand / "input" / "selected_segment.mp4"
    sel_cut_sha = _write(sel_cut, b"new cut selected bytes")
    sel_clock = _clock(source=sel_chunk, output=sel_cut, source_sha=sel_chunk_sha,
                       output_sha=sel_cut_sha, source_count=3, frame_indices=[0, 1, 2])
    sel_clock_path = clocks.source_frame_clock_path_for_video(sel_cut)
    _write(sel_clock_path, sel_clock)
    _write(cand / "segment_detection" / "segment_selection.json", {
        "selectedSegmentPath": str(sel_cut.resolve()),
        "selectedSegmentSha256": sel_cut_sha,
        "selectedSegmentSourceVideoPath": str(sel_chunk.resolve()),
        "selectedSegmentSourceVideoSha256": sel_chunk_sha,
        "selectedSegmentCropStartSeconds": 0.0,
        "selectedSpanInOriginalSource": {"startSeconds": 0.0, "endSeconds": 1.5},
        "sourceVideoPath": str(original.resolve()),
        "sourceVideoSha256": original_sha,
        "detectionSourceVideoPath": str(sel_chunk.resolve()),
        "sourceChunkHint": {"startSeconds": 0.0, "endSeconds": 1.5},
    })
    _write(cand / "segment_detection" / "exact_source_pose_reference.json",
           {"sourceVideoSha256": sel_cut_sha})

    # Retained reconstruction: a longer sibling chunk of the same original.
    mot_chunk = retained / "source" / "source_ranked_best_chunk.mp4"
    mot_chunk_sha = _write(mot_chunk, b"retained chunk bytes")
    mot_video = retained / "input" / "reconstruction_inference.mp4"
    mot_video_sha = _write(mot_video, b"retained motion video")
    mot_clock = _clock(source=mot_chunk, output=mot_video, source_sha=mot_chunk_sha,
                       output_sha=mot_video_sha, source_count=5,
                       frame_indices=[0, 1, 2, 3, 4])
    _write(clocks.source_frame_clock_path_for_video(mot_video), mot_clock)
    _write(retained / "segment_detection" / "segment_selection.json", {
        "sourceVideoPath": str(original.resolve()),
        "sourceVideoSha256": original_sha,
        "detectionSourceVideoPath": str(mot_chunk.resolve()),
        "sourceChunkHint": {"startSeconds": 0.0, "endSeconds": 2.5},
    })

    motion_source = other if mismatched_source else original
    motion_source_sha = other_sha if mismatched_source else original_sha
    sel_chunk_clock = _clock(source=original, output=sel_chunk, source_sha=original_sha,
                             output_sha=sel_chunk_sha, source_count=20,
                             frame_indices=[0, 1, 2])
    mot_chunk_clock = _clock(source=motion_source, output=mot_chunk,
                             source_sha=motion_source_sha, output_sha=mot_chunk_sha,
                             source_count=20, frame_indices=[0, 1, 2, 3, 4])

    def resolved_chunk_clock(path: Path, *, expected_source_sha256=None):
        resolved = Path(path).expanduser().resolve()
        if resolved == sel_chunk.resolve():
            return sel_chunk_clock
        if resolved == mot_chunk.resolve():
            return mot_chunk_clock
        raise AssertionError(f"unexpected chunk clock request: {resolved}")

    def load_clock(path: Path, *, expected_video_path=None):
        resolved = Path(path).expanduser().resolve()
        if resolved == sel_clock_path.resolve():
            return sel_clock
        if resolved == clocks.source_frame_clock_path_for_video(mot_video).resolve():
            return mot_clock
        raise AssertionError(f"unexpected clock request: {resolved}")

    monkeypatch.setattr(clocks, "_recover_ranked_chunk_source_clock", resolved_chunk_clock)
    monkeypatch.setattr(clocks, "load_verified_source_frame_clock", load_clock)
    return cand, sel_cut, mot_video, mot_clock, original_sha, sel_cut_sha


def test_shared_original_source_composition_maps_sibling_chunks(tmp_path, monkeypatch):
    cand, sel_cut, mot_video, mot_clock, original_sha, sel_cut_sha = _scenario(
        tmp_path, monkeypatch, mismatched_source=False)
    mapping = clocks.verified_source_timeline_mapping(
        workspace=cand,
        source_pose={"sourceTimeOriginSec": 0.0, "frames": [
            {"sourceTimeSec": 0.0}, {"sourceTimeSec": 0.5}]},
        clock_receipt=mot_clock,
        expected_motion_video_path=mot_video,
    )
    assert mapping is not None
    assert mapping["parentSourceSha256"] == original_sha
    assert mapping["selectedSegmentSha256"] == sel_cut_sha
    assert mapping["selectedFrameCount"] == 3
    assert mapping["sharedSourceComposition"]["sharedSourceVideoSha256"] == original_sha
    assert [row["parentSourceFrameIndex"] for row in mapping["selectedFrameLineage"]] == [0, 1, 2]


def test_shared_original_source_composition_rejects_different_source(tmp_path, monkeypatch):
    cand, _sel_cut, mot_video, mot_clock, original_sha, _sel_sha = _scenario(
        tmp_path, monkeypatch, mismatched_source=True)
    mapping = clocks.verified_source_timeline_mapping(
        workspace=cand,
        source_pose={"sourceTimeOriginSec": 0.0, "frames": [
            {"sourceTimeSec": 0.0}, {"sourceTimeSec": 0.5}]},
        clock_receipt=mot_clock,
        expected_motion_video_path=mot_video,
    )
    assert mapping is None
