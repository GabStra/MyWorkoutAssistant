"""Official FECO foot contact, run by FECO's own interpreter: ``python -I feco_runner.py REQUEST RESULT``.

Never imported by v2; cwd is the FECO checkout. The request names the video, its detector pose record and
the expected checkpoint digest. FECO is CC BY-NC 4.0 (checkpoints and data CC BY-NC-SA 4.0).
"""
import hashlib
import json
import sys
from pathlib import Path
from unittest.mock import patch

SIDES = ("left", "right")
NAMES = ["nose"] + [f"{side}_{joint}" for joint in
                    ("eye", "ear", "shoulder", "elbow", "wrist", "hip", "knee", "ankle") for side in SIDES]


def main() -> None:
    import cv2
    import numpy as np
    import timm
    import torch
    from torchvision.transforms import Normalize

    request, destination = map(Path, sys.argv[1:])
    job = json.loads(request.read_text())
    sys.path.insert(0, str(Path.cwd()))
    from lib.core.config import cfg, update_config
    from lib.models.model import FECO
    from lib.utils.contact_utils import get_contact_thres
    from lib.utils.func_utils import get_bbox_body
    from lib.utils.preprocessing import augmentation_contact

    segments = json.loads(Path("data/base_data/foot_data/foot_vert_segmentation.json").read_text())
    regions = {"heel": segments["heel"], "sole": segments["bottom"],
               "toes": sorted({v for k, vs in segments.items() if k.endswith("Toe") for v in vs})}
    update_config(backbone_type="vit-b-16", exp_dir=str(destination.parent))
    create = timm.create_model
    with patch.object(timm, "create_model", lambda *a, **k: create(*a, **{**k, "pretrained": False})):
        model = FECO()
    with Path("b.ckpt").open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != job["checkpoint"]:
            raise ValueError("unexpected FECO checkpoint")
        stream.seek(0)
        model.load_state_dict(torch.load(stream, map_location="cpu", weights_only=True)["state_dict"])
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    model.to(device).eval()
    normalize = Normalize(cfg.MODEL.img_mean, cfg.MODEL.img_std)
    threshold = get_contact_thres("vit-b-16")

    pose = job["pose"]
    width, height = pose["imageWidth"], pose["imageHeight"]
    rows = {side: [None] * len(pose["frames"]) for side in SIDES}
    pending, batch = [], 16 if device.type == "cuda" else 4

    @torch.inference_mode()
    def flush():
        if not pending:
            return
        images = torch.stack([item[2] for item in pending]).to(device)
        scores = model({"input": {"image": images}}, mode="test")["contact_out"].cpu().numpy()
        if scores.shape != (len(pending), 265) or not np.isfinite(scores).all():
            raise ValueError("invalid FECO output")
        for (side, index, _), mask in zip(pending, scores > threshold):
            rows[side][index] = {name: int(mask[v].sum()) for name, v in regions.items()}
        pending.clear()

    capture = cv2.VideoCapture(job["video"])
    for index, sample in enumerate(pose["frames"]):
        ok, frame = capture.read()
        if not ok or sample["sourceFrameOrdinal"] != index or frame.shape[:2] != (height, width):
            raise ValueError(f"video does not match the pose record at frame {index}")
        points = np.array([(sample["joints"].get(k) or [np.nan] * 2)[:2] for k in NAMES])
        valid = np.array([sample["jointConfidence"].get(k, 0) > 0.5 for k in NAMES])
        valid &= ((points >= 0) & (points <= 1)).all(axis=1)
        if not valid[5:7].any() or not valid[15:].any():
            continue
        boxes = get_bbox_body(points * [width, height], valid, r_ankle_idx=16, l_ankle_idx=15,
                              foot_frac=0.4, image_size=(height, width))
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        for side, box in zip(SIDES, boxes):
            if min(box[2:]) <= 0:
                continue
            crop = augmentation_contact(rgb, box, "test", enforce_flip=side == "left")[0]
            pending.append((side, index, normalize(torch.from_numpy(crop.transpose(2, 0, 1) / 255.0)).float()))
            if len(pending) == batch:
                flush()
    flush()
    capture.release()
    destination.write_text(json.dumps({"feet": rows, "threshold": float(threshold), "device": device.type,
                                       "regionSizes": {k: len(v) for k, v in regions.items()}}))


if __name__ == "__main__":
    main()
