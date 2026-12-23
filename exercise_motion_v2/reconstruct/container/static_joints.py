"""Carry GVHMR's stationary-joint predictions into the reconstruction pkl, which the export script drops.

Runs inside the GVHMR image (``python /serve/static_joints.py RESULTS PKL``); ``document`` is pure numpy
and also read on the host. The label means "this joint is not moving", not "this joint is on the floor".
"""
from __future__ import annotations

import sys

import numpy as np

# Joint order of ``static_conf_logits``: GVHMR ``model/gvhmr/utils/postprocess.py`` joint_ids [7,10,8,11,20,21].
NAMES = ("left_ankle", "left_foot", "right_ankle", "right_foot", "left_wrist", "right_wrist")
KEY = "static_joint_confidence"


def attach(results_pt, pkl) -> None:
    import joblib
    import torch
    logits = torch.load(results_pt, map_location="cpu")["net_outputs"]["static_conf_logits"]
    payload = joblib.load(pkl)
    for person in payload.values():
        frames = len(person["pose_world"])
        if tuple(logits.shape) != (1, frames, len(NAMES)):
            raise ValueError(f"static_conf_logits {tuple(logits.shape)} does not match {frames} frames")
        person[KEY] = torch.sigmoid(logits[0].float()).numpy()
    joblib.dump(payload, pkl)


def attached(pkl) -> bool:
    """Whether a retained result already carries the predictions; an export without them is recomputed."""
    import joblib
    people = joblib.load(pkl).values()
    return bool(people) and all(KEY in person for person in people)


def document(payload: dict, cut: slice = slice(None)) -> dict | None:
    """``motion.raw.json`` record aligned to the retained frames; None for older reconstructions."""
    if KEY not in payload:
        return None
    values = np.asarray(payload[KEY], float)
    if values.shape != (len(payload["pose_world"]), len(NAMES)) or not ((values >= 0) & (values <= 1)).all():
        raise ValueError("invalid stationary-joint predictions")
    return {"jointNames": list(NAMES), "probability": np.round(values[cut], 4).tolist()}


if __name__ == "__main__":
    attach(*sys.argv[1:])
