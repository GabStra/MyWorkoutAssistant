from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time

from exercise_motion_pkg import stage_cache, process_lock, video_materialization_cache as video


def test_competing_process_preserves_owner_and_can_retry(tmp_path):
    path = tmp_path / "lock"
    script = """
from exercise_motion_pkg.process_lock import InterProcessFileLock
from pathlib import Path
import sys
try:
    with InterProcessFileLock(Path(sys.argv[1]), stage='retry', timeout_seconds=0.1,
                              stale_after_seconds=0, poll_interval_seconds=0.01):
        print('acquired')
except TimeoutError:
    print('timeout')
"""
    def attempt():
        return subprocess.run([sys.executable, "-B", "-c", script, str(path)],
                              check=True, capture_output=True, timeout=8, text=True).stdout.strip()

    with process_lock.InterProcessFileLock(path, stage="original", timeout_seconds=.2,
                                           stale_after_seconds=0):
        os.utime(path, (1, 1))
        before = path.read_bytes()
        assert json.loads(before)["pid"] == os.getpid()
        assert attempt() == "timeout"
        assert path.read_bytes() == before
    assert attempt() == "acquired"
    assert json.loads(path.read_bytes())["stage"] == "retry"


def test_workspace_lease_does_not_remove_replaced_token(tmp_path):
    with process_lock.WorkspaceLease(tmp_path, stage="original") as lease:
        previous = json.loads(lease.owner_path.read_bytes())
        assert previous["ownerToken"] == lease.owner_token
        previous["ownerToken"] = "other"
        lease.owner_path.write_text(json.dumps(previous))
    assert json.loads(lease.owner_path.read_bytes()) == previous


def test_concurrent_materialization_verifies_content_before_reuse(tmp_path):
    source = tmp_path / "source.mp4"
    source.write_bytes(b"input")
    cache = tmp_path / "private"
    calls = []
    start = threading.Barrier(4, timeout=5)

    def producer(path):
        calls.append(path)
        time.sleep(.025)
        path.write_bytes(b"valid")

    def get(i):
        if i < 4:
            start.wait()
        return video.materialize_cached(source_path=source, output_path=tmp_path / f"{i}.mp4",
                                        settings={"fps": 30}, cache_dir=cache, producer=producer)

    with ThreadPoolExecutor(max_workers=4) as executor:
        outputs = list(executor.map(get, range(4)))
    assert len(calls) == 1
    assert all(p.read_bytes() == b"valid" for p in outputs)
    record, = cache.glob("*.json")
    payload, reason = stage_cache.load_stage_with_reason(record, record.stem)
    assert payload and reason is None
    cached = Path(payload["paths"][0])
    stamp = cached.stat()
    cached.write_bytes(b"wrong")
    os.utime(cached, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    assert stage_cache.load_stage_with_reason(record, record.stem) == (None, "output_changed")
    assert get(4).read_bytes() == get(5).read_bytes() == b"valid"
    assert len(calls) == 2
    assert not list(cache.glob("*.tmp.mp4"))
