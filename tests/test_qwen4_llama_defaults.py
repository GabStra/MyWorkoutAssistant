import importlib
import os
from pathlib import Path

import exercise_motion_pkg.llama_defaults as llama_defaults


def test_qwen4_default_selected_on_linux(monkeypatch):
    if os.name == "nt":
        return
    for key in (
        "EXERCISE_MOTION_LLAMA_CPP_MODEL",
        "EXERCISE_MOTION_LLAMA_CPP_MMPROJ",
        "EXERCISE_MOTION_LLAMA_CPP_MODEL_DEVICE",
        "EXERCISE_MOTION_LLAMA_CPP_SPLIT_MODE",
        "EXERCISE_MOTION_LLAMA_CPP_TENSOR_SPLIT",
        "EXERCISE_MOTION_LLAMA_CPP_N_CPU_MOE",
        "EXERCISE_MOTION_LLAMA_CPP_OVERRIDE_TENSOR",
    ):
        monkeypatch.delenv(key, raising=False)

    mod = importlib.reload(llama_defaults)
    assert Path(mod.DEFAULT_LLAMA_CPP_MODEL).name == "Qwen4-35B-A3B-UD-IQ4_XS-00001-of-00002.gguf"
    assert Path(mod.DEFAULT_LLAMA_CPP_MMPROJ).name == "mmproj-BF16.gguf"
    assert mod.DEFAULT_LLAMA_CPP_MODEL_DEVICE == "CUDA0,CUDA1"
    assert mod.DEFAULT_LLAMA_CPP_SPLIT_MODE == "layer"
    assert mod.DEFAULT_LLAMA_CPP_TENSOR_SPLIT == "11,23"
    assert mod.DEFAULT_LLAMA_CPP_FIT_TARGET == 1024


def test_qwen4_env_overrides(monkeypatch):
    monkeypatch.setenv("EXERCISE_MOTION_LLAMA_CPP_MODEL", "/tmp/custom.gguf")
    monkeypatch.setenv("EXERCISE_MOTION_LLAMA_CPP_MMPROJ", "/tmp/custom-mmproj.gguf")
    monkeypatch.setenv("EXERCISE_MOTION_LLAMA_CPP_SPLIT_MODE", "none")
    monkeypatch.setenv("EXERCISE_MOTION_LLAMA_CPP_TENSOR_SPLIT", "10,20")
    monkeypatch.setenv("EXERCISE_MOTION_LLAMA_CPP_N_CPU_MOE", "12")
    monkeypatch.setenv("EXERCISE_MOTION_LLAMA_CPP_OVERRIDE_TENSOR", "ffn_.*_exps=CUDA1")

    mod = importlib.reload(llama_defaults)
    assert mod.DEFAULT_LLAMA_CPP_MODEL == "/tmp/custom.gguf"
    assert mod.DEFAULT_LLAMA_CPP_MMPROJ == "/tmp/custom-mmproj.gguf"
    assert mod.DEFAULT_LLAMA_CPP_SPLIT_MODE == "none"
    assert mod.DEFAULT_LLAMA_CPP_TENSOR_SPLIT == "10,20"
    assert mod.DEFAULT_LLAMA_CPP_N_CPU_MOE == "12"
    assert mod.DEFAULT_LLAMA_CPP_OVERRIDE_TENSOR == "ffn_.*_exps=CUDA1"


def test_qwen35_fallback_when_qwen4_missing(monkeypatch):
    for key in (
        "EXERCISE_MOTION_LLAMA_CPP_MODEL",
        "EXERCISE_MOTION_LLAMA_CPP_MMPROJ",
        "EXERCISE_MOTION_LLAMA_CPP_MODEL_DEVICE",
        "EXERCISE_MOTION_LLAMA_CPP_SPLIT_MODE",
        "EXERCISE_MOTION_LLAMA_CPP_TENSOR_SPLIT",
    ):
        monkeypatch.delenv(key, raising=False)

    orig_is_file = Path.is_file

    def fake_is_file(self):
        if "Qwen4-35B-A3B" in str(self):
            return False
        return orig_is_file(self)

    monkeypatch.setattr(Path, "is_file", fake_is_file)
    mod = importlib.reload(llama_defaults)
    assert Path(mod.DEFAULT_LLAMA_CPP_MODEL).name == "Qwen3.5-9B-Q6_K.gguf"
    assert mod.DEFAULT_LLAMA_CPP_SPLIT_MODE is None
    assert mod.DEFAULT_LLAMA_CPP_TENSOR_SPLIT is None
    assert mod.DEFAULT_LLAMA_CPP_FIT_TARGET == 2048
