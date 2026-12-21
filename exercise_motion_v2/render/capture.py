"""Edge module: headless-Chromium capture of the v2 viewer (needs a three.module.js path, e.g. the legacy preview/three.module.0.169.0.js). The only render code that does I/O.

Writes ``<out>/<view><cursor>.png`` for every view and cursor plus ``manifest.json`` mapping
each image name to its sha256 and the cursor used. Run one payload at a time; no GPU is needed
(software WebGL flags are kept only to match the legacy launcher).
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from exercise_motion_v2.render.page import build_page
from exercise_motion_v2.render.sampler import phase_cursors

VIEW_NAMES = ("front", "side", "top")
LAUNCH_ARGS = ["--allow-file-access-from-files", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"]


def capture_jobs(count: int, wrap: bool, phases: int = 4) -> list[tuple[str, float]]:
    """(view, cursor) for every view at the phase and seam cursors."""
    cursors = phase_cursors(count, wrap, phases)
    return [(view, cursor) for view in VIEW_NAMES for cursor in cursors]


def image_name(view: str, cursor: float) -> str:
    return f"{view}{int(round(cursor * 1000)):06d}.png"


def capture(payload: dict, out_dir: Path, three_module_path: Path, phases: int = 4) -> dict[str, dict]:
    """Render every capture job; return and persist the hash manifest."""
    from playwright.sync_api import sync_playwright  # edge-only dependency

    out_dir.mkdir(parents=True, exist_ok=True)
    page_path = out_dir / "index.html"
    page_path.write_text(build_page(payload, three_module_path.resolve().as_uri()), encoding="utf-8")
    count, wrap = len(payload["frames"]), payload.get("loop", {}).get("enabled", True)
    manifest: dict[str, dict] = {}
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, args=LAUNCH_ARGS)
        page = browser.new_page(viewport={"width": 600, "height": 640})
        page.goto(page_path.as_uri())
        page.wait_for_function("document.title === 'ready'", timeout=60000)
        for view, cursor in capture_jobs(count, wrap, phases):
            page.evaluate("([view, cursor]) => window.exerciseMotionAutomation.renderFrame(0, {view, cursor})", [view, cursor])
            png = page.locator("#c").screenshot()
            name = image_name(view, cursor)
            (out_dir / name).write_bytes(png)
            manifest[name] = {"sha256": hashlib.sha256(png).hexdigest(), "view": view, "cursor": cursor}
        browser.close()
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=1, sort_keys=True))
    return manifest
