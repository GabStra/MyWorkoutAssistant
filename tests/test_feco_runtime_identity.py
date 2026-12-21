"""Preserve FECO runner, socket key and cache bindings across package moves."""
import hashlib
import json
from pathlib import Path
import tempfile

from exercise_motion_pkg import feco_review
from exercise_motion_pkg.caching import feco_evidence
from exercise_motion_pkg.infrastructure import feco_runtime


def test_feco_runner_paths_and_socket_identity(tmp_path):
    runner = Path(__file__).resolve().parents[1] / "exercise_motion_pkg/feco_inference.py"
    assert feco_runtime.RUNNER == runner
    assert feco_runtime.LOCAL_HOME == runner.resolve().parents[1] / "models/feco-home.txt"
    runner_hash = hashlib.sha256(runner.read_bytes()).hexdigest()
    key = hashlib.sha256(
        f"{tmp_path.resolve()}:{feco_review.CHECKPOINT}:1:{runner_hash}".encode()
    ).hexdigest()[:12]
    assert feco_review._worker_socket_path(tmp_path, "1") == (
        Path(tempfile.gettempdir()) / f"mwa-feco-{key}.sock"
    )


def test_feco_prior_receipt_reuses_exact_result_without_inference(tmp_path, monkeypatch):
    monkeypatch.setenv("MWA_FECO_HOME", str(tmp_path))
    def unexpected_call(*args):
        raise AssertionError("Unexpected inference")
    monkeypatch.setattr(feco_evidence, "_run_dense_inference", unexpected_call)
    pose = {"sourceVideoSha256": "source", "coordinateSpace": "normalized_image_xy",
            "frames": [{}]}
    result = {"regionSizes": feco_review.REGION_SIZES, "threshold": 0.5,
              "feet": {"left": [None], "right": [None]}}
    identity = {"sourceVideoSha256": "source", "pose": feco_review._digest(pose),
                "checkpoint": feco_review.CHECKPOINT, "segments": feco_review.SEGMENTS,
                "runner": hashlib.sha256(feco_review.RUNNER.read_bytes()).hexdigest()}
    cache = tmp_path / "review-cache"
    cache.mkdir()
    (cache / (feco_review._digest(identity) + ".json")).write_text(json.dumps({
        "identity": identity, "sha256": feco_review._digest(result), "result": result,
    }))
    steps = []
    assert feco_review.dense_review_evidence is feco_evidence.dense_review_evidence
    assert feco_review.dense_review_evidence(tmp_path / "source.mp4", pose, "source", steps) == result
    assert steps == ["feco_dense_cache_hit"]
