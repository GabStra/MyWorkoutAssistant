"""The reconstruction's 2D person detector, for stages that only need to look at frames."""
from __future__ import annotations


def vitpose_people(images: list) -> list[list]:
    """YOLO person boxes with ViTPose-H joints, per BGR image a list of (17, 3) arrays, on whichever card
    ``resources`` gives the detector."""
    from .reconstruct import observe, vitpose
    return [[] if result.keypoints is None else list(result.keypoints.data.cpu().numpy())
            for _, result in observe.detect_batches(vitpose.MODEL, images)]


def fast_people(images: list) -> list[list]:
    """Lightweight yolo11s-pose (fp16 on GPU 0) for fast discovery pre-screening; ViTPose-H still runs for 3D."""
    from .discovery.edge import default_prefilter_model
    from .reconstruct import observe
    return [[] if result.keypoints is None else list(result.keypoints.data.cpu().numpy())
            for _, result in observe.detect_batches(default_prefilter_model(), images)]
