import numpy as np
import pytest

from exercise_motion_pkg import coupled_gpu_probes as gp
from exercise_motion_pkg.coupled_trajectory_initialization import _LazyMarginPool


def test_probe_backend_mode_defaults_to_cpu_and_rejects_unknown(monkeypatch):
    monkeypatch.delenv(gp.BACKEND_ENV_VAR, raising=False)
    assert gp.probe_backend_mode() == "cpu"
    monkeypatch.setenv(gp.BACKEND_ENV_VAR, "tpu")
    with pytest.raises(ValueError):
        gp.probe_backend_mode()


class _Pool:
    failed = False

    def evaluate(self, seeds, items, verify, side_obs):
        return [np.full(len(rows), 7.) for _, _, rows in items]


class _Backend:
    mode, disabled, live, shadow = "cuda", False, True, False

    def evaluate(self, *args, **kwargs):
        self.disabled = True  # a device failure disables the backend for the solve
        return None


def test_unavailable_backend_falls_back_to_the_pool_rows():
    holder = object.__new__(_LazyMarginPool)
    holder.pool, holder.tried, holder.lease = _Pool(), True, None
    holder.gpu, holder._gpu_tried = _Backend(), True
    rows = holder.probe_rows(np.zeros(3), [(np.ones(3), np.arange(4))], 4, None, lambda: None)
    assert rows[0].tolist() == [7.] * 4
    assert holder.gpu.disabled


def test_device_sampler_rotation_kernels_match_scipy():
    torch = pytest.importorskip("torch")
    from scipy.spatial.transform import Rotation

    from exercise_motion_pkg import coupled_gpu_sampling as sampling

    rng = np.random.default_rng(3)
    axes = rng.normal(size=(64, 3))
    axes /= np.linalg.norm(axes, axis=1, keepdims=True)
    angles = np.concatenate((np.geomspace(1e-9, 1e-2, 16), rng.uniform(0., 3.14, 48)))
    rotvecs = axes * angles[:, None]
    reference = Rotation.from_rotvec(rotvecs)
    quaternion = sampling._rot_to_quat(torch, torch.as_tensor(rotvecs))
    assert np.allclose(quaternion.numpy(), reference.as_quat(), atol=1e-14) or np.allclose(
        quaternion.numpy(), -reference.as_quat(), atol=1e-14)
    assert np.allclose(sampling._quat_to_rotvec(torch, quaternion).numpy(), reference.as_rotvec(), atol=1e-12)
    assert np.allclose(sampling._quat_to_matrix(torch, quaternion).numpy(), reference.as_matrix(), atol=1e-14)
    back = sampling._matrix_to_quat(torch, torch.as_tensor(reference.as_matrix()))
    assert np.allclose(sampling._quat_to_matrix(torch, back).numpy(), reference.as_matrix(), atol=1e-14)
