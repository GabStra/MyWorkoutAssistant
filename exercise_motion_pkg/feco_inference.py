"""Run official FECO in its own interpreter; never import its dependencies in the generator."""
import hashlib
import json
from pathlib import Path
import sys
from unittest.mock import patch


def main():
    import cv2
    import numpy as np
    import timm
    import torch
    from torchvision.transforms import Normalize

    sys.path.insert(0, str(Path.cwd()))
    from lib.core.config import cfg, update_config
    from lib.models.model import FECO
    from lib.utils.contact_utils import get_contact_thres
    from lib.utils.func_utils import get_bbox_body
    from lib.utils.preprocessing import augmentation_contact

    request, destination = map(Path, sys.argv[1:])
    job = json.loads(request.read_text(encoding="utf-8"))
    pose = job.get("pose")
    segments = json.loads(Path("data/base_data/foot_data/foot_vert_segmentation.json").read_text())
    regions = {"heel": segments["heel"], "sole": segments["bottom"],
               "toes": sorted({v for k, vs in segments.items() if k.endswith("Toe") for v in vs})}
    backbone = "vit-b-16"
    update_config(backbone_type=backbone, exp_dir=str(destination.parent))
    # A strict full checkpoint supplies all backbone parameters.
    create = timm.create_model
    def from_checkpoint(*args, **kwargs):
        kwargs["pretrained"] = False
        return create(*args, **kwargs)

    with patch.object(timm, "create_model", from_checkpoint):
        model = FECO()
    with Path("b.ckpt").open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != job["checkpoint"]:
            raise ValueError("Unexpected FECO ViT-B checkpoint")
        stream.seek(0)
        model.load_state_dict(torch.load(stream, map_location="cpu", weights_only=True)["state_dict"])
    model.eval()
    normalize = Normalize(cfg.MODEL.img_mean, cfg.MODEL.img_std)
    threshold = get_contact_thres(backbone)
    if job.get("preflight") is True:
        if threshold != .5 or tuple(map(len, regions.values())) != (30, 35, 91):
            raise ValueError("Unexpected FECO contact layout")
        destination.write_text(json.dumps({"ready": True}))
        return
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    model.to(device)
    batch_size = 16 if device.type == "cuda" else 4
    rows = {side: [None] * len(pose["frames"]) for side in ("left", "right")}
    pending = []

    @torch.inference_mode()
    def flush():
        if not pending:
            return
        batch = torch.stack([item[2] for item in pending]).to(device, non_blocking=device.type == "cuda")
        scores = model({"input": {"image": batch}}, mode="test")["contact_out"].cpu().numpy()
        if scores.shape != (len(pending), 265) or not np.isfinite(scores).all():
            raise ValueError("Invalid FECO output")
        for (side, index, _), mask in zip(pending, scores > threshold):
            rows[side][index] = {
                "mask": np.packbits(mask).tobytes().hex(),
                **{name: int(mask[vertices].sum()) for name, vertices in regions.items()},
            }
        pending.clear()

    cap = cv2.VideoCapture(job["video"])
    fps = cap.get(cv2.CAP_PROP_FPS)
    names = ["nose"] + [f"{side}_{joint}" for joint in
                        ("eye", "ear", "shoulder", "elbow", "wrist", "hip", "knee", "ankle")
                        for side in rows]
    current = -1
    try:
        for index, sample in enumerate(pose["frames"]):
            t = sample["sourceTimeSec"] - pose.get("sourceTimeOriginSec", 0.)
            target = round(t * fps)
            if fps <= 0 or target <= current or target < 0:
                raise ValueError("Cannot bind FECO to source frame clock")
            while current < target:
                ok, frame = cap.read()
                if not ok:
                    raise ValueError("Missing FECO source frame")
                current += 1
            h, w = frame.shape[:2]
            if (w, h) != (pose["imageWidth"], pose["imageHeight"]):
                raise ValueError("Pose image size mismatch")
            points = np.array([(sample["joints"].get(k) or [np.nan]*2)[:2] for k in names])
            valid = np.array([sample["jointConfidence"].get(k, 0) > .5 for k in names])
            valid &= ((points >= 0) & (points <= 1)).all(axis=1)
            if not valid[5:7].any() or not valid[15:].any():
                continue
            boxes = get_bbox_body(points * [w, h], valid, r_ankle_idx=16, l_ankle_idx=15,
                                  foot_frac=.4, image_size=(h, w))
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            for side, box in zip(rows, boxes):
                if min(box[2:]) <= 0:
                    continue
                crop = augmentation_contact(rgb, box, "test", enforce_flip=side == "left")[0]
                tensor = normalize(torch.from_numpy(crop.transpose(2, 0, 1)/255.)).float()
                pending.append((side, index, tensor))
                if len(pending) == batch_size:
                    flush()
        flush()
    finally:
        cap.release()
    destination.write_text(json.dumps({"feet": rows, "device": str(getattr(model, "device", device)),
        "regionSizes": {k: len(v) for k,v in regions.items()}, "threshold": threshold}))


if __name__ == "__main__":
    main()
