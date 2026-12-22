"""Downloads: one shared video-only cache, never a partial file, one failure per video."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from exercise_motion_v2.discovery import edge
from exercise_motion_v2.discovery.model import ClientError


def test_download_is_shared_video_only_and_never_keeps_a_partial_file(tmp_path, monkeypatch):
    monkeypatch.setenv("MWA_MOTION_CACHE", str(tmp_path / "cache"))
    calls, broken = [], {"bad"}

    def yt_dlp(cmd, timeout_s):
        video_id = cmd[-1].rsplit("=", 1)[1]
        calls.append(cmd)
        Path(cmd[cmd.index("-o") + 1].replace("%(ext)s", "mp4")).write_bytes(video_id.encode())
        if video_id in broken:
            raise ClientError("yt-dlp failed")
        return b""

    monkeypatch.setattr(edge, "_run", yt_dlp)
    with ThreadPoolExecutor(2) as pool:
        first, second = pool.map(lambda run: edge.download("good", tmp_path / run), ("one", "two"))
    assert first.read_bytes() == second.read_bytes() == b"good" and len(calls) == 1
    assert calls[0][calls[0].index("-f") + 1].startswith("bv[") and "+ba" not in " ".join(calls[0])

    with pytest.raises(ClientError):
        edge.download("bad", tmp_path / "one")
    assert not list(tmp_path.rglob("bad*.mp4"))
    broken.clear()
    assert edge.download("bad", tmp_path / "one").read_bytes() == b"bad"
