from exercise_motion_pkg.failure_summary import earliest_actionable_failure as headline


def test_headline_names_owning_stage_and_reason():
    assert headline({"candidateResults": [{"status": "failed", "failures": [
        {"reason": "candidate_failed", "failureStage": "reconstruction",
         "message": "prepared source video has no verified source frame clock\nTraceback"}]}]}
    ) == "Reconstruction: prepared source video has no verified source frame clock"
    assert headline({"candidateResults": [{
        "status": "rejected_source_support_contract", "activeStage": "raw_reconstruction_validation",
        "failures": [{"reason": "source_support_contact_readiness_incomplete",
                      "details": ["source_support_contact_evidence_incomplete"]}]}]}
    ) == ("Source evidence: source_support_contact_readiness_incomplete "
          "(source_support_contact_evidence_incomplete)")


def test_headline_handles_empty_manifest():
    assert headline({}) == "No candidate result recorded."


def test_workspace_headline_uses_the_newest_attempt_not_the_stale_selection_manifest(tmp_path):
    import json, os
    from exercise_motion_pkg.failure_summary import earliest_actionable_failure_from_path

    stale = tmp_path / "selection_manifest.json"
    stale.write_text(json.dumps({"candidateResults": [{"status": "failed", "failures": [
        {"failureStage": "reconstruction", "message": "old clock failure"}]}]}), encoding="utf-8")
    current = tmp_path / "w1" / "review" / "bake_manifest.json"
    current.parent.mkdir(parents=True)
    current.write_text(json.dumps({"status": "rejected_raw_reconstruction_validation", "failures": [
        {"reason": "raw_reconstruction_motion_validation_failed",
         "rejectionReasons": ["raw_reconstruction_kinematic_artifact"]}]}), encoding="utf-8")
    os.utime(stale, (1, 1))
    assert earliest_actionable_failure_from_path(tmp_path) == (
        "Candidate: raw_reconstruction_motion_validation_failed (raw_reconstruction_kinematic_artifact)")
    assert earliest_actionable_failure_from_path(stale) == "Reconstruction: old clock failure"


def test_recorded_time_in_the_manifest_beats_file_modification_time(tmp_path):
    import json, os
    from exercise_motion_pkg.failure_summary import earliest_actionable_failure_from_path

    def write(path, generated_at, message, mtime):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"generatedAt": generated_at, "candidateResults": [{
            "status": "failed", "failures": [{"failureStage": "reconstruction", "message": message}]}]}),
            encoding="utf-8")
        os.utime(path, (mtime, mtime))

    # The older attempt was touched later (e.g. copied); its recorded time is still older.
    write(tmp_path / "selection_manifest.json", "2026-12-14T22:00:00+00:00", "older attempt", 2_000_000_000)
    write(tmp_path / "attempt_manifests" / "selection_manifest.attempt-01.x.json",
          "2026-12-15T08:00:00+00:00", "current attempt", 1_000_000_000)
    assert earliest_actionable_failure_from_path(tmp_path) == "Reconstruction: current attempt"


def test_fit_failure_exposes_nested_playback_checks():
    fit = {"reason": "validation_failed", "failedChecks": ["jerk", "playback"],
           "failedPlaybackChecks": ["materialShoes", "canonicalMaterialShoes"]}
    result = {"status": "failed", "failures": [{"reason": "support_unrepaired", "fitFailure": fit}]}
    assert "jerk, playback: materialShoes, canonicalMaterialShoes" in headline({"candidateResults": [result]})


def test_baked_validation_headline_leads_with_owning_reason_not_wrapper_or_scene_consequence():
    manifest = {"candidateResults": [{"status": "rejected_baked_motion_validation", "failures": [{
        "reason": "baked_motion_validation_failed",
        "rejectionReasons": ["materialized_pre_render_rejected", "controlled_motion_fit_rejected",
                             "equipment_scene_missing_or_invalid",
                             "equipment_scene_detail:missing stationary bench",
                             "bilateral_elbow_excursion_unconfirmed"]}]}]}
    assert headline(manifest).endswith(
        "baked_motion_validation_failed (controlled_motion_fit_rejected, bilateral_elbow_excursion_unconfirmed)")
