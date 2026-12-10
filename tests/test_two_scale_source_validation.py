from __future__ import annotations

import json
from pathlib import Path

import pytest

from exercise_motion_pkg import bake_and_rank, youtube


def test_two_scale_uses_structured_required_accessory_and_marks_generated_contract_advisory():
    contract = {
        "status": "generated",
        "source": "llm",
        "motionContext": {
            "requiredAccessories": [{"name": "Rings", "type": "ACCESSORY"}],
        },
    }
    equipment = bake_and_rank.two_scale_named_equipment("Ring Fallout", contract)
    assert equipment == "rings"
    assert bake_and_rank.two_scale_required_equipment_observed(
        {"visibleEquipment": ["gymnastic rings"]}, equipment=equipment
    )
    multi_equipment_contract = {
        "motionContext": {
            "primaryEquipment": {"name": "Barbell", "type": "BARBELL"},
            "requiredAccessories": [{"name": "Bench", "type": "ACCESSORY"}],
        },
    }
    required = bake_and_rank.two_scale_required_equipment_names(
        "Supported Press", multi_equipment_contract
    )
    assert required == ["barbell", "bench"]
    assert bake_and_rank.two_scale_required_equipment_observed(
        {"visibleEquipment": ["barbell", "bench"]}, equipment=", ".join(required)
    )
    assert not bake_and_rank.two_scale_required_equipment_observed(
        {"visibleEquipment": ["barbell"]}, equipment=", ".join(required)
    )
    box_jump_requirements = bake_and_rank.two_scale_required_equipment_names(
        "Box Jump",
        {"motionContext": {"requiredAccessories": [{"name": "Adjustable Bench"}]}},
    )
    assert box_jump_requirements == ["box", "bench"]
    assert bake_and_rank.two_scale_required_equipment_observed(
        {"visibleEquipment": ["box"]}, equipment=", ".join(box_jump_requirements)
    )
    guidance = bake_and_rank.two_scale_contract_authority_guidance(contract)
    assert "model-generated advisory" in guidance
    assert "do not reject based only on generated posture" in guidance
    explicit_guidance = bake_and_rank.two_scale_contract_authority_guidance(
        {"status": "explicit", "source": "exercise_definition"}
    )
    assert "explicit exercise definition" in explicit_guidance


def test_bound_sequence_attachments_include_motion_inventory_and_reject_missing_hash(tmp_path):
    uniform, motion = tmp_path / "uniform.jpg", tmp_path / "motion.jpg"
    uniform.write_bytes(b"uniform")
    motion.write_bytes(b"motion")
    attachments = bake_and_rank._bound_sequence_attachment_paths(
        [uniform], [], [], [], [motion])
    inventory = [
        {"id": "uniform:1", "sheetSha256": bake_and_rank.file_sha256(uniform)},
        {"id": "motion:1", "sheetSha256": bake_and_rank.file_sha256(motion)},
    ]

    bound = bake_and_rank._bind_sequence_frames_to_attachments(inventory, attachments)
    assert bound[1]["image"] == 2
    with pytest.raises(ValueError, match="is not in list"):
        bake_and_rank._bind_sequence_frames_to_attachments(inventory, [uniform])


def test_contract_generation_does_not_infer_suspension_from_accessory_name():
    exercise = youtube.ExerciseEntry(
        exercise_id="ring-fallout",
        slug="ring-fallout",
        name="Ring Fallout",
        motion_context={
            "requiredAccessories": [{"name": "Rings", "type": "ACCESSORY"}],
        },
    )
    prompt = youtube.build_exercise_motion_contract_prompt(exercise)
    assert "Do not infer suspension, hanging, or a body-support posture from the accessory name alone" in prompt
    assert "use supportMode any" in prompt


@pytest.mark.parametrize("visible,evidence,expected", [
    (["none"], "standing upright with arms extended straight up holding a bar", False),
    ([], "The hands are raised, not holding a bar across the shoulders.", False),
    (None, "possibly holding a bar", False),
    (["barbell"], "both hands grip the implement", True),
])
def test_required_equipment_is_not_inferred_from_ambiguous_narrative(visible, evidence, expected):
    assert bake_and_rank.two_scale_required_equipment_observed(
        {"visibleEquipment": visible, "evidence": evidence}, equipment="barbell") is expected


def test_source_repair_stops_on_clear_target_blind_equipment_mismatch() -> None:
    validation = {
        "passed": False,
        "rejectionReasons": [
            "two_scale_source_identity_failed",
            "two_scale_source_required_equipment_not_observed",
            "two_scale_source_topology_not_verified",
        ],
        "exerciseMotionContract": {
            "status": "generated",
            "exerciseName": "Single Dumbbell Woodchopper",
            "motionContext": {
                "primaryEquipment": {"name": "Dumbbell", "type": "DUMBBELL"},
            },
        },
        "gates": {
            "identity": {
                "passed": False,
                "response": {"verdict": "mismatch", "visibleEquipment": ["kettlebell"]},
            },
            "targetBlindEquipmentDetail": {
                "clear": True,
                "requiredEquipmentObserved": False,
                "response": {
                    "heldEquipment": ["kettlebell"],
                    "objectCount": 1,
                    "visibleShape": "bell-shaped weight with a handle",
                    "holdingPattern": "held with both hands",
                    "uncertain": False,
                },
            },
            "topology": {
                "passed": False,
                "response": {"complete": False, "requiredEquipmentMatch": "mismatch"},
            },
        },
    }

    assert not bake_and_rank.two_scale_source_validation_needs_repair(validation)

    # Without a clear equipment contradiction, a separate positive topology
    # observation can still enter the existing bounded disagreement repair.
    validation["gates"]["targetBlindEquipmentDetail"]["response"]["uncertain"] = True
    validation["gates"]["topology"]["response"]["complete"] = True
    assert bake_and_rank.two_scale_source_validation_needs_repair(validation)

    cable_validation = {
        "passed": False,
        "rejectionReasons": [
            "two_scale_source_identity_failed",
            "two_scale_source_required_equipment_not_observed",
        ],
        "exerciseMotionContract": {
            "status": "generated",
            "exerciseName": "Cable Crunch",
            "motionContext": {"primaryEquipment": {"name": "Cable", "type": "PLATELOADEDCABLE"}},
        },
        "gates": {
            "identity": {
                "passed": False,
                "response": {
                    "verdict": "match",
                    "visibleEquipment": ["cable machine handle"],
                },
            },
            "targetBlindEquipmentDetail": {
                "clear": True,
                "response": {
                    "heldEquipment": ["cable machine handle"],
                    "objectCount": 1,
                    "visibleShape": "long handle with a cable attached",
                    "holdingPattern": "held with both hands",
                    "uncertain": False,
                },
            },
        },
    }
    assert bake_and_rank.two_scale_source_validation_needs_repair(cable_validation)


def make_review_item(tmp_path: Path, exercise_name: str = "Dumbbell Shrug") -> bake_and_rank.ReviewItem:
    placeholder = tmp_path / "placeholder"
    contract = {
        "status": "generated",
        "contractPolicyVersion": youtube.EXERCISE_MOTION_CONTRACT_POLICY_VERSION,
        "exerciseName": exercise_name,
        "advisoryText": "Source: exercise-specific start. Complete: phase one; phase two.",
        "movementType": "repetition",
        "groundContactMode": "continuous",
        "completionMode": "return_to_start",
        "requiresReturnToStart": True,
        "actionDefinitionStatus": "defined",
        "actionDefinitionAuthority": "trusted",
        "requiredPhases": ["perform the outward phase", "return to the starting posture"],
        "observableMotionSpec": {
            "schemaVersion": 1,
            "primaryMovingRegions": ["hands"],
            "referenceRegions": ["torso"],
            "primaryAxis": "vertical",
            "motionPattern": "joint_travel",
            "requiresReturnToStart": True,
            "oneWayPartialIsInvalid": True,
            "mustShowFullCycle": True,
            "mustBeVisibleRegions": ["hands", "torso"],
        },
        "startPoseConstraints": {
            "supportMode": "standing",
            "handHeight": "hip",
            "torsoOrientation": "upright",
            "kneeState": "extended",
            "stance": "shoulder_width",
        },
        "endPoseConstraints": {
            "supportMode": "standing",
            "handHeight": "hip",
            "torsoOrientation": "upright",
            "kneeState": "extended",
            "stance": "shoulder_width",
        },
        "movementTopology": {
            "schemaVersion": 1,
            "completionMode": "return_to_start",
            "startState": {"id": "start_state", "label": "exercise-specific start posture"},
            "phases": [
                {"id": "phase_01", "label": "exercise-specific outward phase"},
                {"id": "phase_02", "label": "exercise-specific return phase"},
            ],
            "endState": {"id": "end_state", "label": "exercise-specific start posture"},
        },
    }
    if "Lying" in exercise_name:
        for endpoint in ("startPoseConstraints", "endPoseConstraints"):
            contract[endpoint]["supportMode"] = "lying"
    return bake_and_rank.ReviewItem(
        exercise_index=0,
        candidate_rank=0,
        loop_index=-1,
        exercise_name=exercise_name,
        candidate_title=exercise_name,
        candidate_workspace=tmp_path,
        preview_html_path=placeholder,
        skeleton_path=placeholder,
        review_video_path=placeholder,
        duration_sec=4.0,
        loop_start_seconds=0.0,
        loop_end_seconds=4.0,
        candidate={"exerciseMotionContract": contract},
    )


def test_two_scale_peak_selector_captures_single_frame_spike_deterministically() -> None:
    scores = [0.0] * 300
    scores[20] = 10.0
    scores[137] = 100.0
    scores[260] = 8.0

    first = bake_and_rank.select_two_scale_motion_peak_indices(scores, 60.0)
    second = bake_and_rank.select_two_scale_motion_peak_indices(scores, 60.0)

    assert 137 in first
    assert first == second


def test_source_repair_guard_compares_held_item_to_active_implement_only():
    validation = {
        "passed": False,
        "rejectionReasons": [
            "two_scale_source_identity_failed",
            "two_scale_source_required_equipment_not_observed",
            "two_scale_source_topology_not_verified",
        ],
        "exerciseMotionContract": {
            "exerciseName": "Barbell Floor Press",
            "motionContext": {
                "primaryEquipment": {"name": "Barbell", "type": "BARBELL"},
                "requiredAccessories": [{
                    "name": "Squat Rack", "type": "SQUATRACK",
                    "capabilities": ["RACKED_BAR_SUPPORT"],
                }],
            },
        },
        "gates": {
            "identity": {"passed": False, "response": {"verdict": "uncertain"}},
            "targetBlindEquipmentDetail": {
                "response": {
                    "heldEquipment": ["barbell"], "objectCount": 1,
                    "visibleShape": "bar with plates", "holdingPattern": "both hands",
                    "uncertain": False,
                },
            },
            "topology": {"passed": False, "response": {"complete": True}},
        },
    }

    assert bake_and_rank.two_scale_source_validation_needs_repair(validation)


def topology_response(*, equipment_match: str = "match", complete: bool = True) -> dict[str, object]:
    return {
        "startStateMatch": "match" if complete else "mismatch",
        "phaseEvidence": [
            {"phaseId": "phase_01", "visible": complete, "position": 0.25, "evidence": "phase one"},
            {"phaseId": "phase_02", "visible": complete, "position": 0.75, "evidence": "phase two"},
        ],
        "endStateMatch": "match" if complete else "mismatch",
        "requiredEquipmentMatch": equipment_match,
        "complete": complete,
        "evidence": "complete ordered movement" if complete else "required phases are missing",
    }


def test_two_scale_source_caches_complete_rejection_for_exact_review_inputs(
    tmp_path: Path, monkeypatch,
) -> None:
    from types import SimpleNamespace

    source = tmp_path / "source.mp4"
    uniform_sheet = tmp_path / "uniform.jpg"
    source.write_bytes(b"source")
    uniform_sheet.write_bytes(b"sheet")
    motion_sheet = tmp_path / "motion.jpg"
    motion_sheet.write_bytes(b"motion")
    item = make_review_item(tmp_path)
    monkeypatch.setattr(
        bake_and_rank,
        "final_output_source_video_window",
        lambda _item: (source, bake_and_rank.DetectionWindow(index=0, start_seconds=1.0, end_seconds=5.0)),
    )
    class Captioner:
        settings = SimpleNamespace(llama_cpp_model="model", llama_cpp_mmproj="project")

        def caption_images(self, **_kwargs: object) -> str:
            return "{}"

    captioner = Captioner()
    calls = 0

    def validate(_item: object, **_kwargs: object) -> dict[str, object]:
        nonlocal calls
        calls += 1
        return {
            "passed": False,
            "reviewStatus": "rejected",
            "missingEvidenceReasons": [],
            "rejectionReasons": ["two_scale_source_identity_failed"],
            "uniformContactSheetPaths": [str(uniform_sheet)],
            "motionContactSheetPaths": [str(motion_sheet)],
        }

    monkeypatch.setattr(bake_and_rank, "_validate_two_scale_source_uncached", validate)
    kwargs = {
        "item": item,
        "uniform_sheet_paths": [uniform_sheet],
        "output_dir": tmp_path / "review",
        "caption_images": captioner.caption_images,
    }

    first = bake_and_rank.validate_two_scale_source_with_caption_images(**kwargs)
    second = bake_and_rank.validate_two_scale_source_with_caption_images(**kwargs)

    assert calls == 1
    assert first["rejectionReasons"] == second["rejectionReasons"]
    assert second["reviewStatus"] == "rejected"
    assert first["sourceReviewCache"]["cacheHit"] is False
    assert second["sourceReviewCache"]["cacheHit"] is True


def test_two_scale_source_does_not_cache_incomplete_reviews(tmp_path: Path, monkeypatch) -> None:
    from types import SimpleNamespace

    source = tmp_path / "source.mp4"
    uniform_sheet = tmp_path / "uniform.jpg"
    source.write_bytes(b"source")
    uniform_sheet.write_bytes(b"sheet")
    item = make_review_item(tmp_path)
    monkeypatch.setattr(
        bake_and_rank,
        "final_output_source_video_window",
        lambda _item: (source, bake_and_rank.DetectionWindow(index=0, start_seconds=1.0, end_seconds=5.0)),
    )
    class Captioner:
        settings = SimpleNamespace(llama_cpp_model="model", llama_cpp_mmproj="project")

        def caption_images(self, **_kwargs: object) -> str:
            return "{}"

    captioner = Captioner()
    calls = 0

    def validate(_item: object, **_kwargs: object) -> dict[str, object]:
        nonlocal calls
        calls += 1
        return {
            "passed": False,
            "reviewStatus": "incomplete",
            "missingEvidenceReasons": ["two_scale_source_identity_review_incomplete"],
            "rejectionReasons": [],
            "uniformContactSheetPaths": [],
            "motionContactSheetPaths": [],
        }

    monkeypatch.setattr(bake_and_rank, "_validate_two_scale_source_uncached", validate)
    kwargs = {
        "item": item,
        "uniform_sheet_paths": [uniform_sheet],
        "output_dir": tmp_path / "review",
        "caption_images": captioner.caption_images,
    }

    bake_and_rank.validate_two_scale_source_with_caption_images(**kwargs)
    bake_and_rank.validate_two_scale_source_with_caption_images(**kwargs)

    assert calls == 2


def test_retained_shape_discrete_contract_stops_before_generic_two_scale_approval(
    tmp_path: Path, monkeypatch,
) -> None:
    sheet = tmp_path / "motion.jpg"
    sheet.write_bytes(b"retained contact sheet")
    item = make_review_item(tmp_path, "Barbell High Pull")
    contract = {
        "status": "generated",
        "source": "reused_candidate_contract",
        "completionMode": "distinct_end_state",
    }
    calls = []
    monkeypatch.setattr(
        bake_and_rank, "final_output_motion_contact_sheets",
        lambda *_args, **_kwargs: [sheet],
    )
    monkeypatch.setattr(
        bake_and_rank, "resolve_two_scale_exercise_motion_contract",
        lambda _item, *, contract, caption_images: (contract, None, None),
    )
    result = bake_and_rank._validate_two_scale_source_uncached(
        item,
        uniform_sheet_paths=[sheet],
        output_dir=tmp_path / "validation",
        caption_images=lambda **kwargs: calls.append(kwargs) or json.dumps({"complete": True}),
        exercise_motion_contract=contract,
    )
    assert result["passed"] is False
    assert result["reviewStatus"] == "incomplete"
    assert result["missingEvidenceReasons"] == ["two_scale_source_action_definition_unresolved"]
    assert result["gates"]["actionDefinition"]["passed"] is False
    assert calls == []


@pytest.mark.parametrize(
    ("count", "scope", "sheet_count"),
    [(97, "preclearance_exact_candidate", 11), (109, "preclearance_exact_candidate", None),
     (97, "visual_only_exact_candidate", None)],
)
def test_exact_transition_exposure_budget_preserves_all_tiles(tmp_path, monkeypatch, count, scope, sheet_count):
    from PIL import Image
    from exercise_motion_pkg import segment_detection, source_frame_clock

    video = tmp_path / "source.mp4"
    clock = video.with_suffix(".source_frame_clock.json")
    clock.write_text("{}")
    image = tmp_path / "exposure.png"
    Image.new("RGB", (32, 18)).save(image)
    monkeypatch.setattr(source_frame_clock, "load_verified_source_frame_clock",
                        lambda *args, **kwargs: {"outputFrameCount": count})
    rows = [{"ordinal": i, "ptsTicks": i, "localTicks": i, "localSeconds": i / 24,
             "planSha256": "plan", "sourceVideoSha256": "video",
             "imagePath": str(image), "imageSha256": bake_and_rank.file_sha256(image)}
            for i in range(count)]
    plan = {"selected": rows, "planSha256": "plan", "sourceVideoSha256": "video",
            "ptsTimeBaseNumerator": 1, "ptsTimeBaseDenominator": 24}
    monkeypatch.setattr(segment_detection, "build_strict_decoded_exposure_plan", lambda **kwargs: plan)
    monkeypatch.setattr(segment_detection, "extract_strict_decoded_exposure_frames", lambda **kwargs: rows)
    identity = {"scope": scope, "sourceVideoSha256": "video",
                "clockSha256": bake_and_rank.file_sha256(clock)}
    if sheet_count is None:
        with pytest.raises(ValueError, match="exposure budget"):
            bake_and_rank._exact_candidate_transition_images(video, count / 24, tmp_path / "out", identity)
        return
    context, sheets, detail_frames, _ = bake_and_rank._exact_candidate_transition_images(
        video, count / 24, tmp_path / "out", identity)
    assert len(sheets) == sheet_count
    assert [row["ordinal"] for row in context["exposures"]] == list(range(count))
    assert context["exposures"][-1]["image"] == sheet_count
    assert [row["id"] for row in detail_frames] == ["detail:0", f"detail:{count // 2}", f"detail:{count - 1}"]


@pytest.mark.parametrize("negative", [None, "source_mismatch", "missing_phase", "absent_vest", "partial_rep"])
def test_exact_candidate_transition_runs_before_clearance(tmp_path, monkeypatch, negative):
    from exercise_motion_pkg import source_action_evidence, source_evidence

    b = bake_and_rank
    item = make_review_item(tmp_path, "Weighted Vest Squat")
    video, sheet, detail, pose, clock = [tmp_path / name for name in (
        "exact.mp4", "timeline.jpg", "detail.png", "pose.json", "exact.source_frame_clock.json")]
    for path in (video, sheet, detail, pose, clock):
        path.write_text(path.name, encoding="utf-8")
    window = b.DetectionWindow(0, 0., 2.)
    contract = {
        "definingAction": "Perform a squat",
        "requiredPhases": ["Stand upright", "Descend", "Reverse at the bottom", "Return upright"],
        "requiredPhasesAuthority": "structured_definition",
        "completionMode": "return_to_start",
    }
    fingerprint = b.file_sha256(video)
    timeline = [
        {"id": f"transition:{i}", "ordinal": i, "timestampSeconds": i / 4, "ptsTicks": i,
         "sourceVideoSha256": fingerprint, "image": 1, "tileNumber": i + 1,
         "sheetSha256": b.file_sha256(sheet), "sampling": "transition"}
        for i in range(8)
    ]
    detail_frames = [{"id": "detail:0", "timestampSeconds": 0., "sampling": "detail",
                      "image": 1, "tileNumber": 1, "sheetSha256": b.file_sha256(detail)}]
    context = {"scope": "preclearance_exact_candidate", "exposures": timeline,
               "sourceVideoSha256": fingerprint, "clockSha256": b.file_sha256(clock),
               "poseSha256": b.file_sha256(pose)}
    metrics = {"sourcePoseReferencePath": str(pose)}
    binding = {"candidateId": "exact-child", "sourceVideoSha256": fingerprint,
               "sourceIntervalSeconds": [0., 2.]}
    monkeypatch.setattr(b, "source_review_model_identity", lambda _: None)
    monkeypatch.setattr(b, "final_output_source_video_window", lambda _: (video, window))
    monkeypatch.setattr(b, "final_output_motion_contact_sheets", lambda *a, **k: [sheet])
    monkeypatch.setattr(b, "resolve_two_scale_exercise_motion_contract", lambda *a, **k: (contract, None, None))
    monkeypatch.setattr(b, "exercise_motion_action_definition_review_reason", lambda _: None)
    monkeypatch.setattr(b, "two_scale_equipment_role_requirements", lambda *a: [{"name": "Weighted vest"}])
    monkeypatch.setattr(source_evidence, "evidence_inventory", lambda *a, **k: [
        {"id": "uniform:1", "timestampSeconds": 0., "sampling": "uniform", "image": 1, "tileNumber": 1}])
    monkeypatch.setattr(b, "source_pose_reference_from_phase_metrics", lambda *a, **k: {})
    monkeypatch.setattr(source_action_evidence, "action_pose_grounding", lambda *a, **k: {"passed": True})
    monkeypatch.setattr(source_action_evidence, "articulation_event_intervals", lambda *_: [])
    monkeypatch.setattr(b, "source_selection_clearance_for_workspace",
                        lambda *a, **k: pytest.fail("preclearance review read final clearance"))
    if negative == "source_mismatch":
        binding["sourceVideoSha256"] = "wrong"
    else:
        monkeypatch.setattr(b, "_candidate_transition_inputs",
                            lambda *a: (context, [sheet], detail_frames, [detail]))
    calls = []

    def caption_images(*, frame_paths, prompt, response_schema, **kwargs):
        calls.append(frame_paths)
        fields = response_schema["properties"]
        if "phase_1" in fields or "same_execution" in fields:
            question = json.loads(prompt.split("\n", 1)[1])
            packed = question["timeline" if "phase_1" in fields else "decodedTimeline"]
            assert [dict(zip(packed["columns"], row, strict=True)) for row in packed["rows"]] == (
                source_evidence.evidence_prompt_inventory(timeline)
            )
        if "phase_1" in fields:
            answer = {f"phase_{i + 1}": [f"transition:{2*i}", f"transition:{2*i+1}"] for i in range(4)}
            if negative == "missing_phase":
                answer["phase_3"] = []
        elif "same_execution" in fields:
            answer = dict.fromkeys(fields, "observed")
            if negative == "partial_rep":
                answer["completion_observed"] = "not_observed"
        elif "observedObjectCount" in fields:
            assert frame_paths == [detail]
            answer = {"verdict": "supported", "observedObjectCount": 1, "evidenceFrameIds": ["detail:0"]}
            if negative == "absent_vest":
                answer.update(verdict="contradicted", observedObjectCount=0)
        else:
            answer = {"verdict": "supported", "evidenceFrameIds": ["uniform:1"]}
        return json.dumps(answer)

    result = b.validate_two_scale_source_with_caption_images(
        item, uniform_sheet_paths=[sheet], output_dir=tmp_path / "review",
        caption_images=caption_images, exercise_motion_contract=contract,
        source_phase_metrics=metrics, source_authority_binding=binding,
    )
    assert result["reviewStatus"] == {
        None: "passed", "source_mismatch": "incomplete", "missing_phase": "incomplete",
        "absent_vest": "rejected", "partial_rep": "incomplete",
    }[negative], result
    if negative == "source_mismatch":
        assert not calls
    else:
        assert [detail] in calls


@pytest.mark.parametrize("negative", [
    None, "foreign_video", "clock", "image", "missing_exposure", "reordered_exposures",
    "swapped", "tampered_exposure", "still", "descent_only", "ascent_only", "mixed", "unclear",
])
def test_exact_two_phase_visual_review_is_diagnostic(tmp_path, monkeypatch, negative):
    from PIL import Image
    from exercise_motion_pkg import segment_detection, source_frame_clock

    b = bake_and_rank
    video = tmp_path / "child.mp4"
    clock = video.with_suffix(".source_frame_clock.json")
    video.write_bytes(b"child")
    clock.write_bytes(b"clock")
    video_hash = b.file_sha256(video)
    contract = {
        "definingAction": "Lower and return upright",
        "requiredPhases": ["Lower", "Rise"],
        "requiredPhasesAuthority": "structured_definition",
        "completionMode": "return_to_start",
        "motionContext": {"exerciseDefinition": {"review": {"status": "approved"}}},
    }
    metrics = {"required": True, "passed": False, "reason": "source_phase_missing_sample_coverage",
               "validationPolicyVersion": b.EXACT_SOURCE_PHASE_VALIDATION_POLICY_VERSION,
               "sourceVideoSha256": video_hash}
    binding = {"candidateId": "child", "sourceVideoSha256": video_hash, "sourceIntervalSeconds": [0., 2.],
               "clockSha256": b.file_sha256(clock), "exactPhasePassed": False,
               "contractIdentitySha256": b.exercise_motion_contract_prompt_sha256(contract),
               "exactPhaseReceiptSha256": b.exact_phase_authority_sha256(metrics)}
    if negative == "clock":
        clock.write_bytes(b"changed")
    if negative == "foreign_video":
        video.write_bytes(b"foreign")
    count = 25
    monkeypatch.setattr(source_frame_clock, "load_verified_source_frame_clock", lambda *a, **k: {
        "sourceVideoSha256": "parent",
        "outputFrameCount": count, "exactOrdinalInterval": {"sourceOrdinals": list(range(100, 100 + count))},
        "frames": [{"sourceFrameIndex": 100 + i} for i in range(count)],
    })
    rows = [{"ordinal": i, "ptsTicks": i, "localTicks": i, "localSeconds": i / 16}
            for i in range(count)]
    plan = {"selected": rows, "sourceVideoSha256": video_hash, "planSha256": "plan",
            "ptsTimeBaseNumerator": 1, "ptsTimeBaseDenominator": 16}
    monkeypatch.setattr(segment_detection, "build_strict_decoded_exposure_plan", lambda **k: plan)

    def decode(**kwargs):
        decoded = []
        offsets = {
            "still": [0] * count,
            "descent_only": list(range(count)),
            "ascent_only": list(reversed(range(count))),
            "swapped": [abs(12 - i) * 2 for i in range(count)],
        }.get(negative, [max(0, 18 - abs(12 - i) * 2) for i in range(count)])
        for i, (row, y) in enumerate(zip(rows, offsets, strict=True)):
            image = tmp_path / f"{i}.png"
            frame = Image.new("RGB", (64, 64))
            frame.paste((255, 128, 0), (12, 4 + y, 52, 10 + y))
            frame.paste((0, 0, 255), (12, 15 + y, 52, 21 + y))
            frame.save(image)
            decoded.append({**row, "imagePath": str(image), "imageSha256": b.file_sha256(image),
                            "sourceVideoSha256": video_hash, "planSha256": "plan"})
        if negative == "tampered_exposure":
            (tmp_path / "3.png").write_bytes(b"changed after decode")
        if negative == "missing_exposure":
            del decoded[3]
        if negative == "reordered_exposures":
            decoded[3], decoded[4] = decoded[4], decoded[3]
        return decoded

    monkeypatch.setattr(segment_detection, "extract_strict_decoded_exposure_frames", decode)
    calls = []

    def caption_images(*, frame_paths, response_schema, prompt, **kwargs):
        calls.append(frame_paths)
        assert [path.stem for path in frame_paths[-3:]] == ["0", "12", "24"]
        assert len(frame_paths) == 6  # All exposures on three sheets, then the three role images.
        assert "not a uniquely measured anatomical turning point" in prompt
        if negative == "image":
            frame_paths[-2].write_bytes(b"changed during review")
        fields = response_schema["properties"]
        assert set(fields) == {"phase_1_observed", "phase_2_observed", "completion_observed", "same_execution"}
        assert all(field["enum"] == ["observed", "not_observed", "unclear"] for field in fields.values())
        answer = dict.fromkeys(fields, "observed")
        if negative == "mixed":
            answer["same_execution"] = "not_observed"
        if negative == "unclear":
            answer["phase_2_observed"] = "unclear"
        return json.dumps(answer)

    result = b.review_exact_candidate_visual_sequence(
        video, end_seconds=2., contract=contract, metrics=metrics, binding=binding,
        output_dir=tmp_path / "review", caption_images=caption_images,
        vertical_color_cues=((2, 21, .5), (101, 135, .9)))
    assert result["visualStatus"] == ("observed" if negative is None else "incomplete"), result
    assert result["numericalPhasePassed"] is metrics["passed"] is False
    assert result["numericalPhaseReason"] == metrics["reason"]
    assert result["reconstructionAuthorized"] is False
    assert result["anatomicalIdentityEstablished"] is result["contactEstablished"] is False
    assert "passed" not in result
    assert len(calls) == int(negative in {None, "image", "mixed", "unclear"})
    if negative is None:
        context = result["visualEvidenceContext"]
        assert [row["ordinal"] for row in context["exposures"]] == list(range(count))
        assert [row["parentOrdinal"] for row in context["visualRoleChoices"]["roles"].values()] == [100, 112, 124]
