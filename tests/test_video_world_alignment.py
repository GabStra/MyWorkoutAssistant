from exercise_motion_pkg.models import MotionClip, MotionFrame
from exercise_motion_pkg.video_world_alignment import assess_gvhmr_scene_depth_registration


def test_gvhmr_scene_depth_checks_clock_before_rejecting_affine_gauge(tmp_path, monkeypatch):
    clock_path = tmp_path / "clock.json"
    clock_path.write_text("{}")
    clock = {
        "sourceVideoSha256": "source",
        "outputVideoSha256": "output",
        "frames": [{"sourceFrameIndex": 44, "sourceTimeSec": 1.5}],
    }
    monkeypatch.setattr(
        "exercise_motion_pkg.infrastructure.verified_frame_clock.load_verified_source_frame_clock",
        lambda *args, **kwargs: clock,
    )
    metadata = {
        "reconstruction": {"sourceFrameClock": clock},
        "sourcePoseRegistration": {"camera": {"cameraModel": "fixed_scaled_orthographic"}},
    }

    def assess(source_index):
        clip = MotionClip(
            fps=30,
            joint_names=["pelvis"],
            frames=[MotionFrame(0.0, {"pelvis": (0, 0, 0)}, 1.5, source_index, 0)],
            metadata=metadata,
        )
        return assess_gvhmr_scene_depth_registration(
            clip, registered_clip=clip, video_path=tmp_path / "video.mp4", clock_path=clock_path,
        )

    assert assess(45)["reason"] == "reconstruction_clock_rows_mismatch"
    registered = assess(44)
    assert registered["reason"] == "affine_source_camera_has_no_metric_depth_gauge"
    assert registered["applied"] is False
    assert registered["confidenceCalibration"] == "uncalibrated"
    assert registered["reconstructionFrameCount"] == 1
