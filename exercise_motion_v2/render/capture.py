"""Capture the production review scene and optionally compare every decoded pixel with Phase 9."""
from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path

from .legacy import VIEWS, review_images
from .sampler import phase_cursors


def capture_jobs(count: int, wrap: bool, phases: int = 4) -> list[tuple[str, float]]:
    cursors = phase_cursors(count, wrap, phases)
    return [(view, cursor) for view in VIEWS for cursor in cursors]


def image_name(view: str, cursor: float) -> str:
    return f"{view}{int(round(cursor * 1000)):06d}.png"


def capture(payload: dict, out_dir: Path, three_module_path: Path, phases: int = 4, *,
            reference: Path | None = None, all_frames: bool = False) -> dict[str, dict]:
    """With a reference, require the full Phase 9 clock and exact RGBA, including both repeated keys."""
    from PIL import Image

    count = len(payload["frames"])
    wrap = payload.get("loop", {}).get("enabled", True)
    expected = None
    if reference is None and not all_frames:
        cursors = phase_cursors(count, wrap, phases)
    else:
        expected = json.loads(reference.read_text()) if reference is not None else None
        cursors = list(range(count))
        if wrap:
            cursors += [count - .75, count - .5, count - .25, count - .1, 0, 1]
        if expected is not None and (not wrap or expected["cursors"] != cursors):
            raise ValueError("Phase 9 playback clock differs from candidate")
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest, hashes = {}, {}
    for view, index, png in review_images(payload, out_dir, three_module_path, cursors):
        cursor = cursors[index]
        key = f"{view}{index:02}"
        name = f"{key}.png" if expected is not None or all_frames else image_name(view, cursor)
        (out_dir / name).write_bytes(png)
        with Image.open(io.BytesIO(png)) as image:
            if image.mode != "RGBA" or image.size != (560, 520):
                raise ValueError(f"Unexpected review buffer: {image.mode} {image.size}")
            hashes[key] = hashlib.sha256(image.tobytes()).hexdigest()
        manifest[name] = {"sha256": hashlib.sha256(png).hexdigest(), "view": view, "cursor": cursor}
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=1, sort_keys=True))
    (out_dir / "images.json").write_text(json.dumps(dict(cursors=cursors, hashes=hashes)))
    required = {f"{view}{i:02}" for view in VIEWS for i in range(len(cursors))}
    if set(hashes) != required:
        raise ValueError("incomplete three-view playback")
    if all_frames and wrap:
        for view in VIEWS:
            for i in (0, 1):
                if hashes[f"{view}{i:02}"] != hashes[f"{view}{count + 4 + i:02}"]:
                    raise ValueError(f"{view} playback changed after wrap")
    if expected is not None and hashes != expected["hashes"]:
        different = [k for k in hashes.keys() | expected["hashes"].keys() if hashes.get(k) != expected["hashes"].get(k)]
        raise ValueError(f"{len(different)} Phase 9 pixel mismatches, first: {sorted(different)[:3]}")
    return manifest
