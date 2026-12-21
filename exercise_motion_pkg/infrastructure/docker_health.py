"""Bound Docker probes separately from the time allowed for reconstruction."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys


class DockerUnavailable(RuntimeError):
    """The reconstruction runtime failed, not the exercise or source."""


def docker_probe(*args: str, timeout: float = 10) -> str:
    try:
        result = subprocess.run(["docker", *args], capture_output=True, text=True,
                                errors="replace", timeout=timeout, check=False)
    except subprocess.TimeoutExpired as exc:
        raise DockerUnavailable(f"Docker {args[0]} did not respond within {timeout:g}s. "
                                "Check Docker Desktop and its Linux engine, then resume.") from exc
    except OSError as exc:
        raise DockerUnavailable(f"Cannot run Docker: {exc}. Check the Docker CLI and engine.") from exc
    if result.returncode or not result.stdout.strip():
        detail = (result.stderr or result.stdout).strip()[-600:]
        raise DockerUnavailable(f"Docker {args[0]} failed (exit {result.returncode}): {detail}. "
                                "Check the engine and configured reconstruction image, then resume.")
    return result.stdout.strip()


def require_reconstruction_engine(image: str | None = None) -> str:
    version = docker_probe("version", "--format", "{{.Server.Version}}")
    if image:
        identity = docker_probe("image", "inspect", "--format", "{{.Id}}", image)
        if not identity.startswith("sha256:"):
            raise DockerUnavailable(f"Missing Docker image identity for {image}. Check the image before resuming.")
    return version


def report_runtime_failure(stage: str, error: Exception) -> None:
    """Expose a fatal child failure to the supervisor even if a candidate catches it."""
    print(f"Fatal {stage} failure: {error}", file=sys.stderr, flush=True)
    destination = os.environ.get("EXERCISE_MOTION_RUNTIME_ERROR")
    if destination:
        path = Path(destination)
        temporary = path.with_suffix(f".{os.getpid()}.tmp")
        try:
            temporary.write_text(json.dumps({"stage": stage, "error": str(error)}), encoding="utf-8")
            temporary.replace(path)
        except OSError as exc:
            print(f"Cannot save runtime diagnostic: {exc}", file=sys.stderr, flush=True)
