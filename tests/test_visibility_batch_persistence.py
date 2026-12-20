import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from contextvars import ContextVar
from threading import Event
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from exercise_motion_pkg import body_support_observation as support


@pytest.mark.parametrize("workers", [1, 3])
def test_visibility_checkpoints_completed_batches_while_last_request_is_blocked(
    tmp_path, monkeypatch, workers,
):
    video = tmp_path / "source.mp4"
    video.write_bytes(b"visibility fixture")
    digest = hashlib.sha256(video.read_bytes()).hexdigest()
    monkeypatch.setenv("EXERCISE_MOTION_BODY_SUPPORT_CACHE_DIR", str(tmp_path / "global"))
    monkeypatch.setattr(cv2, "VideoCapture", lambda _: SimpleNamespace(
        get=lambda prop: 10 if prop == cv2.CAP_PROP_FPS else 12,
        set=lambda *_: None, read=lambda: (True, np.zeros((120, 160, 3), np.uint8)),
        release=lambda: None,
    ))
    samples = [{
        "sampleId": f"knee-{i}", "side": "left", "landmark": "knee", "point": [.5, .5],
        "jointName": "left_knee", "contactState": "direct_contact", "surface": "bench",
        "sourceFrameIndex": i, "sourcePoseFrameIndex": i, "sourceFps": 10., "sourceTimeSec": i / 10.,
    } for i in range(12)]
    source = {"sourceVideoSha256": digest}
    timeline = {**source, "sourceClock": "video_frame_zero_seconds", "status": "observed", "samples": samples}
    cache = tmp_path / "review"
    blocked, persisted, release = Event(), Event(), Event()
    store = support._store_content_batch_cache

    def record_store(path, directory, identity, checkpoint):
        store(path, directory, identity, checkpoint)
        if identity["batchIndex"] == 1:
            persisted.set()

    monkeypatch.setattr(support, "_store_content_batch_cache", record_store)

    deadline = ContextVar("review_deadline")

    class Reviewer:
        settings = SimpleNamespace(llama_cpp_parallel=workers)
        source_review_identity = {"provider": "fixture", "reviewProtocolVersion": 1}

        def review(self, *, frame_paths, response_schema, **kwargs):
            assert deadline.get() == 123
            index = int(frame_paths[0].stem.rsplit("-", 1)[1])
            if index == 2:
                blocked.set()
            if index == 2 or (index == 0 and workers > 1):
                assert release.wait(10)
            return json.dumps(dict.fromkeys(response_schema["properties"], "visible"))

    def observe():
        deadline.set(123)
        return support.observe_nonfoot_contact_visibility(
            video, source, source, Reviewer().review, cache, contact_timeline=timeline,
        )

    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(observe)
        try:
            assert blocked.wait(5)
            assert persisted.wait(2)
            checkpoints = [json.loads(p.read_text()) for p in cache.glob("*-vis-batch-*.json")]
            assert sorted(c["batchIndex"] for c in checkpoints) == ([0, 1] if workers == 1 else [1])
            assert not future.done()
        finally:
            release.set()
        result = future.result()

    assert result["complete"]
    assert [row["sampleId"] for row in result["samples"]] == [row["sampleId"] for row in samples]
    assert [batch["sampleIds"][0] for batch in json.loads(result["rawResponse"])] == [
        "knee-0", "knee-4", "knee-8",
    ]
