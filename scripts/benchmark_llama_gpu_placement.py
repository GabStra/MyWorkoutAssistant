"""Benchmark llama.cpp GPU placement on real exercise contact sheets (Linux).

Starts the project's isolated llama-server with the production flags for each
placement, drops the model files from the page cache for a cold-load
measurement, sends concurrent vision requests (one per slot) and records
latency, throughput, per-card peak VRAM and the PCIe link under load.

Example:
  python scripts/benchmark_llama_gpu_placement.py --placement a --placement b \
      --placement c --out work/bench/placement.json [--gvhmr-contention]
"""
from __future__ import annotations

import argparse
import base64
import glob
import json
import os
import statistics
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from exercise_motion_pkg import llama_defaults as D  # noqa: E402

PLACEMENTS = {
    "a": ("CUDA0", "CUDA0", "LLM + projector on RTX"),
    "b": ("CUDA1", "CUDA0", "LLM on P40, projector on RTX"),
    "c": ("CUDA1", "CUDA1", "LLM + projector on P40"),
    "d": ("CUDA0,CUDA1", "CUDA0", "layer split RTX+P40, projector on RTX"),
}
PROMPT = (
    "Review this contact sheet of a video window, frames left to right then top to bottom. "
    "Return JSON only with keys contains_target_movement, valid_sequence, exercise, confidence, reason. "
    "The target is a standing barbell overhead press. Set contains_target_movement true only if the "
    "frames visibly show a lifter pressing a barbell overhead from the shoulders and lowering it."
)


def gpu_query(fields: str) -> list[list[str]]:
    out = subprocess.run(["nvidia-smi", f"--query-gpu={fields}", "--format=csv,noheader,nounits"],
                         capture_output=True, text=True, check=True).stdout
    return [[c.strip() for c in line.split(",")] for line in out.strip().splitlines()]


class Sampler(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True)
        self.stop_event = threading.Event()
        self.peak_mib: dict[int, int] = {}
        self.links: set[tuple[int, str, str]] = set()

    def run(self):
        while not self.stop_event.is_set():
            for index, used, gen, width in gpu_query("index,memory.used,pcie.link.gen.current,pcie.link.width.current"):
                i = int(index)
                self.peak_mib[i] = max(self.peak_mib.get(i, 0), int(used))
                self.links.add((i, gen, width))
            time.sleep(0.4)


def drop_page_cache(paths):
    for path in paths:
        fd = os.open(path, os.O_RDONLY)
        try:
            os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
        finally:
            os.close(fd)


def server_command(args, dev, mmdev, port):
    cmd = [str(D.DEFAULT_LLAMA_CPP_SERVER_COMMAND), "-m", D.DEFAULT_LLAMA_CPP_MODEL, "--mmproj", D.DEFAULT_LLAMA_CPP_MMPROJ,
           "--host", "127.0.0.1", "--port", str(port), "--parallel", str(args.parallel),
           "--ctx-size", str(args.ctx_size), "--batch-size", str(args.batch_size), "--ubatch-size", str(D.DEFAULT_LLAMA_CPP_UBATCH_SIZE),
           "--flash-attn", "on", "--cache-type-k", args.kv, "--cache-type-v", args.kv,
           "--fit", "on", "--fit-ctx", str(args.ctx_size), "--fit-target", str(args.fit_target),
           "--image-min-tokens", str(D.DEFAULT_LLAMA_CPP_IMAGE_MIN_TOKENS), "--image-max-tokens", str(D.DEFAULT_LLAMA_CPP_IMAGE_MAX_TOKENS),
           "--mtmd-batch-max-tokens", str(D.DEFAULT_LLAMA_CPP_MTMD_BATCH_MAX_TOKENS),
           "--mmproj-offload", "--mmproj-device", mmdev, "--cont-batching", "--gpu-layers", "auto",
           "-dev", dev, "--split-mode", "none" if "," not in dev else "layer",
           "--reasoning", "off", "--reasoning-format", "none", "--reasoning-budget", "0"]
    if args.threads:
        cmd += ["--threads", str(args.threads)]
    return cmd


def request(base, image_b64, max_tokens):
    payload = {"model": "m", "messages": [{"role": "user", "content": [
        {"type": "text", "text": PROMPT}, {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_b64}"}}]}],
        "temperature": 0.0, "top_p": 1.0, "top_k": 0, "max_tokens": max_tokens, "response_format": {"type": "json_object"},
        "chat_template_kwargs": {"enable_thinking": False}}
    t0 = time.perf_counter()
    try:
        r = httpx.post(f"{base}/v1/chat/completions", json=payload, timeout=600)
        r.raise_for_status()
        data = r.json()
        usage = data.get("usage", {})
        content = data["choices"][0]["message"]["content"]
        try:
            json.loads(content)
            valid = True
        except ValueError:
            valid = False
        return {"seconds": time.perf_counter() - t0, "prompt_tokens": usage.get("prompt_tokens"),
                "completion_tokens": usage.get("completion_tokens"), "json_valid": valid}
    except Exception as exc:  # noqa: BLE001
        return {"seconds": time.perf_counter() - t0, "error": str(exc)[:200]}


def run_placement(key, args, images):
    dev, mmdev, label = PLACEMENTS[key]
    port = args.port
    baseline = {int(i): int(u) for i, u in gpu_query("index,memory.used")}
    drop_page_cache([D.DEFAULT_LLAMA_CPP_MODEL, D.DEFAULT_LLAMA_CPP_MMPROJ])
    log = Path(args.out).with_suffix(f".{key}.server.log")
    sampler = Sampler()
    sampler.start()
    t0 = time.perf_counter()
    proc = subprocess.Popen(server_command(args, dev, mmdev, port), stdout=log.open("w"), stderr=subprocess.STDOUT)
    result = {"placement": key, "label": label, "baselineMiB": baseline, "threads": args.threads, "parallel": args.parallel,
              "ctx": args.ctx_size, "kv": args.kv}
    base = f"http://127.0.0.1:{port}"
    try:
        while True:
            if proc.poll() is not None:
                result["error"] = f"server exited {proc.returncode}"
                return result
            try:
                if httpx.get(f"{base}/health", timeout=2).status_code == 200:
                    break
            except Exception:  # noqa: BLE001
                pass
            if time.perf_counter() - t0 > 600:
                result["error"] = "startup timeout"
                return result
            time.sleep(0.5)
        result["coldLoadSeconds"] = round(time.perf_counter() - t0, 1)
        result["idleMiB"] = dict(sampler.peak_mib)
        request(base, images[0], 8)  # warm kernels / first image path
        gvhmr = None
        if args.gvhmr_contention:
            gvhmr = subprocess.Popen(
                ["env", "EXERCISE_MOTION_DOCKER_NVIDIA_MODE=devices", str(ROOT / ".venv-linux/bin/python"), "-m",
                 "exercise_motion_pkg.cli", "gvhmr-run", "--input-video", str(ROOT / "work/retained/ohp/source.mp4"),
                 "--output-root", str(ROOT / "work/bench/gvhmr-out"), "--logs-dir", str(ROOT / "work/bench/gvhmr-logs"),
                 "--gpus", "device=0", "--timeout-seconds", "1200"],
                cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            time.sleep(args.gvhmr_head_start)
        n = args.requests
        t1 = time.perf_counter()
        with ThreadPoolExecutor(args.parallel) as pool:
            rows = list(pool.map(lambda i: request(base, images[i % len(images)], args.max_tokens), range(n)))
        wall = time.perf_counter() - t1
        if gvhmr is not None:
            result["gvhmrSecondsAfterBatchStart"] = None
            started = time.perf_counter()
            gvhmr.wait(timeout=1500)
            result["gvhmrReturncode"] = gvhmr.returncode
            result["gvhmrTotalSeconds"] = round(time.perf_counter() - t1, 1)
        ok = [r for r in rows if "error" not in r]
        lat = [r["seconds"] for r in ok]
        toks = sum(r.get("completion_tokens") or 0 for r in ok)
        ptoks = sum(r.get("prompt_tokens") or 0 for r in ok)
        result.update({
            "requests": n, "ok": len(ok), "jsonValid": sum(1 for r in ok if r["json_valid"]), "wallSeconds": round(wall, 2),
            "requestsPerSecond": round(len(ok) / wall, 3), "decodeTokensPerSecondAggregate": round(toks / wall, 1),
            "promptTokensMean": round(ptoks / max(1, len(ok))), "completionTokensMean": round(toks / max(1, len(ok)), 1),
            "latency": {"mean": round(statistics.fmean(lat), 2), "p50": round(statistics.median(lat), 2), "max": round(max(lat), 2)} if lat else None,
            "errors": [r["error"] for r in rows if "error" in r][:3],
            "peakMiB": dict(sampler.peak_mib), "pcieLinkSeen": sorted(f"GPU{i}: gen{g} x{w}" for i, g, w in sampler.links),
            "gvhmrContention": bool(args.gvhmr_contention)})
    finally:
        sampler.stop_event.set()
        proc.terminate()
        try:
            proc.wait(30)
        except subprocess.TimeoutExpired:
            proc.kill()
    return result


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--placement", action="append", choices=sorted(PLACEMENTS), required=True)
    p.add_argument("--out", default="work/bench/placement.json")
    p.add_argument("--port", type=int, default=18771)
    p.add_argument("--requests", type=int, default=16)
    p.add_argument("--parallel", type=int, default=D.DEFAULT_LLAMA_CPP_PARALLEL)
    p.add_argument("--ctx-size", type=int, default=D.DEFAULT_LLAMA_CPP_CTX_SIZE)
    p.add_argument("--batch-size", type=int, default=D.DEFAULT_LLAMA_CPP_BATCH_SIZE)
    p.add_argument("--kv", default=D.DEFAULT_LLAMA_CPP_CACHE_TYPE_K)
    p.add_argument("--fit-target", type=int, default=D.DEFAULT_LLAMA_CPP_FIT_TARGET)
    p.add_argument("--threads", type=int, default=0)
    p.add_argument("--max-tokens", type=int, default=192)
    p.add_argument("--gvhmr-contention", action="store_true")
    p.add_argument("--gvhmr-head-start", type=float, default=8.0)
    args = p.parse_args()
    sheets = sorted(glob.glob(str(ROOT / "work/retained/ohp-bake/live-bake/**/contact_sheet_*.jpg"), recursive=True))
    sheets += sorted(glob.glob(str(ROOT / "work/retained/ohp-bake/live-bake/**/*boundary_audit_contact_sheet.jpg"), recursive=True))
    images = [base64.b64encode(Path(f).read_bytes()).decode() for f in sheets[:12]]
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    results = []
    for key in args.placement:
        print("placement", key, PLACEMENTS[key][2], flush=True)
        res = run_placement(key, args, images)
        res["sheets"] = len(images)
        print(json.dumps(res), flush=True)
        results.append(res)
        Path(args.out).write_text(json.dumps(results, indent=2))
        time.sleep(3)


if __name__ == "__main__":
    main()
