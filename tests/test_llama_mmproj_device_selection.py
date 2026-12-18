"""Regression tests for the shared vision server's --mmproj-device selection.

On single-GPU machines the previous default appended --mmproj-device CUDA1
unconditionally, and llama-server exited at startup with "invalid device",
crash-looping the shared vision server (2026-11-22 source review runs).
"""

import os

import exercise_motion_pkg.gpu_lock as gpu_lock
from exercise_motion_pkg.llama_defaults import (
    MMPROJ_DEVICE_ENV_VAR,
    resolve_llama_cpp_mmproj_device,
)


def test_single_gpu_machine_omits_the_second_gpu_default(monkeypatch) -> None:
    monkeypatch.delenv(MMPROJ_DEVICE_ENV_VAR, raising=False)
    monkeypatch.setattr(gpu_lock, "visible_gpu_count", lambda: 1)
    assert resolve_llama_cpp_mmproj_device() is None


def test_unknown_gpu_count_is_conservative(monkeypatch) -> None:
    monkeypatch.delenv(MMPROJ_DEVICE_ENV_VAR, raising=False)
    monkeypatch.setattr(gpu_lock, "visible_gpu_count", lambda: None)
    assert resolve_llama_cpp_mmproj_device() is None


def test_two_gpu_machine_uses_platform_default(monkeypatch) -> None:
    monkeypatch.delenv(MMPROJ_DEVICE_ENV_VAR, raising=False)
    monkeypatch.setattr(gpu_lock, "visible_gpu_count", lambda: 2)
    assert resolve_llama_cpp_mmproj_device() == ("CUDA1" if os.name == "nt" else "CUDA0")


def test_explicit_override_wins_even_without_a_second_gpu(monkeypatch) -> None:
    monkeypatch.setattr(gpu_lock, "visible_gpu_count", lambda: 1)
    monkeypatch.setenv(MMPROJ_DEVICE_ENV_VAR, "CUDA2")
    assert resolve_llama_cpp_mmproj_device() == "CUDA2"


def test_explicit_empty_value_disables_the_split(monkeypatch) -> None:
    monkeypatch.setattr(gpu_lock, "visible_gpu_count", lambda: 2)
    monkeypatch.setenv(MMPROJ_DEVICE_ENV_VAR, "  ")
    assert resolve_llama_cpp_mmproj_device() is None


def test_model_device_defaults_to_second_gpu_only_on_linux_two_gpu_hosts(monkeypatch) -> None:
    from exercise_motion_pkg.llama_defaults import MODEL_DEVICE_ENV_VAR, resolve_llama_cpp_model_device

    monkeypatch.delenv(MODEL_DEVICE_ENV_VAR, raising=False)
    monkeypatch.setattr(gpu_lock, "visible_gpu_count", lambda: 1)
    assert resolve_llama_cpp_model_device() is None
    monkeypatch.setattr(gpu_lock, "visible_gpu_count", lambda: 2)
    assert resolve_llama_cpp_model_device() == (None if os.name == "nt" else "CUDA1")
    monkeypatch.setenv(MODEL_DEVICE_ENV_VAR, "CUDA0")
    assert resolve_llama_cpp_model_device() == "CUDA0"
    monkeypatch.setenv(MODEL_DEVICE_ENV_VAR, "")
    assert resolve_llama_cpp_model_device() is None
