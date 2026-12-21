"""Direct /mwa script and historical package API for GVHMR preparation."""
from __future__ import annotations

import json
from pathlib import Path
import sys
import time

if __package__:
    from .reconstruction.gvhmr_prepare import (
        PreparedJob, _image_id, _lock, _pending, claim, start_for_wave,
    )


def _serve_once():
    # Inside the same image, cwd and Python path as the ordinary bridge.
    import select
    start = time.monotonic()
    import gvhmr_inference
    from tools.demo import demo  # noqa: F401
    import torch

    imported = time.monotonic()
    # Read-only page-cache hints, not an alternate checkpoint loader. Never
    # instantiate models early or perturb RNG order or tensor placement.
    for name in ('vitpose/vitpose-h-multi-coco.pth', 'hmr2/epoch=10-step=25000.ckpt'):
        path = Path('inputs/checkpoints') / name
        if path.is_file():
            with path.open('rb') as stream:
                while stream.read(4 << 20):
                    pass
    if torch.cuda.is_initialized():
        raise RuntimeError('Unexpected CUDA initialization during CPU preparation')
    print('GVHMR_CPU_PREPARE', imported-start, time.monotonic()-imported, flush=True)
    Path('/output/.prepared').touch()
    if not select.select([sys.stdin], [], [], 1200)[0]:
        return
    line = sys.stdin.readline()
    if not line:
        return
    job = json.loads(line)
    video = Path('/input') / job['file']
    sys.argv = ['/mwa/gvhmr_inference.py', '--video', str(video), '--output_root', '/output/demo']
    if job['static']:
        sys.argv.append('-s')
    gvhmr_inference.main()
    # Load the serialized prediction through the real exporter in this
    # interpreter. Re-importing torch in a second process is pure startup.
    import gvhmr_pkl_export
    sys.argv = ['/mwa/gvhmr_pkl_export.py', '--results',
                f'/output/demo/{video.stem}/hmr4d_results.pt', '--output-pkl',
                f'/output/{video.stem}/reconstruction_output.pkl']
    gvhmr_pkl_export.main()


if __name__ == '__main__':
    _serve_once()
