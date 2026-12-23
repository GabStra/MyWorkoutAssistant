"""One FECO load per batch, one-shot fallback and receipts shared across runs, with a stub runner."""
import os
import sys

import pytest

from exercise_motion_v2.reconstruct import feco
from exercise_motion_v2.reconstruct.edge import sha256_file

STUB = '''
import json, os, sys
from pathlib import Path

def run(request, result):
    job = json.loads(Path(request).read_text())
    Path(result).write_text(json.dumps({"pid": os.getpid(), "frames": job["pose"]["n"]}))

if sys.argv[1] == "--serve":
    for line in sys.stdin:
        order = json.loads(line)
        if json.loads(Path(order["request"]).read_text())["pose"]["n"] == 9:
            sys.exit(1)  # a dying worker
        run(order["request"], order["result"])
        print("@@MWA " + json.dumps({"ok": True}), flush=True)
else:
    run(sys.argv[1], sys.argv[2])
'''


@pytest.mark.skipif(os.name == "nt", reason="symlinked interpreter")
def test_worker_reused_then_fallback_and_shared_cache(tmp_path, monkeypatch):
    home = tmp_path / "feco"
    layout = home / "data/base_data/foot_data/foot_vert_segmentation.json"
    for path in (home / "b.ckpt", layout, home / "env/bin/python"):
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.name == "python":
            path.symlink_to(sys.executable)
        else:
            path.write_text("{}")
    runner, video = tmp_path / "runner.py", tmp_path / "v.mp4"
    runner.write_text(STUB)
    video.write_bytes(b"video")
    monkeypatch.setenv("MWA_FECO_HOME", str(home))
    monkeypatch.setenv("MWA_MOTION_CACHE", str(tmp_path / "cache"))
    monkeypatch.setattr(feco, "RUNNER", runner)
    monkeypatch.setattr(feco, "SEGMENTS", sha256_file(layout))

    def measure(n):
        return feco.measure(video, {"sourceVideoSha256": sha256_file(video), "n": n})

    try:
        first, second = measure(1), measure(2)
        assert first["result"]["pid"] == second["result"]["pid"]
        worker = feco._WORKERS[0]
        fallen = measure(9)  # the worker dies on it
        assert fallen["result"]["frames"] == 9 and fallen["result"]["pid"] != first["result"]["pid"]
        assert measure(3)["result"]["frames"] == 3  # a new worker
        assert feco._WORKERS[0] is not worker
    finally:
        worker = feco._WORKERS[0]
        feco.close()
    assert worker.process.poll() is not None
    assert measure(1) == first and not feco._WORKERS  # served from the shared store
