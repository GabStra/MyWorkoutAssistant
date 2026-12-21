"""Bind dense FECO evidence to the exact source, pose, model and runner."""
import hashlib
import json
import logging
from pathlib import Path
import subprocess
import tempfile

from ..infrastructure.feco_runtime import (
    CHECKPOINT, REGION_SIZES, RUNNER, SEGMENTS, _run_dense_inference, configured_home,
)


def _digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, allow_nan=False).encode()).hexdigest()


def _validate(result, count):
    if result["regionSizes"] != REGION_SIZES or result["threshold"] != .5:
        raise ValueError("Unexpected FECO contact layout")
    for side in ("left", "right"):
        rows = result["feet"][side]
        if len(rows) != count:
            raise ValueError("Incomplete FECO source clock")
        for row in rows:
            if row is None:
                continue
            if len(bytes.fromhex(row["mask"])) != 34 or not all(
                type(row[k]) is int and 0 <= row[k] <= n for k,n in result["regionSizes"].items()
            ):
                raise ValueError("Malformed FECO region evidence")


def dense_review_evidence(video, pose, digest, steps):
    home = configured_home()
    if not home:
        return None
    if pose.get("sourceVideoSha256") != digest or pose.get("coordinateSpace") != "normalized_image_xy":
        steps.append("feco_unbound_pose")
        return None
    root = Path(home).resolve()
    cache = root / "review-cache"
    try:
        identity = {"sourceVideoSha256": digest, "pose": _digest(pose), "checkpoint": CHECKPOINT,
                    "segments": SEGMENTS, "runner": hashlib.sha256(RUNNER.read_bytes()).hexdigest()}
    except (OSError, ValueError, TypeError):
        steps.append("feco_unavailable")
        return None
    path = cache / (_digest(identity) + ".json")
    count = len(pose["frames"])
    errors = (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError)
    if path.exists():
        try:
            receipt = json.loads(path.read_text())
            if receipt["identity"] == identity and receipt["sha256"] == _digest(receipt["result"]):
                _validate(receipt["result"], count)
                steps.append("feco_dense_cache_hit")
                return receipt["result"]
        except errors:
            logging.warning("Invalid FECO receipt: %s", path)
    try:
        cache.mkdir(exist_ok=True)
        layout = root / "data/base_data/foot_data/foot_vert_segmentation.json"
        if hashlib.sha256(layout.read_bytes()).hexdigest() != SEGMENTS:
            raise ValueError("FECO segmentation mismatch")
        with tempfile.TemporaryDirectory(dir=cache) as temp:
            result, output = _run_dense_inference(root, temp, video, pose)
            _validate(result, count)
            output.write_text(json.dumps({"identity": identity, "sha256": _digest(result),
                                          "result": result}))
            output.replace(path)
        steps.append("feco_dense_inference")
        return result
    except errors as exc:
        logging.warning("FECO unavailable; retaining baseline visual checks: %s", exc)
        steps.append("feco_unavailable")
        return None
