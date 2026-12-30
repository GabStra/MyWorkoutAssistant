"""Warm ViTPose-H worker, run inside the GVHMR image: load once, then one job per stdin line.

Request  ``{"dir": name}`` (relative to ``/state``) holding ``frames.npy`` (N,H,W,3 BGR) and ``boxes.npy``
(M,5: frame index, x1, y1, x2, y2). Writes ``keypoints.npy`` (M,17,3: COCO x, y in pixels, score) there.
Reply    ``@@MWA {"ok": bool, "error": str, "seconds": float}`` on the original stdout.
"""
from __future__ import annotations

import json
import os
import sys
import time
import traceback
from pathlib import Path

REPLY = "@@MWA "


def main() -> None:
    replies = os.fdopen(os.dup(1), "w")
    os.dup2(2, 1)  # library logging must not corrupt the reply channel
    sys.path.insert(0, "/opt/gvhmr")
    import numpy as np
    import torch
    from hmr4d.utils.geo.hmr_cam import get_bbx_xys_from_xyxy
    from hmr4d.utils.preproc.vitfeat_extractor import get_batch
    from hmr4d.utils.preproc.vitpose import VitPoseExtractor

    extractor = None
    for line in sys.stdin:
        started, error = time.perf_counter(), ""
        try:
            folder = Path("/state") / json.loads(line)["dir"]
            frames, boxes = np.load(folder / "frames.npy"), np.load(folder / "boxes.npy")
            extractor = extractor or VitPoseExtractor(tqdm_leave=False)
            squares = get_bbx_xys_from_xyxy(torch.from_numpy(boxes[:, 1:]).float(), base_enlarge=1.2).float()
            crops, squares = get_batch(frames[boxes[:, 0].astype(int)][..., ::-1], squares,
                                       img_ds=1.0, path_type="np")
            use_fp16 = torch.cuda.is_available() and torch.cuda.get_device_capability()[0] >= 7
            with (torch.autocast("cuda", dtype=torch.float16) if use_fp16 else torch.inference_mode()):
                kpts = extractor.extract(crops, squares).float().numpy()
            np.save(folder / "keypoints.npy", kpts)
        except Exception as exc:  # report and stay warm for the next job
            traceback.print_exc()
            error = f"{type(exc).__name__}: {exc}"
        replies.write(REPLY + json.dumps({"ok": not error, "error": error,
                                          "seconds": time.perf_counter() - started}) + "\n")
        replies.flush()


if __name__ == "__main__":
    main()
