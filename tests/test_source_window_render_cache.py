import json
from pathlib import Path

import pytest

from exercise_motion_pkg import bake_and_rank as bake
from exercise_motion_pkg.segment_detection import DetectionWindow


def test_legacy_cache_key_is_unchanged_by_strict_inventory_version(tmp_path, monkeypatch):
    video = tmp_path / "source.mp4"
    video.write_bytes(b"source")
    keys = []
    def cached_paths(_checkpoint, key, _compute, *, supporting_outputs):
        keys.append(key)
        return []
    monkeypatch.setattr("exercise_motion_pkg.stage_cache.cached_paths", cached_paths)
    window = DetectionWindow(index=0, start_seconds=1.0, end_seconds=2.0)
    bake.render_video_window_contact_sheet(
        video_path=video, window=window, output_dir=tmp_path / "legacy",
        frame_count=8,
    )
    bake.render_video_window_contact_sheet(
        video_path=video, window=window, output_dir=tmp_path / "legacy",
        frame_count=8, strict_exposure_plan=None,
    )
    assert keys[0] == keys[1]


def test_source_window_cache_ignores_unrelated_bake_edits_and_checks_real_inputs(
    tmp_path, monkeypatch,
):
    fake_bake = tmp_path / "bake_and_rank.py"
    extractor = tmp_path / "segment_detection.py"
    video = tmp_path / "source.mp4"
    fake_bake.write_text("unrelated implementation", encoding="utf-8")
    extractor.write_text("extractor v1", encoding="utf-8")
    video.write_bytes(b"video v1")
    monkeypatch.setattr(bake, "__file__", str(fake_bake))
    monkeypatch.setattr(bake, "PACKAGE_ROOT", tmp_path)

    render_calls = []

    def render(**kwargs):
        render_calls.append(kwargs)
        output_dir = kwargs["output_dir"]
        output_dir.mkdir(parents=True, exist_ok=True)
        sheet = output_dir / "contact_sheet.jpg"
        sheet.write_bytes(f"sheet-{len(render_calls)}".encode())
        (output_dir / "frame_01.jpg").write_bytes(b"frame")
        (output_dir / "contact_sheet_evidence.json").write_text("{}", encoding="utf-8")
        return [sheet]

    monkeypatch.setattr(bake, "_render_video_window_contact_sheet_uncached", render)
    output = tmp_path / "render"
    window = DetectionWindow(index=0, start_seconds=1.0, end_seconds=2.0)

    def invoke(*, frame_count=8, **kwargs):
        return bake.render_video_window_contact_sheet(
            video_path=video, window=window, output_dir=output,
            frame_count=frame_count, **kwargs,
        )

    first = invoke()
    assert len(render_calls) == 1

    # Changes elsewhere in bake_and_rank.py no longer poison the render cache.
    fake_bake.write_text("unrelated implementation changed", encoding="utf-8")
    assert invoke() == first
    assert len(render_calls) == 1

    # Every effective render argument participates in the key.
    invoke(contact_sheet_tile_width=321)
    invoke(frame_count=9)
    assert len(render_calls) == 3

    native_frame = tmp_path / "native.jpg"
    native_frame.write_bytes(b"native v1")
    invoke(native_frame_lookup={"1.000": native_frame})
    assert len(render_calls) == 4
    native_frame.write_bytes(b"native v2")
    invoke(native_frame_lookup={"1.000": native_frame})
    assert len(render_calls) == 5

    # Source and extractor changes invalidate; corrupt cached outputs are never reused.
    video.write_bytes(b"video v2")
    invoke()
    assert len(render_calls) == 6
    extractor.write_text("extractor v2", encoding="utf-8")
    invoke()
    assert len(render_calls) == 7
    first[0].write_bytes(b"corrupt")
    invoke()
    assert len(render_calls) == 8


def test_strict_source_window_cache_identity_versions_artifact_inventory(tmp_path, monkeypatch):
    video = tmp_path / "source.mp4"
    video.write_bytes(b"source")
    plan = {"planSha256": "strict-plan"}
    window = DetectionWindow(index=0, start_seconds=1.0, end_seconds=2.0)
    identities = []

    def cached_paths(_checkpoint, key, compute, *, supporting_outputs):
        identities.append(key)
        return []

    monkeypatch.setattr(bake, "cached_paths", cached_paths, raising=False)
    # Exercise the public renderer's key construction while avoiding I/O.
    monkeypatch.setattr(
        "exercise_motion_pkg.stage_cache.cached_paths",
        cached_paths,
    )
    monkeypatch.setattr(bake, "_render_video_window_contact_sheet_uncached", lambda **_: [])
    output = tmp_path / "render"
    bake.render_video_window_contact_sheet(
        video_path=video, window=window, output_dir=output, frame_count=8,
        strict_exposure_plan=plan,
    )
    bake.render_video_window_contact_sheet(
        video_path=video, window=window, output_dir=output, frame_count=8,
        strict_exposure_plan=None,
    )
    assert identities[0] != identities[1]


def test_legacy_extract_window_frames_builds_contact_sheet(tmp_path, monkeypatch):
    from exercise_motion_pkg import segment_detection

    video = tmp_path / "source.mp4"
    video.write_bytes(b"source")
    frame = tmp_path / "frame.jpg"
    frame.write_bytes(b"frame")
    output = tmp_path / "render"
    built = {}

    monkeypatch.setattr(segment_detection, "resolve_ffmpeg_path", lambda: "ffmpeg")
    monkeypatch.setattr(
        segment_detection, "extract_window_frames_with_ffmpeg",
        lambda **_: [frame],
    )
    def build_sheets(**kwargs):
        built.update(kwargs)
        path = kwargs["output_dir"] / "contact_sheet_01.jpg"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"sheet")
        (path.parent / "contact_sheet_evidence.json").write_text("{}", encoding="utf-8")
        return [path]
    monkeypatch.setattr(segment_detection, "build_frame_contact_sheets", build_sheets)

    result = segment_detection.extract_window_frames(
        video_path=video, window=DetectionWindow(index=0, start_seconds=1.0, end_seconds=2.0),
        frames_per_window=1, max_frame_width=480, output_dir=output,
    )
    assert result == [frame]
    assert built["frame_paths"] == [frame]


def test_legacy_window_exporter_uses_supported_ffmpeg_times_and_source_clock(
    tmp_path, monkeypatch,
):
    from types import SimpleNamespace
    from exercise_motion_pkg import segment_detection

    video = tmp_path / "source.mp4"
    video.write_bytes(b"source")
    output = tmp_path / "render"
    extracted_times = []
    sheet_clock = {}

    monkeypatch.setattr(segment_detection, "resolve_ffmpeg_path", lambda: "ffmpeg")

    def run_ffmpeg(command, **_kwargs):
        extracted_times.append(float(command[command.index("-ss") + 1]))
        Path(command[-1]).write_bytes(b"decoded frame")
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(segment_detection.subprocess, "run", run_ffmpeg)

    def build_sheets(**kwargs):
        sheet_clock.update(timestamps=kwargs["timestamps"], frame_paths=kwargs["frame_paths"])
        sheet = output / "contact_sheet_01.jpg"
        sheet.write_bytes(b"sheet")
        (output / "contact_sheet_evidence.json").write_text("{}", encoding="utf-8")
        return [sheet]

    monkeypatch.setattr(segment_detection, "build_frame_contact_sheets", build_sheets)
    window = DetectionWindow(index=0, start_seconds=1.25, end_seconds=2.75)
    result = segment_detection.extract_window_frames(
        video_path=video, window=window, frames_per_window=16,
        max_frame_width=960, output_dir=output,
    )
    expected_times = segment_detection.linspace_times(1.25, 2.75, 16)
    assert len(result) == 16
    assert len(extracted_times) == 16
    assert extracted_times == pytest.approx(expected_times)
    assert sheet_clock["timestamps"] == expected_times
    assert len(sheet_clock["frame_paths"]) == 16


def test_legacy_cached_window_renderer_builds_required_sheet(tmp_path, monkeypatch):
    from exercise_motion_pkg import segment_detection

    video = tmp_path / "source.mp4"
    video.write_bytes(b"source")
    frame = tmp_path / "frame.jpg"
    frame.write_bytes(b"frame")
    monkeypatch.setattr(segment_detection, "resolve_ffmpeg_path", lambda: "ffmpeg")
    monkeypatch.setattr(
        segment_detection, "extract_window_frames_with_ffmpeg",
        lambda **_: [frame],
    )

    def build_sheets(**kwargs):
        output = kwargs["output_dir"]
        output.mkdir(parents=True, exist_ok=True)
        sheet = output / "contact_sheet_01.jpg"
        sheet.write_bytes(b"sheet")
        (output / "contact_sheet_evidence.json").write_text(
            json.dumps({"selected": []}), encoding="utf-8",
        )
        return [sheet]

    monkeypatch.setattr(segment_detection, "build_frame_contact_sheets", build_sheets)
    sheets = bake.render_video_window_contact_sheet(
        video_path=video,
        window=DetectionWindow(index=0, start_seconds=1.0, end_seconds=2.0),
        output_dir=tmp_path / "cached-render",
        frame_count=1,
    )
    assert len(sheets) == 1
    assert sheets[0].is_file()


def test_strict_cache_hit_inventory_includes_and_repairs_pngs(tmp_path, monkeypatch):
    video = tmp_path / "source.mp4"
    video.write_bytes(b"source")
    output = tmp_path / "cached-render"
    plan = {"planSha256": "strict-plan"}
    render_count = 0

    def render(**kwargs):
        nonlocal render_count
        render_count += 1
        destination = kwargs["output_dir"]
        destination.mkdir(parents=True, exist_ok=True)
        sheet = destination / "contact_sheet_01.jpg"
        sheet.write_bytes(f"sheet-{render_count}".encode())
        image = destination / "strict_extracted" / "frame_00000001.png"
        image.parent.mkdir(parents=True, exist_ok=True)
        image.write_bytes(f"image-{render_count}".encode())
        (destination / "frame_01.jpg").write_bytes(f"sample-{render_count}".encode())
        (destination / "contact_sheet_evidence.json").write_text(json.dumps({
            "selected": [{"imagePath": str(image)}],
        }), encoding="utf-8")
        return [sheet]

    monkeypatch.setattr(bake, "_render_video_window_contact_sheet_uncached", render)
    args = {
        "video_path": video,
        "window": DetectionWindow(index=0, start_seconds=1.0, end_seconds=2.0),
        "output_dir": output,
        "frame_count": 1,
        "strict_exposure_plan": plan,
    }
    bake.render_video_window_contact_sheet(**args)
    checkpoint = output / "source_render_checkpoint.json"
    identities = json.loads(checkpoint.read_text(encoding="utf-8"))["outputs"]
    assert any(identity["path"].endswith(".png") for identity in identities)

    image = output / "strict_extracted" / "frame_00000001.png"
    image.write_bytes(b"tampered")
    bake.render_video_window_contact_sheet(**args)
    assert render_count == 2
    assert image.read_bytes() == b"image-2"
