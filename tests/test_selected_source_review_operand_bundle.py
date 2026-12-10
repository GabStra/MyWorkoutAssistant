import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from exercise_motion_pkg import bake_and_rank as bake
from exercise_motion_pkg import source_review_preflight as preflight


def test_preflight_hands_off_strict_uniform_decoded_exposures(tmp_path, monkeypatch):
    import cv2
    import numpy as np

    from exercise_motion_pkg import source_action_evidence
    from exercise_motion_pkg.source_evidence import evidence_inventory

    video = tmp_path / "child.mp4"
    writer = cv2.VideoWriter(str(video), cv2.VideoWriter_fourcc(*"mp4v"), 10, (64, 48))
    assert writer.isOpened()
    try:
        for index in range(12):
            frame = np.full((48, 64, 3), 40, dtype=np.uint8)
            frame[10:38, 4 * index:4 * index + 16] = 220
            writer.write(frame)
    finally:
        writer.release()

    candidate = SimpleNamespace(
        exercise_index=0, candidate_rank=1, exercise_name="Test movement",
        title="Test", workspace_slug="candidate", candidate={},
    )
    request = SimpleNamespace(workspace=tmp_path, two_scale_source_validation=True)
    monkeypatch.setattr(bake, "contact_sheet_frames_per_sheet", lambda _: 8)
    monkeypatch.setattr(bake, "pre_reconstruction_exact_source_phase_reference_metrics", lambda _: {})
    monkeypatch.setattr(bake, "validate_source_pose_endpoints_against_contract", lambda *a, **k: {})
    monkeypatch.setattr(bake, "resolve_two_scale_exercise_motion_contract",
                        lambda *a, **k: ({"completionMode": "representative_cycle",
                                         "definingAction": "Move across the frame."}, None, None))
    monkeypatch.setattr(source_action_evidence, "action_pose_grounding",
                        lambda *a, **k: {"passed": False})

    def inspect_handoff(item, *, uniform_sheet_paths, **kwargs):
        source, window = bake.final_output_source_video_window(item)
        binding = (source, window.start_seconds, window.end_seconds)
        assert len(uniform_sheet_paths) >= 2
        groups = {"uniform": uniform_sheet_paths}
        frames = evidence_inventory(groups, uniform_source=binding)
        assert [row["ordinal"] for row in frames] == list(range(12))
        assert [row["ptsSeconds"] for row in frames] == pytest.approx([i / 10 for i in range(12)])
        assert {row["sourceVideoSha256"] for row in frames} == {bake.file_sha256(video)}
        assert all(len(row[key]) == 64 for row in frames
                   for key in ("imageSha256", "sampleSha256", "sheetSha256", "planSha256"))
        with pytest.raises(ValueError, match="cover"):
            evidence_inventory({"uniform": uniform_sheet_paths[:-1]}, uniform_source=binding)
        with pytest.raises(ValueError, match="reviewed source window"):
            evidence_inventory(groups, uniform_source=(source, 0.1, window.end_seconds))
        review = bake._validate_two_scale_source_uncached(
            item, uniform_sheet_paths=uniform_sheet_paths, **kwargs,
        )
        assert review.get("gates", {}).get("actionPoseEvidence", {}).get("passed") is False, review
        assert [row for row in review["frameInventory"] if row["sampling"] == "uniform"] == frames
        manifest_path = uniform_sheet_paths[0].parent / "contact_sheet_evidence.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["sheets"][uniform_sheet_paths[0].name]["frames"][1]["ordinal"] = 9
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        with pytest.raises(ValueError, match="differs from its decoded exposure"):
            evidence_inventory(groups, uniform_source=binding)
        rejected = bake._validate_two_scale_source_uncached(
            item, uniform_sheet_paths=uniform_sheet_paths, **kwargs,
        )
        assert rejected["reviewStatus"] == "incomplete"
        assert "differs from its decoded exposure" in rejected["error"]
        return {"passed": True}

    monkeypatch.setattr(bake, "validate_two_scale_source_with_caption_images", inspect_handoff)
    preflight.review_prepared_source(
        candidate, request=request, selected_video=video, contract=None,
        caption_images=lambda **_: pytest.fail("No model call expected"),
    )


def test_shared_validator_selected_bundle_uses_only_bound_ordinals_and_fails_closed(
    tmp_path: Path, monkeypatch,
) -> None:
    video = tmp_path / "child.mp4"
    clock = tmp_path / "child.source_frame_clock.json"
    video.write_bytes(b"synthetic decoded-fixture identity")
    clock.write_bytes(b"verified clock fixture")
    frame = tmp_path / "allowed.jpg"
    frame.write_bytes(b"decoded allowed exposure")
    selection = SimpleNamespace(
        output_video_sha256=bake.file_sha256(video),
        clock_file_sha256=bake.file_sha256(clock),
        clock_receipt_path=clock,
        clock_receipt={"outputFps": 2.0},
        samples=({"parentFrameIndex": 41, "outputFrameOrdinal": 3},),
        allowed_output_ordinals=(3,),
        excluded_output_ordinals=(4,),
        selection_sha256="a" * 64,
        split_path=tmp_path / "approved.json",
        approved_split_sha256="c" * 64,
    )
    extracted = []

    def decode(**kwargs):
        extracted.append(kwargs)
        return [{
            "imagePath": str(frame), "imageSha256": bake.file_sha256(frame),
            "outputFrameOrdinal": 3, "parentFrameIndex": 41, "outputPtsSec": 1.5,
        }]

    monkeypatch.setattr(
        "exercise_motion_pkg.segment_detection.extract_exact_review_frames", decode
    )
    monkeypatch.setattr(
        "exercise_motion_pkg.source_frame_clock.load_source_review_selection",
        lambda **_kwargs: selection,
    )
    monkeypatch.setattr(
        bake, "final_output_motion_contact_sheets",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("legacy exporter used")),
    )
    callback = lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("caption callback used"))
    item = SimpleNamespace(source_review_video_path=video)

    result = bake.validate_two_scale_source_with_caption_images(
        item, uniform_sheet_paths=[], output_dir=tmp_path / "out",
        caption_images=callback, source_review_selection=selection,
    )

    assert extracted[0]["frame_ordinals"] == [3]
    assert extracted[0]["excluded_ordinals"] == {4}
    assert extracted[0]["video_path"] == video
    assert result["reviewOnly"] is True
    assert result["fittingAuthorized"] is False
    assert result["reviewStatus"] == "incomplete"
    assert extracted[0]["clock_receipt"]["outputFps"] == 2.0
    assert result["selectedOperandManifest"][0]["outputPtsSec"] == 1.5
    assert result["selectedOperandSha256"] == [bake.file_sha256(frame)]
    assert "selected_review_role_and_event_evidence_not_established" in result["missingEvidenceReasons"]


def test_selected_bundle_rejects_tampered_clock_and_foreign_video(tmp_path: Path, monkeypatch) -> None:
    video = tmp_path / "child.mp4"
    clock = tmp_path / "child.source_frame_clock.json"
    video.write_bytes(b"child")
    clock.write_bytes(b"clock")
    selection = SimpleNamespace(
        output_video_sha256="f" * 64, clock_file_sha256=bake.file_sha256(clock),
        clock_receipt_path=clock, clock_receipt={"outputFps": 30},
        samples=({"parentFrameIndex": 0, "outputFrameOrdinal": 0},),
        selection_sha256="a" * 64,
        split_path=tmp_path / "approved.json",
        approved_split_sha256="c" * 64,
    )
    decoded = []
    monkeypatch.setattr(
        "exercise_motion_pkg.segment_detection.extract_window_frames_with_ffmpeg",
        lambda **kwargs: decoded.append(kwargs) or [],
    )
    monkeypatch.setattr(
        "exercise_motion_pkg.source_frame_clock.load_source_review_selection",
        lambda **_kwargs: selection,
    )
    result = bake.validate_two_scale_source_with_caption_images(
        SimpleNamespace(source_review_video_path=video), uniform_sheet_paths=[],
        output_dir=tmp_path / "out", caption_images=lambda: "",
        source_review_selection=selection,
    )
    assert result["reviewStatus"] == "incomplete"
    assert result["missingEvidenceReasons"] == ["selected_review_operand_bundle_unavailable"]
    assert decoded == []


def test_selected_cache_only_is_a_miss_without_export(tmp_path: Path, monkeypatch) -> None:
    video = tmp_path / "child.mp4"
    clock = tmp_path / "child.source_frame_clock.json"
    video.write_bytes(b"selected child")
    clock.write_bytes(b"selected clock")
    selection = SimpleNamespace(
        output_video_sha256=bake.file_sha256(video),
        clock_file_sha256=bake.file_sha256(clock),
        clock_receipt_path=clock, clock_receipt={},
        samples=({"parentFrameIndex": 0, "outputFrameOrdinal": 0},),
        allowed_output_ordinals=(0,), excluded_output_ordinals=(),
        selection_sha256="b" * 64,
        split_path=tmp_path / "approved.json",
        approved_split_sha256="c" * 64,
    )
    monkeypatch.setattr(
        "exercise_motion_pkg.segment_detection.extract_exact_review_frames",
        lambda **_kwargs: pytest.fail("cache-only selected review must not decode"),
    )
    with pytest.raises(bake.SourceReviewCacheMiss):
        bake.validate_two_scale_source_with_caption_images(
            SimpleNamespace(source_review_video_path=video),
            uniform_sheet_paths=[], output_dir=tmp_path / "out",
            caption_images=lambda: "", cache_only=True,
            source_review_selection=selection,
        )


def test_selected_semantic_review_receives_only_verified_bundle_and_never_grants_fit(
    tmp_path: Path, monkeypatch,
) -> None:
    video = tmp_path / "child.mp4"
    clock = tmp_path / "child.source_frame_clock.json"
    video.write_bytes(b"selected child")
    clock.write_bytes(b"selected clock")
    frame_paths = [tmp_path / f"allowed-{i}.png" for i in range(3)]
    for index, path in enumerate(frame_paths):
        path.write_bytes(f"decoded exposure {index}".encode())
    hashes = [bake.file_sha256(path) for path in frame_paths]
    samples = tuple(
        {"parentFrameIndex": 40 + i, "outputFrameOrdinal": 10 + i}
        for i in range(3)
    )
    selection = SimpleNamespace(
        output_video_sha256=bake.file_sha256(video),
        clock_file_sha256=bake.file_sha256(clock),
        clock_receipt_path=clock,
        clock_receipt={"outputFps": 2.0},
        samples=samples,
        allowed_output_ordinals=(10, 11, 12),
        excluded_output_ordinals=(13,),
        selection_sha256="b" * 64,
        split_path=tmp_path / "approved.json",
        approved_split_sha256="c" * 64,
    )
    manifest = [
        {
            "imagePath": str(path),
            "imageSha256": digest,
            "outputFrameOrdinal": 10 + index,
            "parentFrameIndex": 40 + index,
            "outputPtsSec": float(index),
        }
        for index, (path, digest) in enumerate(zip(frame_paths, hashes))
    ]
    monkeypatch.setattr(
        "exercise_motion_pkg.segment_detection.extract_exact_review_frames",
        lambda **kwargs: manifest,
    )
    monkeypatch.setattr(
        "exercise_motion_pkg.source_frame_clock.load_source_review_selection",
        lambda **_kwargs: selection,
    )
    contract = {
        "exerciseName": "controlled movement",
        "definingAction": "perform the controlled movement",
        "actionDefinitionAuthority": "trusted",
        "requiredPhasesAuthority": "trusted",
        "requiredPhases": ["lower", "raise"],
        "completionMode": "distinct_end_state",
        "bilateralExecutionAuthority": "structured_definition",
        "bilateralExecution": {"legs": "mirrored"},
        "variantQualifiers": [],
        "motionContext": {"exerciseDefinition": {}},
    }
    image_calls = []

    def caption_images(**kwargs):
        image_calls.append(kwargs)
        if "same_execution" in kwargs["prompt"]:
            return __import__("json").dumps({
                "same_execution": "observed",
                "phase_actions_observed": "observed",
                "completion_observed": "observed",
                "unoccluded": "observed",
            })
        import re
        prompt = kwargs["prompt"]
        rows = []
        for description in (
            "perform the controlled movement", "lower", "raise",
            "A complete execution including meaningful start and the finish of the defining action is visible. A return is not required.",
            "Uniformly sampled frames show exercise content or normal between-repetition transitions, without instruction gestures, unrelated exercise, setup or cleanup. A prescribed active hold is exercise content.",
                "Verify the required bilateral execution in the cited images: legs must remain visibly bilateral/mirrored. Both sides must be visible.",
        ):
            matches = list(dict.fromkeys(re.findall(r'"id":\s*"(selected:[^"]+)"', prompt)))
            if description == "perform the controlled movement":
                cited = matches[1:3]
            elif description == "lower":
                cited = matches[:2]
            elif description == "raise":
                cited = matches[1:]
            elif description.startswith("A complete execution"):
                cited = matches
            elif description.startswith("Uniformly sampled"):
                cited = ["all_uniform_samples"]
            elif description.startswith("Verify the required bilateral"):
                cited = matches[:1]
            else:
                cited = matches[:2]
            rows.append({
                "requirement": description,
                "verdict": "supported",
                "evidenceFrameIds": cited,
            })
        return __import__("json").dumps({"observations": rows})

    result = bake.validate_two_scale_source_with_caption_images(
        SimpleNamespace(source_review_video_path=video, candidate=None, exercise_name="controlled movement"),
        uniform_sheet_paths=[], output_dir=tmp_path / "out",
        caption_images=caption_images, exercise_motion_contract=contract,
        source_review_selection=selection,
    )

    assert len(image_calls) == 2, result["semanticReview"]
    assert all(call["frame_paths"] == frame_paths for call in image_calls)
    assert result["reviewOnly"] is True
    assert result["fittingAuthorized"] is False
    assert result["reviewerModel"] is not None
    assert result["semanticReview"] is not None, result["semanticReviewError"]
    assert result["semanticReview"]["reviewStatus"] == "passed"
    assert result["selectionSha256"] == selection.selection_sha256
    assert result["selectedOperandSha256"] == hashes


def test_restricted_preflight_fails_closed_before_export_but_legacy_no_selection_is_unchanged(
    tmp_path: Path, monkeypatch,
) -> None:
    candidate = SimpleNamespace(
        exercise_index=0, candidate_rank=0, exercise_name="exercise",
        title="candidate", workspace_slug="candidate", candidate={},
    )
    restricted_request = SimpleNamespace(
        workspace=tmp_path, two_scale_source_validation=False,
        source_review_selection_required=True,
    )
    monkeypatch.setattr(
        bake, "read_basic_video_metadata",
        lambda _path: pytest.fail("restricted omission must fail before media inspection"),
    )
    with pytest.raises(preflight.SourceReviewIncomplete, match="approved split"):
        preflight.review_prepared_source(
            candidate, request=restricted_request, selected_video=tmp_path / "child.mp4",
            contract={}, caption_images=lambda **_kwargs: pytest.fail("review callback called"),
        )

    legacy_request = SimpleNamespace(
        workspace=tmp_path, two_scale_source_validation=False,
    )
    assert preflight.review_prepared_source(
        candidate, request=legacy_request, selected_video=tmp_path / "child.mp4",
        contract={}, caption_images=lambda **_kwargs: pytest.fail("legacy disabled review changed"),
    ) is None
