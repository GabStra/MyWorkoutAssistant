import numpy as np

from exercise_motion_v2.reconstruct import depth


def floor_points(pitch_deg):
    """A floor 1.5 m below a camera pitched down by ``pitch_deg`` (OpenCV axes)."""
    u, v = np.meshgrid(np.linspace(-1, 1, 192), np.linspace(1, 5, 144)[::-1])
    points = np.stack([u, np.full_like(u, 1.5), v], axis=-1)
    a = np.radians(pitch_deg)
    return points @ np.array([[1, 0, 0], [0, np.cos(a), -np.sin(a)], [0, np.sin(a), np.cos(a)]]).T


def test_floor_is_recorded_only_when_it_agrees_with_gravity(tmp_path, monkeypatch):
    monkeypatch.setenv("MWA_MOTION_CACHE", str(tmp_path))
    monkeypatch.setattr(depth, "unavailable", lambda: None)
    monkeypatch.setattr(depth, "_frames", lambda video: ([None], [0.5]))
    calls = []
    monkeypatch.setattr(depth, "predict_points", lambda images: calls.append(1) or [floor_points(0)])
    level = {"rotationWorldToCamera": [[1, 0, 0], [0, -1, 0], [0, 0, -1]]}
    alignment, record = depth.floor_evidence(tmp_path, "a" * 64, level)
    assert record["applied"] and record["tiltFromGravityDegrees"] < 1
    assert abs(abs(alignment["cameraGroundPlane"]["offset"]) - 1.5) < 0.01
    steep = {"rotationWorldToCamera": [[1, 0, 0], [0, -0.8, 0.6], [0, -0.6, -0.8]]}
    alignment, record = depth.floor_evidence(tmp_path, "a" * 64, steep)
    assert alignment is None and record["reason"] == "camera_floor_disagrees_with_gravity"
    assert len(calls) == 1  # the measurement is cached by video content

    monkeypatch.setattr(depth, "unavailable", lambda: "unidepth_runtime_unavailable")
    assert depth.floor_evidence(tmp_path, "b" * 64, level)[1]["reason"] == "unidepth_runtime_unavailable"
