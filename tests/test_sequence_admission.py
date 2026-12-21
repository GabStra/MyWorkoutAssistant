"""Final admission remains independent of the skeletal projection."""
import pytest

from exercise_motion_pkg import candidate_validation, sequence_stabilization


@pytest.mark.parametrize("introduced", [False, True])
def test_stabilization_only_rejects_new_severe_classes(monkeypatch, introduced):
    payload = {"frames": []}
    candidate = {"frames": []}
    projection = {"applied": True, "reason": "validated_sequence_stabilization"}
    calls = []

    def propose(original, *, max_evaluations, timeout_seconds):
        assert original is payload
        assert (max_evaluations, timeout_seconds) == (11, 0.25)
        return candidate, projection

    def metrics(value):
        calls.append(value)
        reasons = ["existing"]
        if value is candidate and introduced:
            reasons.append("new")
        return {"severeArtifact": True, "artifactReasons": reasons}

    monkeypatch.setattr(sequence_stabilization, "_propose_stabilized_sequence", propose)
    monkeypatch.setattr(candidate_validation, "compute_kinematic_plausibility_metrics_from_payload", metrics)
    result, report = sequence_stabilization.stabilize_exported_sequence(
        payload, max_evaluations=11, timeout_seconds=0.25,
    )
    assert len(calls) == 2 and calls[0] is candidate and calls[1] is payload
    if introduced:
        assert result is payload and report["applied"] is False
        assert report["reason"] == "final_kinematic_gate_rejected"
        assert report["artifactReasons"] == ["new"]
        assert "outputPoseDigest" not in report
    else:
        assert result is candidate and report["applied"] is True
        assert report["outputPoseDigest"] == sequence_stabilization.pose_digest(candidate)
