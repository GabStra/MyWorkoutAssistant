"""Focused regression for joint-targeted production review framing.

The production preview used to frame the whole body, so foot evidence had to be
cropped with colour clustering that could select a hand.  The ``focusJoint``
render option must instead frame the *actual rendered* target-foot mesh using
real projected skeleton identity, keep the complete foot/ankle/adjoining shin
inside the frame, and never include the opposite foot or a hand.
"""

from __future__ import annotations

import math
from pathlib import Path

import pytest

from exercise_motion_pkg.models import MotionClip, MotionFrame
from exercise_motion_pkg.preview import write_preview_html


def _standing_figure() -> dict[str, tuple[float, float, float]]:
    return {
        "pelvis": (0.0, 1.0, 0.0), "neck": (0.0, 1.5, 0.0), "head": (0.0, 1.7, 0.0),
        "spine1": (0.0, 1.1, 0.0), "spine2": (0.0, 1.25, 0.0), "spine3": (0.0, 1.38, 0.0),
        "left_hip": (-0.1, 0.95, 0.0), "right_hip": (0.1, 0.95, 0.0),
        "left_knee": (-0.11, 0.5, 0.02), "right_knee": (0.11, 0.5, 0.02),
        "left_ankle": (-0.115, 0.08, 0.0), "right_ankle": (0.115, 0.08, 0.0),
        "left_foot": (-0.115, 0.03, -0.16), "right_foot": (0.115, 0.03, -0.16),
        "left_shoulder": (-0.2, 1.4, 0.0), "right_shoulder": (0.2, 1.4, 0.0),
        "left_elbow": (-0.32, 1.18, 0.0), "right_elbow": (0.32, 1.18, 0.0),
        "left_wrist": (-0.42, 0.98, 0.0), "right_wrist": (0.42, 0.98, 0.0),
        "left_hand": (-0.47, 0.92, 0.0), "right_hand": (0.47, 0.92, 0.0),
        "left_collar": (-0.09, 1.44, 0.0), "right_collar": (0.09, 1.44, 0.0),
    }


def _build_clip(frame_count: int = 3) -> MotionClip:
    joints = _standing_figure()
    frames = [
        MotionFrame(
            time_sec=index / 10.0,
            source_frame_index=index,
            inference_frame_index=index,
            joints={name: tuple(point) for name, point in joints.items()},
        )
        for index in range(frame_count)
    ]
    return MotionClip(fps=10.0, joint_names=list(joints), frames=frames, metadata={})


def _projection_problems(meta: dict, side: str) -> list[str]:
    problems: list[str] = []
    if meta.get("targetSide") != side:
        problems.append(f"targetSide={meta.get('targetSide')}")
    if meta.get("footMeshVertexCount", 0) <= 0:
        problems.append("no rendered foot mesh vertices")
    if not meta.get("footBoxInsideFrame"):
        problems.append(f"foot mesh box clipped {meta.get('footMeshBoxNdc')}")
    if meta.get("footEdgeMarginNdc", 0.0) < 0.05:
        problems.append(f"foot edge margin {meta.get('footEdgeMarginNdc')}")
    if not meta.get("bboxInsideFrame"):
        problems.append(f"foot+shin box clipped {meta.get('regionBoxNdc')}")
    counts = meta.get("nearestJointCounts", {})
    other = "right" if side == "left" else "left"
    if any(name.startswith(other + "_") for name in counts):
        problems.append(f"opposite-side vertices {counts}")
    if any("hand" in name or "wrist" in name for name in counts):
        problems.append(f"hand vertices {counts}")
    if not counts or not all(name.startswith(side + "_") for name in counts):
        problems.append(f"unexpected nearest joints {counts}")
    for joint in (f"{side}_ankle", f"{side}_foot"):
        ndc = meta.get("jointNdc", {}).get(joint)
        if not ndc or abs(ndc[0]) > 0.85 or abs(ndc[1]) > 0.85:
            problems.append(f"{joint} outside focus frame {ndc}")
    return problems


def test_focus_joint_frames_actual_rendered_foot_mesh(tmp_path: Path) -> None:
    playwright_module = pytest.importorskip("playwright.sync_api")
    from exercise_motion_pkg.bake_and_rank import launch_chromium_browser

    html_path = tmp_path / "foot-focus-preview.html"
    write_preview_html(html_path, _build_clip(), title="foot-focus")
    options = {
        "fixedRoot": False,
        "autoWorldAlignment": False,
        "cameraYawDegrees": 0.0,
        "cameraPitchDegrees": 0.0,
    }

    with playwright_module.sync_playwright() as playwright:
        browser = launch_chromium_browser(playwright)
        try:
            page = browser.new_page(viewport={"width": 800, "height": 800})
            page.goto(html_path.resolve().as_uri())
            page.wait_for_function(
                "() => window.exerciseMotionAutomation"
                " && window.exerciseMotionAutomation.bakeLoop",
                timeout=30000,
            )
            baked = page.evaluate(
                "(options) => window.exerciseMotionAutomation.bakeLoop(-1, options)",
                options,
            )
            # No focus option -> ordinary full-body framing, no focus evidence.
            page.evaluate(
                "(a) => window.exerciseMotionAutomation.renderBakedWearFrame("
                "a.payload, a.frame, a.options)",
                {"payload": baked, "frame": 0, "options": dict(options)},
            )
            assert page.evaluate(
                "() => window.exerciseMotionAutomation.getBakedWearFocusProjection()"
            ) is None

            projections = {}
            for side in ("left", "right"):
                page.evaluate(
                    "(a) => window.exerciseMotionAutomation.renderBakedWearFrame("
                    "a.payload, a.frame, a.options)",
                    {
                        "payload": baked,
                        "frame": 0,
                        "options": {**options, "focusJoint": f"{side}_foot"},
                    },
                )
                projections[side] = page.evaluate(
                    "() => window.exerciseMotionAutomation.getBakedWearFocusProjection()"
                )
            page.close()
        finally:
            browser.close()

    for side, meta in projections.items():
        assert meta is not None
        assert _projection_problems(meta, side) == []

    # Real projected identity: each target region is nearest its own ankle.
    for side in ("left", "right"):
        meta = projections[side]
        centroid = meta["regionCentroidWorld"]
        own = meta["jointWorld"][f"{side}_ankle"]
        other = meta["jointWorld"]["right_ankle" if side == "left" else "left_ankle"]
        assert math.dist(centroid, own) < math.dist(centroid, other)
    # The two framed foot regions are distinct.
    assert math.dist(
        projections["left"]["regionCentroidWorld"],
        projections["right"]["regionCentroidWorld"],
    ) > 0.02
