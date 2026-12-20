import json
import os
import shutil
import subprocess
from dataclasses import replace
from pathlib import Path

import pytest

from exercise_motion_pkg import segment_detection as sd
from exercise_motion_pkg.ffmpeg_utils import resolve_ffmpeg_path


class CountingClient:
    def __init__(self):
        self.calls = 0

    def detect_window(self, *, frame_paths, window, exercise_name, require_complete_execution=True):
        self.calls += 1
        return sd.WindowDetection(
            window=window, movement_present=True, contains_movement_start=True,
            contains_movement_end=True, movement_start_seconds=window.start_seconds,
            movement_end_seconds=window.end_seconds, confidence=0.9, summary="s", reason="r",
            camera_variation=0.0, frame_paths=[str(path) for path in frame_paths])


@pytest.fixture()
def video(tmp_path):
    path = tmp_path / "clip.mp4"
    subprocess.run([resolve_ffmpeg_path(), "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                    "testsrc=size=160x120:rate=10:duration=6", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    str(path)], check=True)
    return path


@pytest.fixture()
def workspace_alias(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    alias = tmp_path / "alias"
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(root), str(alias))
    else:
        alias.symlink_to(root, target_is_directory=True)
    return alias


def test_strict_render_publishes_and_reuses_frames_across_aliases(workspace_alias, video, monkeypatch):
    from exercise_motion_pkg import bake_and_rank as bake

    output = workspace_alias / "review" / "strict_uniform"
    window = sd.DetectionWindow(0, 0.0, 3.0)
    plan = sd.build_strict_decoded_exposure_plan(
        video_path=video, start_seconds=0.0, end_seconds=3.0, frame_count=8)
    options = dict(video_path=video, window=window, frame_count=8, strict_exposure_plan=plan,
                   contact_sheet_tile_width=160, contact_sheet_frames_per_sheet_override=8,
                   contact_sheet_jpeg_quality=90, crop_empty_borders=True)
    # Direct extraction also has to work without the workspace launcher.
    bake._render_video_window_contact_sheet_uncached(output_dir=output, **options)
    rows = json.loads((output / "contact_sheet_evidence.json").read_text())["selected"]
    assert len(rows) == 8
    for row in rows:
        for key in ("imagePath", "samplePath"):
            path = Path(row[key])
            assert path.is_relative_to(output.resolve()) and path.is_file()

    sheets = bake.render_video_window_contact_sheet(output_dir=output, **options)
    assert sheets and all(path.is_file() for path in sheets)
    monkeypatch.setattr(bake, "_render_video_window_contact_sheet_uncached",
                        lambda **kwargs: pytest.fail("alias caused duplicate rendering"))
    assert bake.render_video_window_contact_sheet(output_dir=output.resolve(), **options) == sheets


def _settings(**changes):
    base = sd.DetectionSettings(window_seconds=3.0, overlap_seconds=1.0, frames_per_window=2,
                                max_frame_width=160, enable_boundary_refinement=False,
                                refinement_frames_per_window=0, classification_workers=1,
                                min_segment_seconds=1.0, max_segment_seconds=6.0)
    return replace(base, **changes)


IDENTITY = {"model": {"llama_cpp_model": {"sha256": "m1"}}, "code": "c1"}


def _detect(video, out, cache, client, settings=None, identity=IDENTITY, exercise="Push-Up"):
    return sd.detect_exercise_segment(
        video_path=video, output_dir=out, settings=settings or _settings(),
        exercise_name=exercise, client=client, cache_dir=cache, cache_identity=identity)


def test_equivalent_requests_run_detection_once_and_rebind_frames(tmp_path, video, workspace_alias):
    cache, client = tmp_path / "cache", CountingClient()
    first = _detect(video, workspace_alias / "frames", cache, client)
    # Older receipts stored a logical root alongside physical frame paths.
    receipt = next(cache.glob("*/meta.json"))
    meta = json.loads(receipt.read_text())
    meta["framesRoot"] = str(workspace_alias / "frames")
    receipt.write_text(json.dumps(meta))
    calls = client.calls
    assert calls > 0 and first.cache["status"] == "miss"
    second = _detect(video, tmp_path / "ws2" / "frames", cache, client)
    assert client.calls == calls and second.cache["status"] == "hit"
    assert second.cache["avoidedWindowClassifications"] == len(first.windows)
    assert second.detected_span == first.detected_span
    paths = [Path(p) for window in second.windows for p in window.frame_paths]
    assert paths and all(p.is_file() and str(tmp_path / "ws2") in str(p) for p in paths)


def test_distinct_effective_inputs_trigger_fresh_inference(tmp_path, video):
    cache, client = tmp_path / "cache", CountingClient()
    _detect(video, tmp_path / "a" / "frames", cache, client)
    calls = client.calls
    _detect(video, tmp_path / "b" / "frames", cache, client, _settings(max_segment_seconds=4.0))
    assert client.calls > calls


def test_transport_settings_do_not_split_the_cache(tmp_path, video):
    cache, client = tmp_path / "cache", CountingClient()
    _detect(video, tmp_path / "a" / "frames", cache, client)
    calls = client.calls
    again = _detect(video, tmp_path / "b" / "frames", cache, client,
                    _settings(request_timeout_seconds=5.0, classification_workers=2))
    assert client.calls == calls and again.cache["status"] == "hit"


def test_incomplete_classification_is_never_cached(tmp_path, video):
    class Failing(CountingClient):
        def detect_window(self, **kwargs):
            result = super().detect_window(**kwargs)
            return replace(result, confidence=0.0)
    cache = tmp_path / "cache"
    _detect(video, tmp_path / "a" / "frames", cache, Failing())
    assert not [p for p in cache.iterdir() if not p.name.startswith(".")] if cache.exists() else True


def test_sampling_temperature_disables_the_cache(tmp_path, video):
    cache, client = tmp_path / "cache", CountingClient()
    result = _detect(video, tmp_path / "a" / "frames", cache, client, _settings(llama_cpp_temperature=0.7))
    assert result.cache == {"status": "miss", "reason": "non_deterministic_temperature", "key": None}


def test_changed_model_or_prompt_code_identity_invalidates_reuse(tmp_path, video):
    cache, client = tmp_path / "cache", CountingClient()
    _detect(video, tmp_path / "a" / "frames", cache, client)
    calls = client.calls
    other_model = {**IDENTITY, "model": {"llama_cpp_model": {"sha256": "m2"}}}
    assert _detect(video, tmp_path / "b" / "frames", cache, client, identity=other_model).cache["status"] == "miss"
    assert client.calls > calls
    calls = client.calls
    other_code = {**IDENTITY, "code": "c2"}
    assert _detect(video, tmp_path / "c" / "frames", cache, client, identity=other_code).cache["status"] == "miss"
    assert client.calls > calls


def test_unverified_model_identity_bypasses_the_cache(tmp_path, video):
    cache, client = tmp_path / "cache", CountingClient()
    first = _detect(video, tmp_path / "a" / "frames", cache, client, identity=None)
    calls = client.calls
    again = _detect(video, tmp_path / "b" / "frames", cache, client, identity=None)
    assert first.cache["reason"] == again.cache["reason"] == "model_identity_unavailable"
    assert client.calls == 2 * calls and not cache.exists()


def test_changed_exercise_or_focus_scope_invalidates_reuse(tmp_path, video):
    cache, client = tmp_path / "cache", CountingClient()
    _detect(video, tmp_path / "a" / "frames", cache, client)
    calls = client.calls
    assert _detect(video, tmp_path / "b" / "frames", cache, client, exercise="Squat").cache["status"] == "miss"
    assert client.calls > calls
    calls = client.calls
    scoped = _settings(static_challenge_focus_regions=("head",))
    assert _detect(video, tmp_path / "c" / "frames", cache, client, scoped).cache["status"] == "miss"
    assert client.calls > calls


def test_supervised_basalt_detection_binds_bundle_vision_and_runtime(tmp_path, monkeypatch):
    import struct
    import time
    from exercise_motion_pkg import bake_and_rank as bake

    alias, url = "local-model", "http://127.0.0.1:8095"
    request = bake.BakeAndRankRequest(
        tmp_path, tmp_path, None, llama_cpp_model=alias, llama_cpp_mmproj="",
        llama_cpp_base_url=url, shared_llama_server_session_dir=tmp_path)
    runtime = tmp_path / "runtime"
    engine = runtime / "bin/basalt"
    for path in (engine, runtime / "serve/server.py", runtime / "serve/engine/vision.py",
                 runtime / "serve/engine/modelfile.py"):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"runtime")
    bundle = tmp_path / "model.basalt"
    header = bytearray(65536)
    struct.pack_into("<8sIIQ", header, 0, b"BASALTMF", 2, 2, len(header) + 2)
    for index, name in enumerate((b"dense", b"vision/mmproj")):
        struct.pack_into("<64sQQ32s", header, 64 + 128 * index, name,
                         len(header) + index, 1, bytes([index + 1]) * 32)
    bundle.write_bytes(header + b"ab")
    config = runtime / "overlap.json"
    config.write_text(json.dumps({"models": [
        {"alias": alias, "model": str(bundle), "vision": "dynamic"}]}))
    ready = tmp_path / "ready.json"
    ready.write_text(json.dumps({"model": alias, "baseUrl": url, "pid": 42,
                                 "startedAtUnixSeconds": int(time.time()) + 1}))
    proc = tmp_path / "proc/42"
    proc.mkdir(parents=True)
    (proc / "cwd").symlink_to(runtime)
    (proc / "cmdline").write_bytes("\0".join([
        "python", "-m", "serve.server", "--engine-bin", str(engine),
        "--config", str(config), "--host", "127.0.0.1", "--port", "8095"]).encode())
    monkeypatch.setattr(bake, "Path", lambda path: tmp_path / "proc" if path == "/proc" else Path(path))

    def identity():
        return bake._basalt_detection_identity(request, alias)

    initial = identity()
    assert initial and identity() == initial
    assert bake._basalt_detection_identity(request, "other") is None
    for content in (b"xb", b"xy"):
        bundle.write_bytes(header + content)
        changed = identity()
        assert changed and changed != initial
        initial = changed
    engine.write_bytes(b"new runtime")
    assert identity() != initial
    config.write_text(config.read_text().replace("dynamic", "cpu"))
    assert identity() is None
    config.write_text(config.read_text().replace("cpu", "dynamic"))
    header[192] = 0
    bundle.write_bytes(header + b"ab")
    assert identity() is None
