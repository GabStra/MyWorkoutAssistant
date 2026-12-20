"""Both branches must finish before the combined worker publishes frame data."""

import contextlib
import sys
import threading
from types import SimpleNamespace

import pytest

from exercise_motion_pkg import gvhmr_warm_worker as worker


@pytest.mark.parametrize("failure", ["pose", "features"])
def test_failed_branch_leaves_no_cache_and_worker_can_retry(tmp_path, monkeypatch, failure):
    torch = pytest.importorskip("torch")
    images, boxes = torch.ones(3, 3), torch.ones(3, 3)
    crops = SimpleNamespace(get_batch=lambda path, track: (images, boxes))
    monkeypatch.setitem(sys.modules, "hmr4d.utils.preproc.vitfeat_extractor", crops)
    barrier = threading.Barrier(2, timeout=5)
    finished = threading.Event()

    def extract(branch, frames, centers):
        assert frames is images and centers is boxes
        barrier.wait()
        if failure == branch:
            raise RuntimeError(branch)
        finished.set()
        return frames

    demo = SimpleNamespace(
        Tracker=lambda: SimpleNamespace(get_one_track=lambda path: boxes),
        get_bbx_xys_from_xyxy=lambda track, base_enlarge: track,
        VitPoseExtractor=lambda: SimpleNamespace(extract=lambda *args: extract("pose", *args)),
        Extractor=lambda: SimpleNamespace(extract_video_features=lambda *args: extract("features", *args)),
    )
    paths = SimpleNamespace(bbx=tmp_path / "boxes.pt", vitpose=tmp_path / "pose.pt",
                            vit_features=tmp_path / "features.pt")
    cfg = SimpleNamespace(paths=paths, video_path="clip", static_cam=True, verbose=False)
    state = dict(demo=demo, parallelFeatures=True, memoizePreprocessGetBatch=contextlib.nullcontext)
    with pytest.raises(RuntimeError, match=failure):
        worker._preprocess(state, cfg, {})
    assert finished.is_set()
    assert not list(tmp_path.iterdir())

    failure = None
    worker._preprocess(state, cfg, {})
    assert all(path.is_file() for path in vars(paths).values())
    cached = []
    demo.run_preprocess = cached.append
    worker._preprocess(state, cfg, {})
    assert cached == [cfg]


def test_dual_gpu_reconstruction_cache_tracks_placement_not_worker_restart(tmp_path, monkeypatch):
    import json
    from exercise_motion_pkg import pipeline

    monkeypatch.setattr(pipeline, "gvhmr_source_tree_identity", lambda: "test")
    request = pipeline.GenerateRequest(
        exercise_slug="clip", workspace=tmp_path, video_path=tmp_path / "input.mp4",
        use_warm_gvhmr_worker=True, gvhmr_worker_session_dir=tmp_path,
    )

    def identity(pose_device, pid):
        (tmp_path / "ready.json").write_text(json.dumps({
            "gpuDevice": "1", "vitPoseGpuDevice": pose_device, "pid": pid,
        }))
        return pipeline.reconstruction_runtime_identity(request)

    assert identity("1", 1) != identity("0", 1)
    assert identity("0", 1) == identity("0", 2)


def test_lazy_worker_keeps_reconstruction_key_through_startup(tmp_path, monkeypatch):
    import json
    from exercise_motion_pkg import pipeline

    monkeypatch.setattr(pipeline, "gvhmr_source_tree_identity", lambda: "test")
    monkeypatch.setenv("EXERCISE_MOTION_GVHMR_FEATURE_DEVICES", "1,0")
    video = tmp_path / "input.mp4"
    video.write_bytes(b"clip")
    request = pipeline.GenerateRequest(
        exercise_slug="clip", workspace=tmp_path, video_path=video, use_reconstruction_docker=False,
        use_warm_gvhmr_worker=True, gvhmr_worker_session_dir=tmp_path,
    )
    cold = pipeline.reconstruction_content_cache_key(request, video)
    ready = {"gpuDevice": "1", "vitPoseGpuDevice": "0"}
    (tmp_path / "ready.json").write_text(json.dumps(ready))
    assert pipeline.reconstruction_content_cache_key(request, video) == cold
    runtime = pipeline.reconstruction_runtime_identity(request)
    pipeline._verify_feature_devices(runtime, ready)
    with pytest.raises(RuntimeError, match="placement changed"):
        pipeline._verify_feature_devices(runtime, dict(ready, vitPoseGpuDevice="1"))
