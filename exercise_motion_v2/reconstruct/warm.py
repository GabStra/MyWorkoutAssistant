"""Warm GVHMR backend: persistent containers keep the models loaded between clips, one job per GPU at a time.

Use instead of ``edge.GvhmrDocker`` for batches. ``devices`` lists one docker ``--gpus`` value per worker,
for example ``("device=0", "device=1")``; ``infer`` is thread-safe and hands each call a free worker.
"""
from __future__ import annotations

import atexit
import json
import os
import queue
import shutil
import subprocess
import threading
import uuid
from pathlib import Path

from .. import resources
from .container import static_joints
from .edge import GvhmrDocker, sha256_file

CONTAINER_DIR = Path(__file__).with_name("container")
REPLY = "@@MWA "


class _Worker:
    def __init__(self, config: GvhmrDocker, device: str, state: Path):
        self.state, self.name = state, f"mwa-gvhmr-{uuid.uuid4().hex[:12]}"
        state.mkdir(parents=True, exist_ok=True)
        user = ["--user", f"{os.getuid()}:{os.getgid()}", "--tmpfs", "/tmp:rw,nosuid,nodev,size=2g",
                "--env", "HOME=/tmp"] if os.name != "nt" else []
        cmd = ["docker", "run", "--rm", "-i", "--name", self.name, *user, "--gpus", device,
               "--shm-size", config.shm_size, "-v", f"{state.resolve()}:/state",
               "-v", f"{Path(config.bridge_dir).resolve()}:/mwa:ro", "-v", f"{CONTAINER_DIR}:/serve:ro",
               "-w", "/opt/gvhmr", config.image, "python", "/serve/serve.py"]
        self.log = open(state / f"{self.name}.log", "w", encoding="utf-8")
        self.process = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.log, text=True)
        self.replies: queue.Queue[str] = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for line in self.process.stdout:
            if line.startswith(REPLY):
                self.replies.put(line[len(REPLY):])
        self.replies.put("")  # end of stream: the container is gone

    def run(self, job: dict, timeout_s: float) -> None:
        self.process.stdin.write(json.dumps(job) + "\n")
        self.process.stdin.flush()
        try:
            line = self.replies.get(timeout=timeout_s)
        except queue.Empty:
            self.close(kill=True)
            raise TimeoutError(f"GVHMR worker exceeded {timeout_s:.0f}s; see {self.log.name}") from None
        if not line:
            cause = " (CUDA out of memory)" if "out of memory" in self._log_tail() else ""
            raise RuntimeError(f"GVHMR worker exited{cause}; see {self.log.name}")
        reply = json.loads(line)
        if not reply["ok"]:
            raise RuntimeError(f"GVHMR job failed: {reply['error']}")

    def _log_tail(self) -> str:
        try:
            return Path(self.log.name).read_bytes()[-4000:].decode(errors="replace").lower()
        except OSError:
            return ""

    def alive(self) -> bool:
        return self.process.poll() is None

    def close(self, kill: bool = False):
        if self.alive():
            if kill:
                subprocess.run(["docker", "kill", self.name], capture_output=True, check=False)
            else:
                self.process.stdin.close()
            try:
                self.process.wait(timeout=30)
            except subprocess.TimeoutExpired:
                subprocess.run(["docker", "kill", self.name], capture_output=True, check=False)
        self.log.close()


class WarmGvhmr:
    """Same ``Backend`` interface and result file as ``GvhmrDocker``, with its own cache identity."""
    name, export_version = "gvhmr", "1"

    def __init__(self, config: GvhmrDocker, state_dir: Path, devices: tuple[str, ...] = ("all",),
                 job_timeout_s: float = 1800.0):
        self.config, self.state_dir, self.timeout_s = config, Path(state_dir), job_timeout_s
        self._free: queue.Queue = queue.Queue()
        for device in devices:
            self._free.put((device, None))  # containers start on first use
        self._workers: list[_Worker] = []
        atexit.register(self.close)
        resources.on_release("gvhmr", self.close)  # a released worker restarts on its next clip

    def deps(self) -> dict[str, str]:
        return {**self.config.deps(), "worker": sha256_file(CONTAINER_DIR / "serve.py")}

    def infer(self, video: Path, out_dir: Path) -> Path:
        pkl = out_dir / video.stem / "reconstruction_output.pkl"
        if pkl.exists() and static_joints.attached(pkl):
            return pkl
        device, worker = self._free.get()

        def reconstruct_clip():
            nonlocal worker
            if worker is None or not worker.alive():
                worker = _Worker(self.config, device, self.state_dir / uuid.uuid4().hex[:8])
                self._workers.append(worker)
            job = uuid.uuid4().hex
            folder = worker.state / job
            folder.mkdir()
            try:
                shutil.copyfile(video, folder / video.name)
                worker.run({"video": f"{job}/{video.name}", "out": f"{job}/out",
                            "static": self.config.static_camera}, self.timeout_s)
                pkl.parent.mkdir(parents=True, exist_ok=True)
                partial = pkl.with_suffix(".part")
                shutil.copyfile(folder / "out" / "reconstruction_output.pkl", partial)
                partial.replace(pkl)
            finally:
                shutil.rmtree(folder, ignore_errors=True)

        try:
            loaded = worker is not None and worker.alive()
            resources.run_on_card("gvhmr", reconstruct_clip,
                                  resources.GVHMR_JOB_MIB if loaded else resources.GVHMR_LOAD_MIB)
        finally:
            self._free.put((device, worker))
        return pkl

    def close(self):
        for worker in self._workers:
            worker.close()
        self._workers.clear()
