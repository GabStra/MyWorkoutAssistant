from types import SimpleNamespace

import pytest

from exercise_motion_pkg import bake_and_rank as bake
from exercise_motion_pkg import source_frame_clock
from exercise_motion_pkg.video_utils import BasicVideoMetadata


def test_exact_cycle_binds_materialized_frames_instead_of_workspace_parent(tmp_path, monkeypatch):
    parent = tmp_path / "source" / "source.mp4"
    parent.parent.mkdir()
    parent.write_bytes(b"long parent")
    cut = tmp_path / "selected_segment.mp4"
    cut.write_bytes(b"materialized cycle")
    sheet = tmp_path / "contact_sheet.jpg"
    sheet.write_bytes(b"cycle frames")
    crop = [16.38, 17.13]
    metadata = BasicVideoMetadata(fps=30, frame_count=22, width=320, height=240)
    clock = {
        "cropStartSeconds": crop[0], "cropEndSeconds": crop[1],
        "outputFrameCount": 22, "outputFps": 30,
    }
    monkeypatch.setattr(bake, "read_basic_video_metadata", lambda video: metadata)
    monkeypatch.setattr(source_frame_clock, "load_verified_source_frame_clock", lambda *a, **kw: clock)
    duration = bake._exact_cycle_review_duration(cut, *crop)
    assert duration == 22 / 30
    item = bake.ReviewItem(
        exercise_index=0, candidate_rank=0, loop_index=-1, exercise_name="Press",
        candidate_title="", candidate_workspace=tmp_path, preview_html_path=tmp_path / "preview.html",
        skeleton_path=tmp_path / "skeleton.json", review_video_path=cut, duration_sec=duration,
        loop_start_seconds=0.0, loop_end_seconds=duration, source_review_video_path=cut,
        source_review_start_seconds=0.0, source_review_end_seconds=duration,
        candidate={"sourceCandidateId": "P", "sourceCandidateWindowSourceSeconds": crop},
    )
    contract = {"exerciseName": "Press"}
    phase = {"required": True, "passed": True, "validationPolicyVersion": 62, "staticCameraProof": {"passed": True}}
    binding = {
        "candidateId": "P", "candidateWindowSourceSeconds": crop,
        "sourceVideoSha256": bake.file_sha256(cut), "sourceIntervalSeconds": [0.0, duration],
        "contractIdentitySha256": bake.exercise_motion_contract_prompt_sha256(contract),
        "exactPhaseReceiptSha256": bake.exact_phase_authority_sha256(phase),
        "exactPhasePolicyVersion": 62, "exactPhasePassed": True,
    }

    class Reviewer:
        settings = SimpleNamespace(llama_cpp_model="fixture")

        def caption(self, **kwargs):
            raise AssertionError("Cache-only review must not request inference")

    def verify(**changes):
        bake.validate_two_scale_source_with_caption_images(
            item, uniform_sheet_paths=[sheet], output_dir=tmp_path / "cache",
            caption_images=Reviewer().caption, exercise_motion_contract=contract,
            source_phase_metrics=phase, source_authority_binding={**binding, **changes}, cache_only=True,
        )

    with pytest.raises(bake.SourceReviewCacheMiss, match="No intact"):
        verify()
    with pytest.raises(ValueError, match="authority binding"):
        verify(sourceVideoSha256=bake.file_sha256(parent))
    with pytest.raises(ValueError, match="authority binding"):
        verify(sourceIntervalSeconds=[0.0, 0.75])
    with pytest.raises(ValueError, match="materialized frame clock"):
        bake._exact_cycle_review_duration(cut, 0.0, 0.75)
