import subprocess

from exercise_motion_v2 import resources
from exercise_motion_v2.reconstruct import observe


def test_second_run_reuses_cut_and_detection(tmp_path, monkeypatch):
    monkeypatch.setenv("MWA_MOTION_CACHE", str(tmp_path / "cache"))
    monkeypatch.setattr(resources, "free_mib", lambda card: None)  # no model runs: never wait for a real card
    video = tmp_path / "source.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=64x64:rate=10:duration=1",
                    str(video)], check=True)

    class Nobody:
        keypoints, boxes = None, []

    monkeypatch.setattr(observe, "_detector", lambda model: lambda images, verbose: [Nobody() for _ in images])
    first, clock, _ = observe.cut_window(video, 0.0, 0.0, tmp_path / "a" / "clip.mp4")
    record = observe.detect_pose(first, clock, tmp_path / "a" / "pose.json", model="m")

    def rerun(*args, **kwargs):
        raise AssertionError("work was repeated")

    monkeypatch.setattr(observe, "_detector", rerun)
    monkeypatch.setattr(observe, "_probe", rerun)
    second, clock2, _ = observe.cut_window(video, 0.0, 0.0, tmp_path / "b" / "clip.mp4")
    again = observe.detect_pose(second, clock2, tmp_path / "b" / "pose.json", model="m")
    assert second.read_bytes() == first.read_bytes()
    assert again.read_bytes() == record.read_bytes()
