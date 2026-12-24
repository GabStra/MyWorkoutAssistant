"""The reconstruction's 2D person detector, for stages that only need to look at frames."""
from __future__ import annotations


def vitpose_people(images: list) -> list[list]:
    """YOLO person boxes with ViTPose-H joints, per BGR image a list of (17, 3) arrays, on whichever card
    ``resources`` gives the detector."""
    from .reconstruct import observe, vitpose
    return [[] if result.keypoints is None else list(result.keypoints.data.cpu().numpy())
            for _, result in observe.detect_batches(vitpose.MODEL, images)]
