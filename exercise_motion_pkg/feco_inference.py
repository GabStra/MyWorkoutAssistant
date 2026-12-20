"""Run official FECO in its own interpreter; never import its dependencies in the generator.

Supports both one-shot CLI mode (``<request.json> <result.json>``) and a persistent
warm worker mode (``--worker --socket <path> --checkpoint <sha256>``) that imports
torch/timm, verifies ``b.ckpt`` SHA-256, and moves weights to the GPU once.
"""
import argparse
import hashlib
import json
from pathlib import Path
import socket
import struct
import sys
from unittest.mock import patch

_HEADER = struct.Struct("<Q")


def _send_json(sock: socket.socket, payload: dict) -> None:
    data = json.dumps(payload).encode("utf-8")
    sock.sendall(_HEADER.pack(len(data)))
    sock.sendall(data)


def _recv_exact(sock: socket.socket, size: int) -> bytes:
    chunks = []
    remaining = size
    while remaining > 0:
        chunk = sock.recv(remaining)
        if not chunk:
            raise EOFError("FECO peer closed connection")
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def _recv_json(sock: socket.socket) -> dict:
    header = _recv_exact(sock, _HEADER.size)
    (size,) = _HEADER.unpack(header)
    return json.loads(_recv_exact(sock, size).decode("utf-8"))


def _load_runtime(checkpoint: str, exp_dir: str, *, require_cuda: bool = False):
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
    regions = {
        "heel": segments["heel"],
        "sole": segments["bottom"],
        "toes": sorted({v for k, vs in segments.items() if k.endswith("Toe") for v in vs}),
    }
    backbone = "vit-b-16"
    update_config(backbone_type=backbone, exp_dir=str(exp_dir))
    # A strict full checkpoint supplies all backbone parameters.
    create = timm.create_model

    def from_checkpoint(*args, **kwargs):
        kwargs["pretrained"] = False
        return create(*args, **kwargs)

    with patch.object(timm, "create_model", from_checkpoint):
        model = FECO()
    with Path("b.ckpt").open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != checkpoint:
            raise ValueError("Unexpected FECO ViT-B checkpoint")
        stream.seek(0)
        model.load_state_dict(torch.load(stream, map_location="cpu", weights_only=True)["state_dict"])
    model.eval()
    normalize = Normalize(cfg.MODEL.img_mean, cfg.MODEL.img_std)
    threshold = get_contact_thres(backbone)
    if require_cuda and not torch.cuda.is_available():
        raise RuntimeError("Warm FECO worker requires CUDA but torch.cuda.is_available() is False")
    return {
        "cv2": cv2,
        "np": np,
        "torch": torch,
        "model": model,
        "normalize": normalize,
        "threshold": threshold,
        "regions": regions,
        "get_bbox_body": get_bbox_body,
        "augmentation_contact": augmentation_contact,
    }


def _run_job(runtime: dict, device, job: dict) -> dict:
    cv2 = runtime["cv2"]
    np = runtime["np"]
    torch = runtime["torch"]
    model = runtime["model"]
    normalize = runtime["normalize"]
    threshold = runtime["threshold"]
    regions = runtime["regions"]
    get_bbox_body = runtime["get_bbox_body"]
    augmentation_contact = runtime["augmentation_contact"]

    pose = job["pose"]
    batch_size = 16 if device.type == "cuda" else 4
    rows = {side: [None] * len(pose["frames"]) for side in ("left", "right")}
    pending = []

    @torch.inference_mode()
    def predict(items):
        batch = torch.stack([item[2] for item in items]).to(device, non_blocking=device.type == "cuda")
        return model({"input": {"image": batch}}, mode="test")["contact_out"].cpu().numpy()

    def flush():
        nonlocal batch_size
        while pending:
            items = pending[:batch_size]
            try:
                scores = predict(items)
            except torch.cuda.OutOfMemoryError:
                if device.type != "cuda" or len(items) == 1:
                    raise
                batch_size = len(items) // 2
                # Leave the exception scope to release the failed forward's tensors.
                continue
            if scores.shape != (len(items), 265) or not np.isfinite(scores).all():
                raise ValueError("Invalid FECO output")
            for (side, index, _), mask in zip(items, scores > threshold):
                rows[side][index] = {
                    "mask": np.packbits(mask).tobytes().hex(),
                    **{name: int(mask[vertices].sum()) for name, vertices in regions.items()},
                }
            del pending[:len(items)]

    cap = cv2.VideoCapture(job["video"])
    fps = cap.get(cv2.CAP_PROP_FPS)
    names = ["nose"] + [
        f"{side}_{joint}"
        for joint in ("eye", "ear", "shoulder", "elbow", "wrist", "hip", "knee", "ankle")
        for side in rows
    ]
    current = -1
    try:
        for index, sample in enumerate(pose["frames"]):
            t = sample["sourceTimeSec"] - pose.get("sourceTimeOriginSec", 0.0)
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
            points = np.array([(sample["joints"].get(k) or [np.nan] * 2)[:2] for k in names])
            valid = np.array([sample["jointConfidence"].get(k, 0) > 0.5 for k in names])
            valid &= ((points >= 0) & (points <= 1)).all(axis=1)
            if not valid[5:7].any() or not valid[15:].any():
                continue
            boxes = get_bbox_body(
                points * [w, h], valid, r_ankle_idx=16, l_ankle_idx=15,
                foot_frac=0.4, image_size=(h, w),
            )
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            for side, box in zip(rows, boxes):
                if min(box[2:]) <= 0:
                    continue
                crop = augmentation_contact(rgb, box, "test", enforce_flip=side == "left")[0]
                tensor = normalize(torch.from_numpy(crop.transpose(2, 0, 1) / 255.0)).float()
                pending.append((side, index, tensor))
                if len(pending) == batch_size:
                    flush()
        flush()
    finally:
        cap.release()
        pending.clear()
        if device.type == "cuda":
            torch.cuda.empty_cache()
    return {
        "feet": rows,
        "device": str(getattr(model, "device", device)),
        "regionSizes": {k: len(v) for k, v in regions.items()},
        "threshold": threshold,
    }


def _serve_worker(socket_path: Path, checkpoint: str, exp_dir: Path, *, require_cuda: bool) -> None:
    runtime = _load_runtime(checkpoint, str(exp_dir), require_cuda=require_cuda)
    torch = runtime["torch"]
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    runtime["model"].to(device)
    socket_path.parent.mkdir(parents=True, exist_ok=True)
    socket_path.unlink(missing_ok=True)
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        server.bind(str(socket_path))
        server.listen(8)
        stopping = False
        while not stopping:
            conn, _ = server.accept()
            try:
                job = _recv_json(conn)
                if job.get("ping") is True:
                    _send_json(conn, {"ok": True, "ready": True, "checkpoint": checkpoint, "device": str(device)})
                elif job.get("stop") is True:
                    _send_json(conn, {"ok": True, "stopping": True})
                    stopping = True
                elif job.get("checkpoint") != checkpoint:
                    _send_json(conn, {"ok": False, "error": "FECO checkpoint mismatch"})
                else:
                    result = _run_job(runtime, device, job)
                    _send_json(conn, {"ok": True, "result": result})
            except Exception as exc:
                try:
                    _send_json(conn, {"ok": False, "error": f"{type(exc).__name__}: {exc}"})
                except OSError:
                    pass
            finally:
                conn.close()
    finally:
        server.close()
        socket_path.unlink(missing_ok=True)


def main():
    if len(sys.argv) >= 2 and sys.argv[1] == "--worker":
        parser = argparse.ArgumentParser()
        parser.add_argument("--worker", action="store_true")
        parser.add_argument("--socket", type=Path, required=True)
        parser.add_argument("--checkpoint", type=str, required=True)
        parser.add_argument("--exp-dir", type=Path, default=None)
        parser.add_argument("--require-cuda", action="store_true")
        args = parser.parse_args()
        exp_dir = args.exp_dir if args.exp_dir is not None else args.socket.parent
        _serve_worker(args.socket, args.checkpoint, exp_dir, require_cuda=args.require_cuda)
        return

    request, destination = map(Path, sys.argv[1:])
    job = json.loads(request.read_text(encoding="utf-8"))
    runtime = _load_runtime(job["checkpoint"], str(destination.parent), require_cuda=False)
    if job.get("preflight") is True:
        if runtime["threshold"] != 0.5 or tuple(map(len, runtime["regions"].values())) != (30, 35, 91):
            raise ValueError("Unexpected FECO contact layout")
        destination.write_text(json.dumps({"ready": True}))
        return
    torch = runtime["torch"]
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    runtime["model"].to(device)
    result = _run_job(runtime, device, job)
    destination.write_text(json.dumps(result))


if __name__ == "__main__":
    main()
