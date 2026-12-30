"""Warm GVHMR worker, run inside the GVHMR image: load each model once, then one job per stdin line.

Request  ``{"video": name, "out": dir, "static": bool}`` (paths relative to ``/state``).
Reply    ``@@MWA {"ok": bool, "error": str, "seconds": float}`` on the original stdout.
Model code is the image's ``tools.demo``; preprocessing cache and pickle export come from the mounted
bridge scripts, exactly as in the one-shot command. The worker exits when stdin closes.
"""
from __future__ import annotations

import functools
import json
import os
import sys
import time
import traceback
from pathlib import Path

REPLY = "@@MWA "


def load():
    sys.path[:0] = ["/opt/gvhmr", "/mwa"]
    from tools.demo import demo
    import torch
    torch.cuda.init()  # before the tracker narrows CUDA_VISIBLE_DEVICES, which breaks a late first use
    if torch.cuda.is_available() and torch.cuda.get_device_capability()[0] >= 8:
        torch.backends.cuda.matmul.allow_tf32 = True
        torch.backends.cudnn.allow_tf32 = True
        torch.backends.cudnn.benchmark = True
        torch.set_float32_matmul_precision("high")

    for name in ("Tracker", "VitPoseExtractor", "Extractor"):
        setattr(demo, name, functools.lru_cache(maxsize=None)(getattr(demo, name)))
    return demo


def run_job(demo, models: dict, job: dict) -> None:
    import hydra
    import torch
    from gvhmr_inference import _memoize_preprocess_get_batch
    from gvhmr_pkl_export import export_gvhmr_results_pkl
    from hmr4d.utils.net_utils import detach_to_cpu

    video, out = Path("/state") / job["video"], Path("/state") / job["out"]
    sys.argv = ["demo", "--video", str(video), "--output_root", str(out / "demo"),
                *(["-s"] if job["static"] else [])]
    cfg = demo.parse_args_to_cfg()
    with _memoize_preprocess_get_batch():
        try:
            demo.run_preprocess(cfg)
        except AttributeError as exc:
            # The image's visual odometry dereferences a two-view solve that found nothing, as it does when
            # the frames have no parallax to measure: there is then no camera motion to recover.
            if cfg.static_cam or "'matrix'" not in str(exc):
                raise
            sys.argv.append("-s")
            cfg = demo.parse_args_to_cfg()
            demo.run_preprocess(cfg)
    data = demo.load_data_dict(cfg)
    if str(cfg.ckpt_path) not in models:
        model = hydra.utils.instantiate(cfg.model, _recursive_=False)
        model.load_pretrained_model(cfg.ckpt_path)
        models[str(cfg.ckpt_path)] = model.eval().cuda()
    prediction = detach_to_cpu(models[str(cfg.ckpt_path)].predict(data, static_cam=cfg.static_cam))
    results = Path(cfg.paths.hmr4d_results)
    results.parent.mkdir(parents=True, exist_ok=True)
    torch.save(prediction, results)
    export_gvhmr_results_pkl(results, out / "reconstruction_output.pkl")
    from static_joints import attach
    attach(results, out / "reconstruction_output.pkl")


def main() -> None:
    replies = os.fdopen(os.dup(1), "w")
    os.dup2(2, 1)  # library logging must not corrupt the reply channel
    demo, models = load(), {}
    for line in sys.stdin:
        started, error = time.perf_counter(), ""
        try:
            run_job(demo, models, json.loads(line))
        except Exception as exc:  # report and stay warm for the next job
            traceback.print_exc()
            error = f"{type(exc).__name__}: {exc}"
        replies.write(REPLY + json.dumps({"ok": not error, "error": error,
                                          "seconds": time.perf_counter() - started}) + "\n")
        replies.flush()


if __name__ == "__main__":
    main()
