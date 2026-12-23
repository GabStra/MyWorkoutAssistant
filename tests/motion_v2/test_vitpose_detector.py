import hashlib
import json
import subprocess
from types import SimpleNamespace

import numpy as np
import torch

from exercise_motion_v2.reconstruct import observe, vitpose


def test_record_takes_joints_from_vitpose_and_names_it(tmp_path, monkeypatch):
    monkeypatch.setenv("MWA_MOTION_CACHE", str(tmp_path / "cache"))
    video = tmp_path / "source.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=64x32:rate=10:duration=1",
                    str(video)], check=True)
    loaded, provenance = [], {"detectorCheckpointSha256": "a" * 64}

    class Boxes(SimpleNamespace):
        def __len__(self):
            return 1

    person = SimpleNamespace(boxes=Boxes(xyxy=torch.tensor([[8.0, 4.0, 56.0, 28.0]])), keypoints=None)

    def detector(model):
        loaded.append(model)
        return lambda images, verbose: [person for _ in images]

    def infer(frames, boxes):
        assert frames.shape[1:] == (32, 64, 3) and boxes[:, 0].tolist() == list(range(len(frames)))
        keypoints = np.tile([16.0, 8.0, 0.9], (len(boxes), 17, 1))
        keypoints[:, 15, 2] = 0.1  # an unseen ankle stays out of the record
        return keypoints

    monkeypatch.setattr(observe, "_detector", detector)
    monkeypatch.setattr(vitpose, "_infer", infer)
    monkeypatch.setattr(vitpose, "provenance", lambda: provenance)
    clip, clock, _ = observe.cut_window(video, 0.0, 0.0, tmp_path / "a" / "clip.mp4")
    out = observe.detect_pose(clip, clock, tmp_path / "a" / "pose.json", model=vitpose.MODEL)
    record = json.loads(out.read_text())
    frame = record["pose"]["frames"][0]
    assert set(loaded) == {vitpose.BOX_MODEL}
    assert record["detectorModel"] == vitpose.MODEL
    assert record["detectorCheckpointSha256"] == "a" * 64
    assert frame["joints"]["left_hip"] == [0.25, 0.25] and "left_ankle" not in frame["joints"]

    # another checkpoint must not reuse this record, neither in place nor from the shared cache
    provenance = {"detectorCheckpointSha256": "b" * 64}
    for target in (out, tmp_path / "b" / "pose.json"):
        observe.detect_pose(clip, clock, target, model=vitpose.MODEL)
        assert json.loads(target.read_text())["detectorCheckpointSha256"] == "b" * 64


def test_box_model_is_identified_where_yolo_finds_it_not_in_the_working_folder(tmp_path, monkeypatch):
    from ultralytics.utils import downloads

    weights = tmp_path / "weights" / vitpose.BOX_MODEL
    weights.parent.mkdir()
    weights.write_bytes(b"box weights")
    monkeypatch.chdir(tmp_path)  # no weights here
    monkeypatch.setenv("MWA_MOTION_CACHE", str(tmp_path / "cache"))
    monkeypatch.setattr(downloads, "attempt_download_asset", lambda name: str(weights))
    monkeypatch.setattr(vitpose.subprocess, "run",
                        lambda command, **_: SimpleNamespace(stdout="sha256:image" if "inspect" in command
                                                             else "c" * 64 + "  checkpoint\n"))
    vitpose.provenance.cache_clear()
    try:
        assert vitpose.provenance()["boxModelSha256"] == hashlib.sha256(b"box weights").hexdigest()
    finally:
        vitpose.provenance.cache_clear()
