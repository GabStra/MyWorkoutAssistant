"""Opt-in per-container NVIDIA device mounts for Linux hosts without the toolkit.

This never edits Docker's daemon configuration, image, or any other container.
Only explicitly selected physical GPUs and the host driver libraries are mounted.
"""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys

DRIVER_LIBRARY_DIR = Path("/usr/lib/x86_64-linux-gnu")
DEVICE_DIR = Path("/dev")
DRIVER_LIBRARIES = (
    "libcuda.so.1",
    "libnvidia-ml.so.1",
    "libnvidia-ptxjitcompiler.so.1",
    "libnvidia-nvvm.so.4",
)


def _host_gpus() -> dict[str, str]:
    result = subprocess.run(
        ["nvidia-smi", "--query-gpu=index,uuid", "--format=csv,noheader,nounits"],
        capture_output=True, text=True, timeout=5, check=True,
    )
    gpus = {}
    for line in result.stdout.splitlines():
        index, uuid = (part.strip() for part in line.split(",", 1))
        if not index.isdecimal() or not uuid.startswith("GPU-"):
            raise RuntimeError(f"Invalid NVIDIA device record: {line!r}")
        gpus[index] = uuid
    if not gpus:
        raise RuntimeError("No NVIDIA GPUs found by nvidia-smi")
    return gpus


def direct_device_args(selection: str) -> list[str]:
    """Return Docker options using host devices; fail closed for unknown selectors."""
    if sys.platform != "linux":
        raise RuntimeError("Direct NVIDIA device mounts require Linux")
    gpus = _host_gpus()
    requested = selection.strip().strip('"')
    if requested.lower() == "all":
        selected = list(gpus)
    else:
        name, sep, values = requested.partition("=")
        if not sep or name.lower() != "device" or not values:
            raise ValueError(f"Unsupported direct NVIDIA device selection: {selection!r}")
        selected = []
        for item in values.split(","):
            item = item.strip()
            index = next((idx for idx, uuid in gpus.items() if item in (idx, uuid)), None)
            if index is None or index in selected:
                raise ValueError(f"Unknown or duplicate NVIDIA GPU: {item!r}")
            selected.append(index)
    args = []
    for node in ["nvidiactl", "nvidia-uvm", *(f"nvidia{idx}" for idx in selected)]:
        path = DEVICE_DIR / node
        if not path.exists():
            raise FileNotFoundError(f"NVIDIA device node unavailable: {path}")
        args.extend(["--device", str(path)])
    for library in DRIVER_LIBRARIES:
        source = (DRIVER_LIBRARY_DIR / library).resolve(strict=True)
        args.extend(["--volume", f"{source}:/usr/local/nvidia/lib64/{library}:ro"])
    args.extend(["--env", f"CUDA_VISIBLE_DEVICES={','.join(gpus[idx] for idx in selected)}"])
    return args


def docker_gpu_args(selection: str) -> list[str]:
    mode = os.environ.get("EXERCISE_MOTION_DOCKER_NVIDIA_MODE", "toolkit").strip().lower()
    if mode == "toolkit":
        return ["--gpus", selection]
    if mode == "devices":
        return direct_device_args(selection)
    raise ValueError(f"Unsupported EXERCISE_MOTION_DOCKER_NVIDIA_MODE: {mode!r}")
