"""ViTPose-H keypoints for the 2D detector: YOLO finds the people, ViTPose places their joints.

The model and its checkpoint are the GVHMR image's own, served by a warm container per card.
"""
from __future__ import annotations

import atexit
import functools
import hashlib
import shutil
import subprocess
import uuid
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from .. import cache, resources
from .edge import GvhmrDocker
from .warm import CONTAINER_DIR, _Worker

MODEL = "vitpose-h-multi-coco"
BOX_MODEL = "yolo26x-pose.pt"  # person boxes only
CHECKPOINT = "/opt/gvhmr/inputs/checkpoints/vitpose/vitpose-h-multi-coco.pth"
# Free memory wanted before a job (MiB), with and without the model to load.
LOAD_MIB, JOB_MIB = 6000, 3500
JOB_TIMEOUT_S = 600.0
_CONFIG = GvhmrDocker(CONTAINER_DIR)  # the worker reads nothing from the bridge mount
_WORKERS: dict[int, _Worker] = {}  # by card; the card lock guards each


def box_model(model: str) -> str:
    """The YOLO weights to run for ``model``."""
    return BOX_MODEL if model == MODEL else model


@functools.lru_cache(maxsize=1)
def provenance() -> dict[str, str]:
    """What, besides its name, identifies a ViTPose detection."""
    image = subprocess.run(["docker", "image", "inspect", "--format={{.Id}}", _CONFIG.image],
                           capture_output=True, text=True, timeout=15, check=True).stdout.strip()
    kept = cache.entry("model-sha", "checkpoint.sha256", image, CHECKPOINT)  # hashing 2.5 GB takes a while
    if not kept.exists():
        out = subprocess.run(["docker", "run", "--rm", "--entrypoint", "sha256sum", image, CHECKPOINT],
                             capture_output=True, text=True, timeout=600, check=True).stdout
        kept.parent.mkdir(parents=True, exist_ok=True)
        partial = kept.with_name(f"{uuid.uuid4().hex}.part")
        partial.write_text(out.split()[0], encoding="utf-8")
        partial.replace(kept)
    from ultralytics.utils.downloads import attempt_download_asset  # finds, or fetches, what YOLO(BOX_MODEL) loads
    with Path(attempt_download_asset(BOX_MODEL)).open("rb") as weights:
        box_sha = hashlib.file_digest(weights, "sha256").hexdigest()
    return {"detectorCheckpointSha256": kept.read_text().strip(), "detectorImage": image,
            "boxModel": BOX_MODEL, "boxModelSha256": box_sha}


def _release(card: int) -> None:
    worker = _WORKERS.pop(card, None)
    if worker is not None:
        worker.close()


def _close() -> None:
    for card in list(_WORKERS):
        _release(card)


# the box model's owner: making room for either pass must not unload the other
resources.on_release("detector", _release, "vitpose")
atexit.register(_close)


def _infer(frames: np.ndarray, boxes: np.ndarray) -> np.ndarray:
    """(len(boxes), 17, 3) pixel keypoints and scores; ``boxes`` rows are (frame index, x1, y1, x2, y2)."""
    def alive(card):
        return card in _WORKERS and _WORKERS[card].alive()

    def job():
        card = resources.current_card()
        if not alive(card):
            _release(card)
            _WORKERS[card] = _Worker(_CONFIG, f"device={card}", cache.root() / "vitpose-worker" / uuid.uuid4().hex[:8],
                                     script="vitpose_serve.py")
        worker = _WORKERS[card]
        folder = worker.state / uuid.uuid4().hex
        folder.mkdir()
        try:
            np.save(folder / "frames.npy", frames)
            np.save(folder / "boxes.npy", boxes)
            worker.run({"dir": folder.name}, JOB_TIMEOUT_S)
            return np.load(folder / "keypoints.npy")
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    # the "detector" stage, so the same card placement applies
    return resources.run_on_card("detector", job, lambda card: JOB_MIB if alive(card) else LOAD_MIB)


def with_keypoints(images: list, results: list) -> list:
    """``results`` of the box model with every person's keypoints replaced by ViTPose's."""
    import torch
    people = [result.boxes.xyxy.cpu().numpy() if len(result.boxes) else np.empty((0, 4)) for result in results]
    boxes = np.array([(i, *box) for i, found in enumerate(people) for box in found], dtype=np.float32)
    keypoints = _infer(np.stack(images), boxes) if len(boxes) else np.empty((0, 17, 3))
    if len(keypoints) != len(boxes):
        raise ValueError("ViTPose returned a different number of people than it was given")
    out, start = [], 0
    for result, found in zip(results, people):
        own, start = keypoints[start:start + len(found)], start + len(found)
        data = SimpleNamespace(data=torch.from_numpy(own)) if len(found) else None
        out.append(SimpleNamespace(boxes=result.boxes, keypoints=data))
    return out
