"""Official FECO foot contact, run by FECO's own interpreter: ``python -I feco_runner.py REQUEST RESULT``,
or ``python -I feco_runner.py --serve STATE_DIR`` to load the model once and take jobs on stdin.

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
REPLY = "@@MWA "


def load(checkpoint: str, exp_dir: Path):
    """Load FECO once; return ``run(job, destination)``. The weights wait in host memory between jobs."""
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

    segments = json.loads(Path("data/base_data/foot_data/foot_vert_segmentation.json").read_text())
    regions = {"heel": segments["heel"], "sole": segments["bottom"],
               "toes": sorted({v for k, vs in segments.items() if k.endswith("Toe") for v in vs})}
    update_config(backbone_type="vit-b-16", exp_dir=str(exp_dir))
    create = timm.create_model
    with patch.object(timm, "create_model", lambda *a, **k: create(*a, **{**k, "pretrained": False})):
        model = FECO()
    with Path("b.ckpt").open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != checkpoint:
            raise ValueError("unexpected FECO checkpoint")
        stream.seek(0)
        model.load_state_dict(torch.load(stream, map_location="cpu", weights_only=True)["state_dict"])
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    model.eval()
    normalize = Normalize(cfg.MODEL.img_mean, cfg.MODEL.img_std)
    threshold = get_contact_thres("vit-b-16")

    def run(job: dict, destination: Path) -> None:
        if job["checkpoint"] != checkpoint:
            raise ValueError("unexpected FECO checkpoint")
        pose = job["pose"]
        width, height = pose["imageWidth"], pose["imageHeight"]
        rows = {side: [None] * len(pose["frames"]) for side in SIDES}
        pending, batch = [], 64 if device.type == "cuda" else 4
        use_fp16 = device.type == "cuda" and torch.cuda.get_device_capability(device)[0] >= 7

        @torch.inference_mode()
        def flush():
            if not pending:
                return
            images = torch.stack([item[2] for item in pending]).to(device)
            if use_fp16:
                with torch.autocast("cuda", dtype=torch.float16):
                    scores = model({"input": {"image": images}}, mode="test")["contact_out"].float().cpu().numpy()
            else:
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

    on_gpu = False

    def on_device(job: dict, destination: Path) -> None:
        nonlocal on_gpu
        if not on_gpu:
            model.to(device)
            on_gpu = device.type == "cuda"
        try:
            run(job, destination)
        finally:
            if device.type == "cuda":
                free_bytes, _ = torch.cuda.mem_get_info(device)
                if free_bytes < 4 * 1024 ** 3:  # offload only when card headroom is tight
                    model.to("cpu")
                    torch.cuda.empty_cache()
                    on_gpu = False

    return on_device


def serve(state: Path) -> None:
    run = None
    for line in sys.stdin:
        try:
            order = json.loads(line)
            job = json.loads(Path(order["request"]).read_text())
            run = run or load(job["checkpoint"], state)
            run(job, Path(order["result"]))
            reply = {"ok": True}
        except Exception as error:  # reported to the caller, which retries one-shot
            reply = {"ok": False, "error": f"{type(error).__name__}: {error}"}
        print("\n" + REPLY + json.dumps(reply), flush=True)


def main() -> None:
    if sys.argv[1] == "--serve":
        return serve(Path(sys.argv[2]))
    request, destination = map(Path, sys.argv[1:])
    job = json.loads(request.read_text())
    load(job["checkpoint"], destination.parent)(job, destination)


if __name__ == "__main__":
    main()
