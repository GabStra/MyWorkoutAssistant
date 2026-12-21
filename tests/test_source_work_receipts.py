import os
import threading
import time

import pytest

from exercise_motion_pkg import source_work_receipts as swr


def test_claim_is_exclusive_across_threads_and_released(tmp_path):
    order, lock = [], threading.Lock()

    def worker(name):
        with swr.stage_claim(tmp_path, "k", poll_seconds=0.01):
            with lock:
                order.append(f"in-{name}")
            time.sleep(0.05)
            with lock:
                order.append(f"out-{name}")

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(3)]
    [t.start() for t in threads]; [t.join() for t in threads]
    assert all(order[i].startswith("in") and order[i + 1].startswith("out") for i in range(0, 6, 2))
    assert not (tmp_path / "k.claim").exists()


def test_dead_owner_claim_is_recovered(tmp_path):
    (tmp_path / "k.claim").write_text('{"pid": 2147483000, "host": "%s"}' % __import__("socket").gethostname())
    with swr.stage_claim(tmp_path, "k", poll_seconds=0.01):
        pass
    assert not (tmp_path / "k.claim").exists()


def test_bundle_is_hash_checked_immutable_and_damage_invalidates(tmp_path):
    source = tmp_path / "a.bin"; source.write_bytes(b"cut")
    root = tmp_path / "bundles"
    assert swr.load_bundle(root, "k") is None
    assert swr.publish_bundle(root, "k", {"input/a.bin": source}, {"x": 1})
    directory, manifest = swr.load_bundle(root, "k")
    assert manifest["meta"] == {"x": 1} and (directory / "input/a.bin").read_bytes() == b"cut"
    source.write_bytes(b"changed")
    assert swr.publish_bundle(root, "k", {"input/a.bin": source}, {"x": 2})  # existing valid kept
    assert swr.load_bundle(root, "k")[1]["meta"] == {"x": 1}
    (directory / "input/a.bin").write_bytes(b"damaged")
    assert swr.load_bundle(root, "k") is None  # only dependent work invalidated
    assert swr.publish_bundle(root, "k", {"input/a.bin": source}, {"x": 3})
    assert swr.load_bundle(root, "k")[1]["meta"] == {"x": 3}
    assert swr.publish_bundle(root, "other", {"missing": tmp_path / "nope"}, {}) is None
    assert not [p for p in root.iterdir() if p.name.startswith(".staging")]


def test_disposition_requires_stable_status_and_matching_fingerprint(tmp_path):
    swr.write_disposition(tmp_path, "cut", status="evidence_exhausted", reason="endpoint_inconclusive",
                          fingerprint="fp1", detail={"n": 1})
    assert swr.read_disposition(tmp_path, "cut", fingerprint="fp1")["status"] == "evidence_exhausted"
    assert swr.read_disposition(tmp_path, "cut", fingerprint="fp2") is None  # new evidence reopens
    with pytest.raises(ValueError):
        swr.write_disposition(tmp_path, "cut", status="timed_out", reason="x", fingerprint="fp1")


def test_claim_cannot_be_stolen_during_metadata_write(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    import json
    from exercise_motion_pkg.source_work_receipts import stage_claim

    started, release, contender, entered = (Event() for _ in range(4))
    write = json.dump

    def pause_first_write(value, handle, **kwargs):
        if not started.is_set():
            started.set()
            assert release.wait(5)
        return write(value, handle, **kwargs)

    def acquire(second):
        if second:
            contender.set()
        with stage_claim(tmp_path, "same", poll_seconds=.005):
            if second:
                entered.set()

    monkeypatch.setattr(json, "dump", pause_first_write)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(acquire, False)
        try:
            assert started.wait(5)
            second = pool.submit(acquire, True)
            assert contender.wait(5)
            assert not entered.wait(.2)
        finally:
            release.set()
        first.result(timeout=5)
        second.result(timeout=5)
    assert entered.is_set()
