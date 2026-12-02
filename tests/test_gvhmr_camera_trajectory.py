import hashlib

import joblib
import numpy as np
import pytest
from scipy.spatial.transform import Rotation

from exercise_motion_pkg.reconstruction_convert import (
    reconstruction_camera_registration, reconstruction_camera_trajectory,
)


@pytest.mark.parametrize("moving", [False, True])
def test_export_retains_camera_evidence_without_changing_fixed_registration(tmp_path, moving):
    torch = pytest.importorskip("torch")
    from exercise_motion_pkg.gvhmr_pkl_export import export_gvhmr_results_pkl

    count = 3
    world = torch.tensor([[.1, 0., 0.]] * count)
    camera = world.clone()
    if moving:
        camera[:, 1] = torch.tensor([0., .1, .2])
    translation = torch.arange(count * 3, dtype=torch.float32).reshape(count, 3)
    intrinsics = torch.eye(3).repeat(count, 1, 1)
    intrinsics[:, 0, 0] = torch.tensor([600., 601., 602.])
    source = {
        "smpl_params_global": {
            "global_orient": world, "transl": translation,
            "body_pose": torch.zeros(count, 63), "betas": torch.ones(count, 10),
        },
        "smpl_params_incam": {"global_orient": camera, "transl": translation + 1},
        "K_fullimg": intrinsics,
    }
    pt, pkl = tmp_path / "input.pt", tmp_path / "output.pkl"
    torch.save(source, pt)
    export_gvhmr_results_pkl(pt, pkl)
    payload = joblib.load(pkl)[0]
    legacy = {key: value for key, value in payload.items() if key != "camera_trajectory"}
    assert reconstruction_camera_registration(payload, payload["pose_world"], "world") == (
        reconstruction_camera_registration(legacy, payload["pose_world"], "world"))
    refs = [{"sourceFrameIndex": 660 + i, "sourceTimeSec": (660 + i) / 25} for i in range(count)]
    trajectory = reconstruction_camera_trajectory(
        payload, payload["pose_world"], "world", [0, 1, 2], refs,
        {"sourceVideoSha256": "source", "outputVideoSha256": "input"}, 90.,
    )
    assert trajectory["rawResultsSha256"] == hashlib.sha256(pt.read_bytes()).hexdigest()
    assert trajectory["sourceClockBound"]
    assert trajectory["authority"] == "uncalibrated_reconstruction_evidence"
    assert trajectory["convertedBetasSource"] == "neutral_smpl"
    assert trajectory["sourceBetas"] == source["smpl_params_global"]["betas"].tolist()
    assert trajectory["outputRotationDegrees"] == 90.
    expected = Rotation.from_rotvec(camera).as_matrix() @ Rotation.from_rotvec(world).as_matrix().transpose(0, 2, 1)
    for i, frame in enumerate(trajectory["frames"]):
        np.testing.assert_allclose(frame["rotationWorldToCamera"], expected[i])
        assert frame["translationInCamera"] == (translation + 1)[i].tolist()
        assert frame["intrinsicsFullImage"] == intrinsics[i].tolist()
        assert frame["sourceFrameIndex"] == 660 + i
        assert frame["sourceTimeSec"] == (660 + i) / 25
        assert frame["inferenceFrameIndex"] == i
    assert reconstruction_camera_trajectory(legacy, payload["pose_world"], "world", [0, 1, 2]) is None
    unbound = reconstruction_camera_trajectory(payload, payload["pose_world"], "world", [0, 1, 2])
    assert not unbound["sourceClockBound"]
    assert "sourceFrameIndex" not in unbound["frames"][0]
    with pytest.raises(ValueError, match="identity mismatch"):
        reconstruction_camera_trajectory(payload, payload["pose_world"], "world", [2, 1, 0])
    payload["camera_trajectory"]["intrinsicsFullImage"][0, 0, 0] = np.nan
    with pytest.raises(ValueError, match="intrinsicsFullImage"):
        reconstruction_camera_trajectory(payload, payload["pose_world"], "world", [0, 1, 2])
