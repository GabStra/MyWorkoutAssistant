from pathlib import Path

import pytest
from exercise_motion_pkg import docker_nvidia_passthrough as adapter
from exercise_motion_pkg.infrastructure import docker_nvidia_passthrough as nv


def test_flat_imports_preserve_selector_identity():
    assert adapter.direct_device_args is nv.direct_device_args
    assert adapter.docker_gpu_args is nv.docker_gpu_args


def test_direct_devices_selects_gpu_and_readonly_driver_libraries(tmp_path, monkeypatch):
    devices = tmp_path / "dev"
    libraries = tmp_path / "lib"
    devices.mkdir()
    libraries.mkdir()
    for node in ("nvidiactl", "nvidia-uvm", "nvidia0", "nvidia1"):
        (devices / node).touch()
    for lib in nv.DRIVER_LIBRARIES:
        (libraries / lib).touch()
    monkeypatch.setattr(nv, "DEVICE_DIR", devices)
    monkeypatch.setattr(nv, "DRIVER_LIBRARY_DIR", libraries)
    monkeypatch.setattr(nv, "_host_gpus", lambda: {"0": "GPU-first", "1": "GPU-second"})
    monkeypatch.setenv("EXERCISE_MOTION_DOCKER_NVIDIA_MODE", "devices")
    expected = []
    for node in ("nvidiactl", "nvidia-uvm", "nvidia1"):
        expected.extend(["--device", str(devices / node)])
    for lib in nv.DRIVER_LIBRARIES:
        expected.extend(["--volume", f"{libraries / lib}:/usr/local/nvidia/lib64/{lib}:ro"])
    expected.extend(["--env", "CUDA_VISIBLE_DEVICES=GPU-second"])
    assert adapter.docker_gpu_args("device=GPU-second") == expected
    assert nv.direct_device_args("device=1") == expected


@pytest.mark.parametrize("selection", ["device=99", "device=0,GPU-first"])
def test_direct_devices_rejects_unknown_or_duplicate_selector(monkeypatch, selection):
    monkeypatch.setattr(nv, "_host_gpus", lambda: {"0": "GPU-first"})
    with pytest.raises(ValueError, match="Unknown or duplicate"):
        nv.direct_device_args(selection)


def test_toolkit_is_default_and_direct_mode_is_opt_in(monkeypatch):
    monkeypatch.delenv("EXERCISE_MOTION_DOCKER_NVIDIA_MODE", raising=False)
    assert nv.docker_gpu_args("device=0") == ["--gpus", "device=0"]
    monkeypatch.setenv("EXERCISE_MOTION_DOCKER_NVIDIA_MODE", "invalid")
    with pytest.raises(ValueError, match="Unsupported"):
        nv.docker_gpu_args("all")
