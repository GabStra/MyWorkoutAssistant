"""Opt-in review edge. Use the same shaded Three.js scene and browser API as legacy QA."""
from __future__ import annotations

import base64
import re
from pathlib import Path

import numpy as np

# Drawn hand: half its width along the handle, the finger thickness round it, and how far a contact may sit
# from a handle and still grip it.
FIST_HALF_M, FINGER_M, FIST_REACH_M = .038, .015, .04
# Theme colours (shared/Theme.kt), opaque. Orange is the figure's and its hands' alone; plates and bench pads
# use MediumDarkGray, shafts, cables and supports MediumGray. The legacy player is read-only, so its generated page is recoloured here.
ROLE_COLORS = ("{ grip: 0x5a5a5a, weight: 0x3c3c3c, frame: 0x5a5a5a, pad: 0x3c3c3c, cable: 0x5a5a5a, "
               "hand: 0xfe6a07 }")
INFERRED_COLORS = ("0xffb347", "0x3c3c3c")
VIEWS = {"front": (90, 0), "side": (0, 0), "top": (0, 90)}


def with_fists(payload: dict) -> dict:
    """A drawing-only copy of the payload with a fist closed round every handle a hand holds.

    The shared player draws each hand as a flat stub from wrist to hand tip. The fist is added to the held
    object's parts, so it follows the handle through playback; exports and gates never see it."""
    constraints = payload.get("equipmentConstraints") or {}
    scene = constraints.get("scene") or {}
    objects = []
    for item in scene.get("objects", []):
        fists = []
        for hand, point in item.get("contacts", {}).items():
            held = []
            for part in item["parts"]:
                if part.get("role") != "grip":
                    continue
                start, end = np.asarray(part["start"], float), np.asarray(part["end"], float)
                length = float(np.linalg.norm(end - start))
                if length < 1e-6:
                    continue
                axis = (end - start) / length
                along = float(np.clip((np.asarray(point, float) - start) @ axis, 0.0, length))
                distance = float(np.linalg.norm(start + along * axis - point))
                held.append((distance, axis, float(part["radius"])))
            if not held or not hand.endswith("_hand"):
                continue
            distance, axis, radius = min(held, key=lambda candidate: candidate[0])
            if distance > FIST_REACH_M:  # a goblet hold under a weight head is not a handle
                continue
            reach = axis * FIST_HALF_M
            fists.append(dict(shape="cylinder", role="hand", start=(np.asarray(point) - reach).tolist(),
                              end=(np.asarray(point) + reach).tolist(), radius=radius + FINGER_M))
        objects.append(dict(item, parts=[*item["parts"], *fists]) if fists else item)
    if not objects:
        return payload
    return dict(payload, equipmentConstraints=dict(constraints, scene=dict(scene, objects=objects)))


def themed(page: str) -> str:
    """The player page with equipment in the theme colours; refuses a player whose palette cannot be found."""
    page, found = re.subn(r"(const colorByRole = )\{\{?[^{}]*\}\}?", lambda match: match[1] + ROLE_COLORS, page)
    if found != 1:
        raise RuntimeError("player equipment palette not found")
    return page.replace(*INFERRED_COLORS)


def review_images(payload: dict, directory: Path, three_module_path: Path, cursors: list[float]):
    """Yield PNGs in playback order, preserving repeated keys on either side of wrap."""
    from playwright.sync_api import sync_playwright
    from exercise_motion_pkg.bake_and_rank import launch_chromium_browser, render_baked_wear_frames_with_playwright
    from exercise_motion_pkg.preview import write_baked_preview_html

    payload = with_fists(payload)
    html = directory.resolve() / "index.html"
    write_baked_preview_html(html, payload, three_module_path=three_module_path.resolve())
    html.write_text(themed(html.read_text(encoding="utf-8")), encoding="utf-8")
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
