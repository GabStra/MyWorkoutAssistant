from pathlib import Path

import pytest
from exercise_motion_pkg import docker_nvidia_passthrough as nv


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
    options = nv.direct_device_args("device=GPU-second")
    assert str(devices / "nvidia1") in options
    assert str(devices / "nvidia0") not in options
    assert "CUDA_VISIBLE_DEVICES=GPU-second" in options
    assert all(f"{libraries / lib}:/usr/local/nvidia/lib64/{lib}:ro" in options for lib in nv.DRIVER_LIBRARIES)


def test_direct_devices_rejects_unknown_selector(monkeypatch):
    monkeypatch.setattr(nv, "_host_gpus", lambda: {"0": "GPU-first"})
    with pytest.raises(ValueError, match="Unknown or duplicate"):
        nv.direct_device_args("device=99")


def test_toolkit_is_default_and_direct_mode_is_opt_in(monkeypatch):
    monkeypatch.delenv("EXERCISE_MOTION_DOCKER_NVIDIA_MODE", raising=False)
    assert nv.docker_gpu_args("device=0") == ["--gpus", "device=0"]
    monkeypatch.setenv("EXERCISE_MOTION_DOCKER_NVIDIA_MODE", "invalid")
    with pytest.raises(ValueError, match="Unsupported"):
        nv.docker_gpu_args("all")
