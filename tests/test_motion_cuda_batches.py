"""Simulate CUDA allocation failures without allocating on a GPU."""
from contextlib import nullcontext
from types import SimpleNamespace

import numpy as np
import pytest

from exercise_motion_pkg import feco_inference, pose_prefilter as pose


torch = pytest.importorskip("torch")


@pytest.mark.parametrize("limit,error", [(2, torch.cuda.OutOfMemoryError),
                                         (0, torch.cuda.OutOfMemoryError), (0, RuntimeError)])
def test_yolo_batch_recovery(monkeypatch, tmp_path, limit, error):
    import cv2
    from exercise_motion_pkg.source_validation import person_identity as person_identity_review

    capture = SimpleNamespace(isOpened=lambda: True, release=lambda: None)
    monkeypatch.setattr(cv2, "VideoCapture", lambda _: capture)
    monkeypatch.setattr(pose, "read_basic_video_metadata", lambda _: pose.BasicVideoMetadata(1, 11, 8, 8))
    monkeypatch.setattr(pose, "resolve_pose_model_path", lambda _: "mock.pt")
    monkeypatch.setattr(pose, "exclusive_gpu_device", lambda: None)
    monkeypatch.setattr(pose, "gpu_stage_lock", lambda **_: nullcontext(0.0))
    monkeypatch.setattr(pose, "resolve_yolo_device", lambda _: "1")
    monkeypatch.setattr(pose, "load_thread_local_yolo_pose_model", lambda _: object())
    monkeypatch.setattr(pose, "iter_sampled_video_frames", lambda *_: enumerate(range(11)))
    monkeypatch.setattr(person_identity_review, "apply_source_identity_review", lambda **kw: (kw["samples"], {}))
    monkeypatch.setattr(pose, "score_pose_samples", lambda *_a, **_kw: pose.PosePrefilterResult(False, 0, [], {}))
    calls, seen = [], []

    def predict(_, *, frame_indices, frames, **kwargs):
        assert frame_indices == frames
        calls.append(len(frames))
        if len(frames) > limit:
            raise error("simulated failure")
        seen.extend(frame_indices)
        return [pose.PoseSample(i, []) for i in frame_indices]

    monkeypatch.setattr(pose, "pose_samples_from_yolo_batch", predict)
    settings = pose.PosePrefilterSettings(batch_size=8)
    if not limit:
        with pytest.raises(error, match="simulated failure"):
            pose.run_yolo_pose_prefilter(video_path=tmp_path / "source.mp4", settings=settings)
        assert calls == ([8, 4, 2, 1] if error is torch.cuda.OutOfMemoryError else [8])
        return
    result = pose.run_yolo_pose_prefilter(video_path=tmp_path / "source.mp4", settings=settings)
    assert seen == list(range(11))
    assert calls == [8, 4, 2, 2, 2, 2, 2, 1]
    assert result.payload["reducedBatchSize"] == 2


def test_feco_retries_both_feet_without_shifting_masks(monkeypatch):
    frame = np.ones((2, 2, 3), dtype=np.uint8)
    capture = SimpleNamespace(get=lambda _: 1, read=lambda: (True, frame), release=lambda: None)
    cv2 = SimpleNamespace(VideoCapture=lambda _: capture, CAP_PROP_FPS=0,
                          cvtColor=lambda rgb, _: rgb, COLOR_BGR2RGB=1)
    device = SimpleNamespace(type="cuda")
    calls = []

    def model(inputs, mode):
        batch = inputs["input"]["image"]
        calls.append(len(batch))
        if len(batch) > 4:
            raise torch.cuda.OutOfMemoryError()
        return {"contact_out": batch[:, 0, 0, 0, None].expand(-1, 265)}

    monkeypatch.setattr(torch.Tensor, "to", lambda self, *args, **kwargs: self)
    monkeypatch.setattr(torch.cuda, "empty_cache", lambda: None)
    runtime = dict(torch=torch, cv2=cv2, np=np, model=model, threshold=0.5, regions={"sole": [0]},
                   normalize=lambda tensor: tensor, get_bbox_body=lambda *_a, **_kw: [(0, 0, 2, 2)] * 2,
                   augmentation_contact=lambda rgb, *_, enforce_flip: (rgb * (255 if enforce_flip else 0),))
    points = {"left_shoulder": [0.2, 0.3], "left_ankle": [0.5, 0.8]}
    pose_data = {"imageWidth": 2, "imageHeight": 2, "frames": [
        {"sourceTimeSec": i, "joints": points, "jointConfidence": dict.fromkeys(points, 1)}
        for i in range(11)]}
    result = feco_inference._run_job(runtime, device, {"pose": pose_data, "video": "unused"})
    assert calls == [16, 8, 4, 4, 4, 4, 4, 2]
    assert [row["sole"] for row in result["feet"]["left"]] == [1] * 11
    assert [row["sole"] for row in result["feet"]["right"]] == [0] * 11
