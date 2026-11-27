"""Regression coverage for preview automation anchor state across consecutive bakes.

``applyAutomationSettings`` must recompute every anchor derived from the bake
options.  Otherwise an export can inherit a vertical-movement / hand-support /
root anchor classified under the previous page state, which makes consecutive
``bakeLoop`` calls order-dependent and can silently stabilize motion that was
requested with ``fixedRoot=False``.
"""

from __future__ import annotations

import math
from pathlib import Path

import pytest

from exercise_motion_pkg.models import MotionClip, MotionFrame
from exercise_motion_pkg.preview import write_preview_html


PRODUCTION_AUTOMATION_OPTIONS = {
    "fixedRoot": False,
    "autoWorldAlignment": True,
    "lockYDrift": False,
    "lockPlantedFeet": False,
    "lockPlantedHands": False,
    "sceneInverted": False,
    "cameraYawDegrees": 0.0,
    "cameraPitchDegrees": 0.0,
    "playbackSpeed": 1.0,
    "modelRotationXDegrees": 0.0,
    "modelRotationYDegrees": 0.0,
    "modelRotationZDegrees": 0.0,
}


def _build_unlocked_travel_squat_clip() -> MotionClip:
    """Travel plus a small squat.

    Under the page-default ``fixedRoot=True`` the root translation is removed,
    so the vertical squat dominates and a vertical-movement anchor is created.
    Under the requested ``fixedRoot=False`` the horizontal travel dominates, so
    no vertical anchor may be created.  That difference is exactly the stale
    anchor leak: an export that requests ``False`` but inherits the anchors of
    a preceding ``True`` bake collapses the travel.
    """

    joint_names = ["pelvis", "head", "left_foot", "right_foot", "left_hand", "right_hand"]
    frames: list[MotionFrame] = []
    fps = 10.0
    for index in range(151):
        phase = (index % 30) / 30.0 * math.tau
        pelvis_x = 0.0018 * index
        pelvis_y = 1.0 + 0.08 * math.cos(phase)
        frames.append(
            MotionFrame(
                time_sec=index / fps,
                source_frame_index=index,
                inference_frame_index=index,
                joints={
                    "pelvis": (pelvis_x, pelvis_y, 0.0),
                    "head": (pelvis_x, pelvis_y + 0.6, 0.0),
                    "left_foot": (-0.12 + pelvis_x, 0.05, -0.05),
                    "right_foot": (0.12 + pelvis_x, 0.05, -0.05),
                    "left_hand": (-0.2 + pelvis_x, pelvis_y + 0.15, 0.08),
                    "right_hand": (0.2 + pelvis_x, pelvis_y + 0.15, 0.08),
                },
            )
        )
    return MotionClip(
        fps=fps,
        joint_names=joint_names,
        frames=frames,
        metadata={
            "structuralRefinement": {
                "strategy": "source_preserving_structural_refinement",
            },
        },
    )


def _pelvis_steps(points: list[tuple[float, float, float]]) -> list[float]:
    return [math.dist(points[index], points[index + 1]) for index in range(len(points) - 1)]


def _max_pelvis_step_error(payload: dict[str, object], clip: MotionClip) -> float:
    source_start = payload["loop"]["sourceStartFrame"]
    source_end = payload["loop"]["sourceEndFrame"]
    assert isinstance(source_start, int) and isinstance(source_end, int)
    source_steps = _pelvis_steps(
        [frame.joints["pelvis"] for frame in clip.frames[source_start:source_end + 1]]
    )
    baked_steps = _pelvis_steps(
        [tuple(frame["joints"]["pelvis"]) for frame in payload["frames"]]
    )
    assert len(source_steps) == len(baked_steps) >= 1
    return max(abs(source - baked) for source, baked in zip(source_steps, baked_steps))


def _max_joint_coordinate_difference(left: dict[str, object], right: dict[str, object]) -> float:
    left_frames = left["frames"]
    right_frames = right["frames"]
    assert len(left_frames) == len(right_frames)
    difference = 0.0
    for left_frame, right_frame in zip(left_frames, right_frames):
        for joint_name, left_point in left_frame["joints"].items():
            right_point = right_frame["joints"][joint_name]
            difference = max(
                difference,
                *(abs(float(a) - float(b)) for a, b in zip(left_point, right_point)),
            )
    return difference


def _pelvis_horizontal_path_length(payload: dict[str, object]) -> float:
    points = [frame["joints"]["pelvis"] for frame in payload["frames"]]
    return sum(
        math.hypot(
            float(points[index + 1][0]) - float(points[index][0]),
            float(points[index + 1][2]) - float(points[index][2]),
        )
        for index in range(len(points) - 1)
    )


def test_preview_consecutive_bakes_honor_current_fixed_root_and_preserve_source_motion(
    tmp_path: Path,
) -> None:
    playwright_module = pytest.importorskip("playwright.sync_api")
    from exercise_motion_pkg.bake_and_rank import launch_chromium_browser

    clip = _build_unlocked_travel_squat_clip()
    html_path = tmp_path / "anchor-state-preview.html"
    write_preview_html(html_path, clip, title="anchor-state")

    options = dict(PRODUCTION_AUTOMATION_OPTIONS)
    root_locked_options = {**options, "fixedRoot": True}
    hands_locked_options = {**options, "lockPlantedHands": True}

    def bake(page: object, loop_index: int, bake_options: dict[str, object]) -> dict[str, object]:
        return page.evaluate(
            "({ loopIndex, options }) => "
            "window.exerciseMotionAutomation.bakeLoop(loopIndex, options)",
            {"loopIndex": loop_index, "options": bake_options},
        )

    with playwright_module.sync_playwright() as playwright:
        browser = launch_chromium_browser(playwright)
        try:
            # Production order: full-clip parent first, then the selected loop.
            page = browser.new_page(viewport={"width": 960, "height": 540})
            page.goto(html_path.resolve().as_uri())
            page.wait_for_function("() => window.exerciseMotionAutomation != null")
            assert page.evaluate("() => document.getElementById('fixedRoot').checked") is True

            full_clip_first = bake(page, -1, options)
            loop_first_page_loop = bake(page, 0, options)
            root_locked = bake(page, -1, root_locked_options)
            full_clip_after_root_lock = bake(page, -1, options)
            hands_locked = bake(page, -1, hands_locked_options)
            full_clip_after_hands = bake(page, -1, options)
            loop_after_full_history = bake(page, 0, options)
            page.close()

            # Reversed order on a fresh page: loop first, full clip afterwards.
            page = browser.new_page(viewport={"width": 960, "height": 540})
            page.goto(html_path.resolve().as_uri())
            page.wait_for_function("() => window.exerciseMotionAutomation != null")
            loop_first = bake(page, 0, options)
            full_clip_after_loop_first = bake(page, -1, options)
            page.close()
        finally:
            browser.close()

    assert full_clip_first["selectedPreviewSettings"]["fixedRoot"] is False
    assert root_locked["selectedPreviewSettings"]["fixedRoot"] is True
    assert full_clip_after_root_lock["selectedPreviewSettings"]["fixedRoot"] is False
    assert hands_locked["selectedPreviewSettings"]["lockPlantedHands"] is True
    assert full_clip_after_hands["selectedPreviewSettings"]["lockPlantedHands"] is False

    # fixedRoot=False must export source motion.  The stale vertical anchor
    # collapsed this horizontal travel to ~0 before the anchor recompute.
    tolerance = 1e-6
    assert _max_pelvis_step_error(full_clip_first, clip) < tolerance
    assert _max_pelvis_step_error(full_clip_after_root_lock, clip) < tolerance
    assert _max_pelvis_step_error(full_clip_after_hands, clip) < tolerance
    assert _max_pelvis_step_error(full_clip_after_loop_first, clip) < tolerance

    # Order independence: the full clip is identical whether baked before or
    # after a loop, and after fixedRoot/hand-lock bakes.
    assert _max_joint_coordinate_difference(full_clip_first, full_clip_after_root_lock) < 1e-9
    assert _max_joint_coordinate_difference(full_clip_first, full_clip_after_hands) < 1e-9
    assert _max_joint_coordinate_difference(full_clip_first, full_clip_after_loop_first) < 1e-9
    assert _max_joint_coordinate_difference(loop_first, loop_first_page_loop) < 1e-9
    assert _max_joint_coordinate_difference(loop_first, loop_after_full_history) < 1e-9

    # The root anchor must still engage when fixedRoot=True, and the hand
    # anchor must still engage when planted hands are locked; neither may leak
    # into the next bake.
    unconstrained_horizontal_path = _pelvis_horizontal_path_length(full_clip_first)
    root_locked_horizontal_path = _pelvis_horizontal_path_length(root_locked)
    assert unconstrained_horizontal_path > 0.2
    assert root_locked_horizontal_path < unconstrained_horizontal_path * 0.05
    assert _max_joint_coordinate_difference(full_clip_first, root_locked) > 1e-3
    assert _max_joint_coordinate_difference(full_clip_first, hands_locked) > 1e-3
