import copy
import json
from types import SimpleNamespace

import pytest

from exercise_motion_pkg import bake_and_rank as bake
from exercise_motion_pkg.artifact_state import baked_payload_identity


FPS = 3.0


def _frames(start_frame: int, count: int) -> list[dict]:
    return [
        {
            "sourceFrameIndex": start_frame + offset,
            "inferenceFrameIndex": start_frame + offset,
            "sourceTimeSec": (start_frame + offset) / FPS,
            "timeSec": (start_frame + offset) / FPS,
            "joints": {"pelvis": [0.0, float(start_frame + offset), 0.0]},
        }
        for offset in range(count)
    ]


def _full_clip_payload() -> dict:
    frames = _frames(0, 10)
    return {
        "kind": "source_movement",
        "source": "selected_segment.mp4",
        "fps": FPS,
        "frameCount": len(frames),
        "jointNames": ["pelvis"],
        "rootJoint": "pelvis",
        "loop": {
            "enabled": False,
            "sourceStartFrame": 0,
            "sourceEndFrame": 9,
            "sourceStartTimeSec": 0.0,
            "sourceEndTimeSec": 9 / FPS,
        },
        "frames": frames,
    }


def _cycle_payload(full_clip: dict) -> dict:
    frames = copy.deepcopy(full_clip["frames"][2:8])
    return {
        "kind": "source_movement",
        "source": full_clip["source"],
        "fps": FPS,
        "frameCount": len(frames),
        "jointNames": ["pelvis"],
        "rootJoint": "pelvis",
        "loop": {
            "enabled": True,
            "sourceStartFrame": 2,
            "sourceEndFrame": 7,
            "sourceStartTimeSec": 2 / FPS,
            "sourceEndTimeSec": 7 / FPS,
            "startFrame": 0,
            "endFrame": 5,
        },
        "frames": frames,
    }


def _install_bake_fakes(
    monkeypatch,
    *,
    full_clip: dict,
    selected_payload: dict,
    fit_mutation=None,
) -> None:
    class Page:
        def goto(self, *args, **kwargs):
            pass

        def wait_for_function(self, *args):
            pass

        def evaluate(self, script, args=None):
            if args is None:
                return {"motionTuningEnabled": True}
            if args["loopIndex"] == -1:
                return copy.deepcopy(full_clip)
            assert args["explicitFrameRange"] or args["explicitTimeRange"]
            return copy.deepcopy(selected_payload)

    class BrowserContext:
        def __enter__(self):
            return SimpleNamespace(new_page=lambda **kwargs: Page(), close=lambda: None)

        def __exit__(self, *args):
            pass

    def apply_fit(payload, **kwargs):
        fitted = copy.deepcopy(payload)
        if fit_mutation is not None:
            fit_mutation(fitted)
        fitted["controlledMotionFit"] = {"applied": True}
        return fitted, {}

    monkeypatch.setattr(bake, "browser_session", lambda launch: BrowserContext())
    monkeypatch.setattr(
        bake, "stage_preview_for_browser_if_needed", lambda path: (path, None)
    )
    monkeypatch.setattr(
        bake,
        "plan_adaptive_preview_settings_variants",
        lambda **kwargs: [
            {"id": "adaptive-baseline", "label": "Baseline", "options": {}}
        ],
    )
    monkeypatch.setattr(
        bake,
        "select_readable_preview_camera_options",
        lambda payload, options: (options, {}, False),
    )
    monkeypatch.setattr(
        bake,
        "deterministic_post_bake_scene_orientation_correction",
        lambda payload, options: (options, {}, False),
    )
    monkeypatch.setattr(bake, "load_verified_source_pose_reference", lambda *args: None)
    monkeypatch.setattr(bake, "load_baked_source_camera_reference", lambda *args: None)
    monkeypatch.setattr(
        bake, "pre_fit_source_articulation_fidelity_rejection", lambda *args: None
    )
    monkeypatch.setattr(bake, "baked_source_support_evidence", lambda *args, **kwargs: {})
    monkeypatch.setattr(
        bake, "constrain_baked_payload_to_source_articulation", apply_fit
    )
    monkeypatch.setattr(bake, "render_prechecked_baked_artifacts", lambda *args, **kwargs: None)


def test_cycle_selection_bake_retains_actual_full_clip_parent(
    tmp_path, monkeypatch
):
    full_clip = _full_clip_payload()
    _install_bake_fakes(
        monkeypatch,
        full_clip=full_clip,
        selected_payload=_cycle_payload(full_clip),
    )
    workspace = tmp_path / "candidate"
    workspace.mkdir()

    artifacts = bake.bake_preview_loops_with_playwright(
        tmp_path / "preview.html",
        [
            bake.EligibleLoop(
                0,
                {
                    "type": "exact_source_movement_instance",
                    "startFrame": 2,
                    "endFrame": 7,
                    "stopFrameExclusive": 8,
                    "startTimeSec": 2 / FPS,
                    "endTimeSec": 7 / FPS,
                    "durationSec": 5 / FPS,
                },
                5 / FPS,
                2 / FPS,
                7 / FPS,
                artifact_class=bake.CYCLE_SELECTION,
            )
        ],
        workspace,
        6,
    )

    assert len(artifacts) == 1
    evidence = artifacts[0].export_payload["artifactState"]["selectionEvidence"]
    recorded_identity = evidence["fullClipBake"]
    retained_path = bake.retained_full_clip_bake_payload_path(
        workspace, recorded_identity
    )
    assert retained_path.is_file()

    retained = json.loads(retained_path.read_text(encoding="utf-8"))
    assert baked_payload_identity(retained)["contentSha256"] == (
        recorded_identity["contentSha256"]
    )
    assert retained["frames"] == full_clip["frames"]
    assert retained["loop"] == full_clip["loop"]


def test_full_clip_bake_retains_pre_fit_payload_not_fitted_output(
    tmp_path, monkeypatch
):
    full_clip = _full_clip_payload()
    pre_fit_payload = _cycle_payload(full_clip)

    def mutate_fitted_frames(payload):
        payload["frames"][0]["joints"]["pelvis"][1] = 99.0

    _install_bake_fakes(
        monkeypatch,
        full_clip=full_clip,
        selected_payload=pre_fit_payload,
        fit_mutation=mutate_fitted_frames,
    )
    workspace = tmp_path / "candidate"
    workspace.mkdir()

    artifacts = bake.bake_preview_loops_with_playwright(
        tmp_path / "preview.html",
        [
            bake.EligibleLoop(
                0,
                {
                    "type": "exact_source_movement_instance",
                    "startTimeSec": 2 / FPS,
                    "endTimeSec": 7 / FPS,
                    "durationSec": 5 / FPS,
                },
                5 / FPS,
                2 / FPS,
                7 / FPS,
                artifact_class=bake.FULL_CLIP_BAKE,
            )
        ],
        workspace,
        6,
    )

    assert len(artifacts) == 1
    exported = artifacts[0].export_payload
    recorded_identity = exported["artifactState"]["selectionEvidence"]["fullClipBake"]
    assert recorded_identity == baked_payload_identity(pre_fit_payload)
    retained_path = bake.retained_full_clip_bake_payload_path(
        workspace, recorded_identity
    )
    retained = json.loads(retained_path.read_text(encoding="utf-8"))
    assert retained["frames"] == pre_fit_payload["frames"]
    assert exported["frames"][0]["joints"]["pelvis"][1] == 99.0
    assert retained["frames"][0]["joints"]["pelvis"][1] != 99.0


def test_retention_is_idempotent_for_matching_content(tmp_path):
    payload = _full_clip_payload()
    first_path = bake.retain_full_clip_bake_payload(tmp_path, payload)
    original = first_path.read_text(encoding="utf-8")

    second_path = bake.retain_full_clip_bake_payload(tmp_path, copy.deepcopy(payload))

    assert second_path == first_path
    assert first_path.read_text(encoding="utf-8") == original


def test_retention_never_overwrites_conflicting_existing_content(tmp_path):
    payload = _full_clip_payload()
    identity = baked_payload_identity(payload)
    retained_path = bake.retained_full_clip_bake_payload_path(tmp_path, identity)
    retained_path.parent.mkdir(parents=True)
    conflicting = copy.deepcopy(payload)
    conflicting["frames"][0]["joints"]["pelvis"][1] = 99.0
    retained_path.write_text(json.dumps(conflicting), encoding="utf-8")
    before = retained_path.read_text(encoding="utf-8")

    with pytest.raises(ValueError, match="conflicts"):
        bake.retain_full_clip_bake_payload(tmp_path, payload)

    assert retained_path.read_text(encoding="utf-8") == before


def test_retention_rejects_unreadable_existing_content(tmp_path):
    payload = _full_clip_payload()
    identity = baked_payload_identity(payload)
    retained_path = bake.retained_full_clip_bake_payload_path(tmp_path, identity)
    retained_path.parent.mkdir(parents=True)
    retained_path.write_text("{not-json", encoding="utf-8")

    with pytest.raises(ValueError, match="unreadable"):
        bake.retain_full_clip_bake_payload(tmp_path, payload)

    assert retained_path.read_text(encoding="utf-8") == "{not-json"

