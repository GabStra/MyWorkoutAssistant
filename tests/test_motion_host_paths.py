"""Path and source identity after host modules move below the deployment scripts."""
from contextlib import nullcontext
import os
from pathlib import Path

import pytest

from exercise_motion_pkg import gvhmr_prepare, gvhmr_runner, pipeline, preview, stage_cache
from exercise_motion_pkg import reconstruction_runner, unidepth_runner
from exercise_motion_pkg.contracts import source_paths

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "exercise_motion_pkg"


def test_reconstruction_paths_before_process_launch(tmp_path, monkeypatch):
    assert unidepth_runner.default_unidepth_root() == ROOT / "third_party/UniDepth"
    assert reconstruction_runner.DEFAULT_RECONSTRUCTION_BODY_MODEL_ROOT == (
        ROOT / "third_party/GVHMR/inputs/checkpoints/body_models"
    )
    assert ROOT / "docker/gvhmr/Dockerfile" in pipeline.gvhmr_runtime_dependency_paths()

    class BeforeLaunch(Exception):
        pass

    def command(**kwargs):
        assert kwargs["export_script"] == PACKAGE / "gvhmr_pkl_export.py"
        return ["simulated"]

    def inspect_process(args, **kwargs):
        assert args == ["simulated"]
        assert kwargs["cwd"] == str(PACKAGE)
        raise BeforeLaunch

    monkeypatch.setattr(gvhmr_runner, "build_gvhmr_command", command)
    monkeypatch.setattr(gvhmr_runner, "run_reconstruction_process", inspect_process)
    monkeypatch.setattr(gvhmr_runner, "exclusive_gpu_device", lambda: None)
    monkeypatch.setattr(gvhmr_runner, "gpu_stage_lock", lambda **kwargs: nullcontext(0.0))
    monkeypatch.setattr(gvhmr_runner, "reconstruction_docker_run_lock", lambda **kwargs: nullcontext(0.0))
    monkeypatch.setattr(gvhmr_prepare, "claim", lambda *args: None)
    with pytest.raises(BeforeLaunch):
        gvhmr_runner._run_gvhmr_locally_queued.__wrapped__(
            input_video=tmp_path / "input.mp4", output_root=tmp_path / "output", logs_dir=tmp_path / "logs",
        )


def _assert_content_bound(path, identity):
    original = path.read_bytes()
    initial = identity()
    stamp = path.stat()
    path.write_bytes(b"B" * len(original))
    os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    assert identity() != initial
    path.write_bytes(original)
    assert identity() == initial


def test_reconstruction_and_processing_keys_include_both_runner_paths(tmp_path, monkeypatch):
    package = tmp_path / "exercise_motion_pkg"
    monkeypatch.setattr(source_paths, "PACKAGE_ROOT", package)
    monkeypatch.setattr(pipeline, "__file__", str(package / "orchestration/pipeline.py"))
    video = tmp_path / "input.mp4"
    video.write_bytes(b"input")
    request = pipeline.GenerateRequest("exercise", tmp_path, video_path=video, motion_reconstruction_backend="gvhmr")

    def reconstruction_key():
        return pipeline.reconstruction_content_cache_key(request, video, runtime_identity={"cacheable": True})

    def processing_key():
        return stage_cache.cache_key({}, list(pipeline.gvhmr_runtime_dependency_paths()))

    for name in ("gvhmr_runner.py", "reconstruction/gvhmr_runner.py"):
        path = package / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"A")
        _assert_content_bound(path, reconstruction_key)
        _assert_content_bound(path, processing_key)


def test_preview_signature_tracks_both_sources_and_flat_mesh(tmp_path, monkeypatch):
    monkeypatch.setattr(preview, "__file__", str(tmp_path / "rendering/preview.py"))
    for name in source_paths.expanded_names(("preview.py", "wear_exact_mesh.js", "temporal_quality.py", "render_geometry.py")):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"A")
    for name in ("preview.py", "rendering/preview.py", "wear_exact_mesh.js"):
        _assert_content_bound(tmp_path / name, preview.preview_runtime_signature)
