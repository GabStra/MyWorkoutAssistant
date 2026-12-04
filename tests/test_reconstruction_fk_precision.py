"""Independent outgoing-offset FK control for reconstruction conversion."""
from pathlib import Path

import numpy as np
import pytest
from scipy.spatial.transform import Rotation

from exercise_motion_pkg.reconstruction_convert import convert_reconstruction_results_to_motion_clip
from exercise_motion_pkg.smpl_joint_names import SMPL_JOINT_NAMES, SMPL_JOINT_PARENTS


def test_conversion_preserves_constant_bones_at_strict_playback_precision(tmp_path):
    pytest.importorskip("torch")
    pytest.importorskip("smplx")
    joblib = pytest.importorskip("joblib")
    root = Path(__file__).resolve().parents[1] / "third_party/GVHMR/inputs/checkpoints/body_models"
    if not (root / "smpl/SMPL_NEUTRAL.pkl").is_file():
        pytest.skip("licensed SMPL model is not installed")
    rng = np.random.default_rng(42)
    pose = rng.normal(0, .3, (5, 72)).astype(np.float32)
    pose[0] = 0
    trans = rng.normal(0, 2, (5, 3)).astype(np.float32)
    trans[0] = 0
    source = tmp_path / "source.pkl"
    joblib.dump({0: {"pose_world": pose, "trans_world": trans,
                    "betas": np.zeros((1, 10), dtype=np.float32),
                    "frame_ids": np.arange(5)}}, source)
    clip = convert_reconstruction_results_to_motion_clip(
        reconstruction_results_pkl=source, body_model_root=root)
    points = np.asarray([[f.joints[n] for n in SMPL_JOINT_NAMES] for f in clip.frames])
    # Independent parent-owned offsets, measured in an identity-pose control.
    rest = points[0]
    local = Rotation.from_rotvec(pose.astype(float).reshape(-1, 3)).as_matrix().reshape(5, 24, 3, 3)
    world = np.empty_like(local)
    expected = np.empty_like(points)
    for joint, parent in enumerate(SMPL_JOINT_PARENTS):
        if parent < 0:
            world[:, joint] = local[:, joint]
            expected[:, joint] = rest[joint] + trans
        else:
            world[:, joint] = world[:, parent] @ local[:, joint]
            expected[:, joint] = expected[:, parent] + np.einsum(
                "fij,j->fi", world[:, parent], rest[joint] - rest[parent])
    assert np.max(np.abs(points - expected)) < 1e-7
    assert clip.metadata["reconstruction"]["frameIds"] == list(range(5))
