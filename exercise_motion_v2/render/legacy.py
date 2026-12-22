"""Opt-in review edge. Use the same shaded Three.js scene and browser API as legacy QA."""
from __future__ import annotations

import base64
from pathlib import Path

VIEWS = {"front": (90, 0), "side": (0, 0), "top": (0, 90)}


def review_images(payload: dict, directory: Path, three_module_path: Path, cursors: list[float]):
    """Yield PNGs in playback order, preserving repeated keys on either side of wrap."""
    from playwright.sync_api import sync_playwright
    from exercise_motion_pkg.bake_and_rank import launch_chromium_browser, render_baked_wear_frames_with_playwright
    from exercise_motion_pkg.preview import write_baked_preview_html

    html = directory.resolve() / "index.html"
    write_baked_preview_html(html, payload, three_module_path=three_module_path.resolve())
    with sync_playwright() as pw:
        browser = launch_chromium_browser(pw)
        try:
            page = browser.new_page(viewport={"width": 560, "height": 520}, device_scale_factor=1)
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(html.as_uri(), wait_until="networkidle")
            page.wait_for_function("() => window.exerciseMotionAutomation != null")
            for view, (yaw, pitch) in VIEWS.items():
                urls = render_baked_wear_frames_with_playwright(
                    page, export_payload=payload, frame_indices=cursors,
                    options=dict(cameraYawDegrees=yaw, cameraPitchDegrees=pitch, vlmReviewStyle=True))
                if errors:
                    raise RuntimeError(f"{view} playback errors: {errors}")
                for index, url in enumerate(urls):
                    yield view, index, base64.b64decode(url.split(",", 1)[1], validate=True)
        finally:
            browser.close()
