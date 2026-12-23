"""Run FECO on a source video when it is installed; return a source- and pose-bound receipt.

On by default whenever ``MWA_FECO_HOME`` or ``models/feco-home.txt`` names a checkout (an empty variable
disables it). Without it the receipt says why, so missing contact stays unknown rather than negative.

One worker process keeps the model loaded across a batch until ``close``; a job it cannot do is retried
one-shot. Receipts are kept in the store shared by all runs, keyed by video, pose and model.
"""
from __future__ import annotations

import atexit
import json
import os
import queue
import subprocess
import tempfile
import threading
from pathlib import Path

from .. import resources
from ..contracts import digest
from .. import cache
from .edge import sha256_file

HOME_FILE = Path(__file__).resolve().parents[2] / "models" / "feco-home.txt"
RUNNER = Path(__file__).with_name("feco_runner.py")
CHECKPOINT = "2849ee70fb7bfbe1748080dfff92f6140ece7e78ca44451d724460e03366e84c"
SEGMENTS = "e03f73cc0b67c1a37aa2fc8426ac5996063317de32daf150b801d35e6e4d8d98"
LICENSE = "FECO CC BY-NC 4.0; checkpoints and data CC BY-NC-SA 4.0; noncommercial use only"
REPLY = "@@MWA "

_LOCKS: dict[int, threading.Lock] = {}
_WORKERS: dict[int, _Worker] = {}  # one per card


class _Worker:
    def __init__(self, python: Path, root: Path, env: dict):
        self.key = (str(python), str(root), str(RUNNER))
        self.state = tempfile.TemporaryDirectory(prefix="mwa-feco-")
        with open(Path(self.state.name) / "stderr.log", "wb") as log:
            self.process = subprocess.Popen([str(python), "-I", str(RUNNER), "--serve", self.state.name], cwd=root,
                                            env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log,
                                            text=True, errors="replace")
        self.replies: queue.Queue[str] = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        with self.process.stdout:
            for line in self.process.stdout:
                if line.startswith(REPLY):
                    self.replies.put(line[len(REPLY):])
        self.replies.put("")  # the process is gone

    def run(self, request: Path, output: Path, timeout_s: float) -> bool:
        try:
            self.process.stdin.write(json.dumps({"request": str(request), "result": str(output)}) + "\n")
            self.process.stdin.flush()
            line = self.replies.get(timeout=timeout_s)
        except (OSError, queue.Empty):
            line = ""
        if not line:
            self.process.kill()  # hung or dead; the next clip starts a new one
            return False
        return json.loads(line)["ok"]

    def close(self):
        try:
            self.process.stdin.close()  # end of input ends the worker, which frees its memory
            self.process.wait(timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            self.process.kill()
            self.process.wait()
        self.state.cleanup()


def _lock(card: int) -> threading.Lock:
    return _LOCKS.setdefault(card, threading.Lock())


def _close_worker(card: int) -> None:
    worker = _WORKERS.pop(card, None)
    if worker is not None:
        worker.close()


def close(card: int | None = None) -> None:
    """Stop the warm worker on ``card`` (all of them by default) and release its memory."""
    for index in list(_WORKERS) if card is None else [card]:
        with _lock(index):
            _close_worker(index)


atexit.register(close)


def _warm(card: int, python: Path, root: Path, env: dict, request: Path, output: Path, timeout_s: float) -> bool:
    with _lock(card):
        try:
            worker = _WORKERS.get(card)
            if worker is None or worker.process.poll() is not None \
                    or worker.key != (str(python), str(root), str(RUNNER)):
                _close_worker(card)
                worker = _WORKERS[card] = _Worker(python, root, env)
            return worker.run(request, output, timeout_s)
        except OSError:
            return False


def home() -> Path | None:
    value = os.environ.get("MWA_FECO_HOME")
    if value is None:
        value = HOME_FILE.read_text(encoding="utf-8-sig") if HOME_FILE.is_file() else ""
    return Path(value.strip()).resolve() if value.strip() else None


def _unavailable(reason: str) -> dict:
    return {"version": 1, "unavailable": reason}


def measure(video: Path, pose: dict, *, timeout_s: float = 900.0) -> dict:
    """``pose`` is the detector record. Never raises for a missing or failing runtime; the receipt says so."""
    root = home()
    if root is None:
        return _unavailable("FECO is not configured (MWA_FECO_HOME or models/feco-home.txt)")
    python = root / ("env/Scripts/python.exe" if os.name == "nt" else "env/bin/python")
    layout = root / "data/base_data/foot_data/foot_vert_segmentation.json"
    missing = [str(p) for p in (python, root / "b.ckpt", layout) if not p.is_file()]
    if missing:
        return _unavailable("FECO files missing: " + ", ".join(missing))
    if sha256_file(layout) != SEGMENTS:
        return _unavailable("FECO foot segmentation does not match the supported release")
    video_sha = sha256_file(video)
    if pose.get("sourceVideoSha256") != video_sha:
        return _unavailable("pose record belongs to another video")
    identity = {"sourceVideoSha256": video_sha, "poseSha256": digest(pose), "checkpoint": CHECKPOINT,
                "segments": SEGMENTS, "runner": sha256_file(RUNNER)}
    path = cache.entry("feco", "receipt.json", identity)
    if path.is_file():
        kept = json.loads(path.read_text())
        if kept["identity"] == identity and kept["resultSha256"] == digest(kept["result"]):
            return kept
    card = resources.current_card()
    env = {**os.environ, "HF_HUB_OFFLINE": "1", "CUDA_DEVICE_ORDER": "PCI_BUS_ID",
           "CUDA_VISIBLE_DEVICES": "" if os.environ.get("CUDA_VISIBLE_DEVICES") == "" else str(card)}
    with tempfile.TemporaryDirectory(prefix="mwa-feco-") as temp:
        request, output = Path(temp) / "request.json", Path(temp) / "result.json"
        request.write_text(json.dumps({"video": str(Path(video).resolve()), "pose": pose,
                                       "checkpoint": CHECKPOINT}))
        command = [str(python), "-I", str(RUNNER), str(request), str(output)]
        error = ""
        if not (_warm(card, python, root, env, request, output, timeout_s) and output.is_file()):
            output.unlink(missing_ok=True)
        # one-shot when the worker could not; CPU once when the GPU fails for another reason than memory
        for extra in () if output.is_file() else ({}, {"CUDA_VISIBLE_DEVICES": ""}):
            try:
                subprocess.run(command, cwd=root, env={**env, **extra}, check=True, capture_output=True,
                               timeout=timeout_s)
                break
            except (OSError, subprocess.SubprocessError) as exc:
                error = f"{type(exc).__name__}: {(getattr(exc, 'stderr', None) or b'').decode(errors='replace')[-500:]}"
                if "out of memory" in error.lower():
                    break  # the caller frees the card and retries; the CPU would take many minutes
        if not output.is_file():
            return _unavailable("FECO inference failed: " + error)
        result = json.loads(output.read_text())
        receipt = {"version": 1, "identity": identity, "license": LICENSE, "result": result,
                   "resultSha256": digest(result)}
        kept = Path(temp) / "receipt.json"
        kept.write_text(json.dumps(receipt))
        cache.copy(kept, path)
    return receipt
