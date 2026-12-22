"""Reconstruct stage: pure conversion, alignment, ground, spine fusion, identity. No models are run."""
import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pytest

from exercise_motion_v2.contracts import PoseTrack
from exercise_motion_v2.reconstruct import (SMPL_JOINTS, fit_plane, fit_rigid, fuse_spine, ground_metadata,
                                            level_to_floor, reconstruction_key, to_track)
from exercise_motion_v2.reconstruct.convert import raw_document

RAW = Path(__file__).resolve().parents[1] / "fixtures/motion_v2/pair/dumbbell-lateral-raise-001-c-54btu2cic-window-02-10983-20983/raw/motion.raw.json"


def _joints():
    doc = json.loads(RAW.read_text())
    return doc, np.array([[f["joints"][n] for n in SMPL_JOINTS] for f in doc["frames"]])


def test_to_track_and_raw_document_roundtrip():
    doc, joints = _joints()
    ids = [f["inferenceFrameIndex"] for f in doc["frames"]]
    track, clock = to_track(joints, ids, 30.0)
    out = raw_document(track, clock, 30.0, {"extractor": "GVHMR"})
    assert np.allclose([[f["joints"][n] for n in SMPL_JOINTS] for f in out["frames"]], joints)
    assert [f["inferenceFrameIndex"] for f in out["frames"]] == ids
    assert set(out) >= {"schemaVersion", "fps", "jointNames", "frames", "source", "metadata"}
    assert out["source"]["coordinateSpace"] == "world"


def test_to_track_rejects_bad_input_and_rotates_about_z():
    _, joints = _joints()
    with pytest.raises(ValueError):
        to_track(joints[:, :5], range(len(joints)), 30.0)
    rotated, _ = to_track(joints, range(len(joints)), 30.0, rotation_deg=90.0)
    assert np.allclose(rotated.joints[..., 2], joints[..., 2])
    assert np.allclose(rotated.joints[..., 0], -joints[..., 1]) and np.allclose(rotated.joints[..., 1], joints[..., 0])


def test_level_to_floor_recovers_a_tilted_floor():
    rng = np.random.default_rng(0)
    floor = np.c_[rng.uniform(-1, 1, (200, 2)), np.zeros(200)][:, [0, 2, 1]]  # y = 0 plane
    tilt = np.array([[1, 0, 0], [0, np.cos(.3), -np.sin(.3)], [0, np.sin(.3), np.cos(.3)]])
    body = np.array([[0.0, 1.0, 0.0]]) @ tilt.T + [0, 0.2, 0]
    pts = floor @ tilt.T + [0, 0.2, 0]
    n, off = fit_plane(pts)
    names = ("a",)
    track = PoseTrack(np.array([0.0]), body[None], names, np.ones((1, 1)))
    out = level_to_floor(track, n, off)
    assert out.joints[0, 0, 1] == pytest.approx(1.0, abs=1e-6)
    assert np.allclose(level_to_floor(PoseTrack(np.array([0.0]), pts[None], ("p",) * 200, np.ones((1, 200))),
                                      n, off).joints[0, :, 1], 0, atol=1e-9)


def test_fit_rigid_recovers_transform():
    rng = np.random.default_rng(1)
    src = rng.normal(size=(30, 3))
    q, _ = np.linalg.qr(rng.normal(size=(3, 3)))
    q *= np.sign(np.linalg.det(q))
    r, t = fit_rigid(src, src @ q.T + [1, 2, 3])
    assert np.allclose(r, q) and np.allclose(t, [1, 2, 3])


def test_ground_metadata_format_on_retained_clip():
    _, joints = _joints()
    track, _ = to_track(joints, range(len(joints)), 30.0)
    doc = ground_metadata(track)
    assert {"motionGroundPlane", "motionGroundOrigin", "renderSource", "unidepth", "notes"} <= set(doc)
    assert doc["renderSource"] == "motion_bounds_only" and "renderGroundPlane" not in doc
    seen = {"left_ankle": np.ones(len(joints), bool)}
    observed = ground_metadata(PoseTrack(track.times_s, track.joints, track.joint_names, track.confidence, seen))
    assert observed["renderSource"] == "motion_contact_authoritative" and "renderGroundPlane" in observed
    assert abs(doc["motionGroundPlane"]["offset"]) < 0.3


def test_spine_fusion_is_identity_when_curves_agree():
    _, joints = _joints()
    track, _ = to_track(joints, range(len(joints)), 30.0)
    i = [SMPL_JOINTS.index(n) for n in ("pelvis", "spine2", "neck")]
    curve = np.stack([joints[:, i[0]], joints[:, i[0]], joints[:, i[1]], joints[:, i[1]], joints[:, i[1]],
                      joints[:, i[2]], joints[:, i[2]], joints[:, i[2]], joints[:, i[2]]], axis=1)
    assert np.allclose(fuse_spine(track, curve).joints, joints)


@dataclass
class _B:
    name: str = "gvhmr"
    export_version: str = "1"
    d: tuple = (("image", "a"),)

    def deps(self):
        return dict(self.d)


def test_reconstruction_identity_changes_with_every_input():
    base = reconstruction_key("v", 0.0, _B())
    assert base == reconstruction_key("v", 0.0, _B())
    for other in (reconstruction_key("w", 0.0, _B()), reconstruction_key("v", 90.0, _B()),
                  reconstruction_key("v", 0.0, _B(name="x")), reconstruction_key("v", 0.0, _B(export_version="2")),
                  reconstruction_key("v", 0.0, _B(d=(("image", "b"),)))):
        assert other != base


def test_parent_clock_allows_repeated_exposures_but_rejects_reordering():
    _, joints = _joints()
    frames = [{"sourceFrameIndex": i, "sourceTimeSec": i / 30} for i in (8, 8, 9)]
    _, clock = to_track(joints[:3], [0, 1, 2], 30., clock_frames=frames)
    assert clock.frame_index.tolist() == [8, 8, 9]
    for ids in ([-1, 0, 1], [1, 0, 2], [0, 1, 3]):
        with pytest.raises(ValueError):
            to_track(joints[:3], ids, 30., clock_frames=frames)
    frames[1]["sourceTimeSec"] += 0.001
    with pytest.raises(ValueError, match="inconsistent parent"):
        to_track(joints[:3], [0, 1, 2], 30., clock_frames=frames)


def test_paired_roots_use_fixed_camera_and_preserve_projection_after_world_rotation():
    from scipy.spatial.transform import Rotation
    from exercise_motion_v2.reconstruct.convert import camera_registration, rotate_z

    world = Rotation.from_euler("x", [[-30], [20], [40]], degrees=True)
    view = Rotation.from_euler("y", 35, degrees=True)
    payload = {"pose_world": world.as_rotvec(), "camera_global_orient": (view * world).as_rotvec()}
    registration = camera_registration(payload, 90)
    points = np.eye(3)
    projected = rotate_z(points, 90) @ np.asarray(registration["rotationWorldToCamera"]).T
    np.testing.assert_allclose(projected, view.apply(points), atol=1e-14)
    assert registration["p95AngularResidualDegrees"] < 1e-12
    assert camera_registration({}) is None
    with pytest.raises(ValueError, match="paired"):
        camera_registration({**payload, "camera_global_orient": world.as_rotvec()[:2]})


def _clock(video, indices):
    return {"sourceVideoSha256": "a" * 64, "outputVideoSha256": video,
            "frames": [{"outputFrameIndex": i, "sourceFrameIndex": k, "sourceTimeSec": k / 30}
                       for i, k in enumerate(indices)]}


def test_reconstruction_preserves_camera_and_parent_exposures_before_and_after_crop(tmp_path, monkeypatch):
    import joblib
    from exercise_motion_v2.reconstruct import edge

    video = tmp_path / "input.mp4"
    video.write_bytes(b"model input")
    source = _clock(edge.sha256_file(video), [8, 9, 10, 10, 11, 12])
    selection = _clock("c" * 64, [9, 10, 11])
    payload = {"pose_world": np.zeros((6, 72)), "camera_global_orient": np.zeros((6, 3))}
    payload["camera_global_orient"][0, 0] = .3  # Context affects registration even after trimming.
    pkl = tmp_path / "model.pkl"
    joblib.dump({0: payload}, pkl)
    backend = _B()
    backend.infer = lambda *_: pkl
    _, joints = _joints()
    monkeypatch.setattr(edge, "smpl_world_joints", lambda *_: joints[:6])
    result = edge.reconstruct(video, backend, tmp_path, body_model_root=tmp_path,
                              source_frame_clock=source, selected_clock=selection)
    doc = json.loads(result.raw_path.read_text())
    metadata = doc["metadata"]["reconstruction"]
    assert metadata["sourceFrameClock"] == {"sourceVideoSha256": "a" * 64,
                                             "outputVideoSha256": edge.sha256_file(video),
                                             "selectedVideoSha256": "c" * 64}
    assert metadata["cameraRegistration"]["p95AngularResidualDegrees"] > 0
    assert [f["inferenceFrameIndex"] for f in doc["frames"]] == [1, 2, 3, 4]
    assert [f["sourceFrameIndex"] for f in doc["frames"]] == [9, 10, 10, 11]
    assert doc["frames"][0]["timeSec"] == 0
    assert doc["frames"][0]["sourceTimeSec"] == 9 / 30
    np.testing.assert_array_equal(result.track.joints, joints[1:5])


def test_external_clock_rejects_foreign_video_missing_exposure_and_wrong_time():
    from exercise_motion_v2.reconstruct.convert import clock_for_ids, clock_identity, selected_slice

    source = _clock("b" * 64, [8, 9, 10, 10, 11, 12])
    selection = _clock("c" * 64, [9, 10, 11])
    with pytest.raises(ValueError, match="inference clock"):
        clock_identity("f" * 64, 30., source, selection)
    with pytest.raises(ValueError, match="selected clock"):
        clock_identity("b" * 64, 30., source, dict(selection, sourceVideoSha256="f" * 64))
    clock = clock_for_ids(np.arange(6), 30., source["frames"])
    with pytest.raises(ValueError, match="cover selected"):
        selected_slice(clock, _clock("c" * 64, [9, 11]))
    selection["frames"][1]["sourceTimeSec"] += 1e-4
    with pytest.raises(ValueError, match="cover selected"):
        selected_slice(clock, selection)
