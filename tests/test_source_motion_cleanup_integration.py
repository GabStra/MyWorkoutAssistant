"""Focused tests for fail-closed source-motion cleanup production integration.

These exercise the boundary between ``clean_source_motion`` (keyframe joints) and
the serialized ``fixedRig`` the renderer actually samples. They use no GPU and no
renderer: rig reproduction is checked with the same sampling view the playback
validator uses.
"""
import json
from pathlib import Path

import numpy as np
import pytest

from exercise_motion_pkg import source_motion_cleanup as smc
from exercise_motion_pkg.smpl_joint_names import SMPL_JOINT_NAMES

FPS = 30.0
COUNT = 24
ROOT = Path(__file__).resolve().parents[1]
RETAINED_WOODCHOPPER = ROOT / ".scratch/woodchopper-repg-fit/run17-grounding/wear_payload_native.json"
RETAINED_CALF = ROOT / ".scratch/goal-contact-continuation/astra-calf-retained-validation-v737/validated-payload.json"
RECOVERED_CALF = ROOT / ".scratch/source-motion-cleanup/recovery/calf_corrected_base.json"


# --- compact synthetic fixtures ------------------------------------------------ #

def _rest_pose():
    rest = {
        "pelvis": [0.0, 0.0, 0.0],
        "left_hip": [-0.10, 0.0, 0.0], "right_hip": [0.10, 0.0, 0.0],
        "spine1": [0.0, 0.15, 0.0], "spine2": [0.0, 0.30, 0.0], "spine3": [0.0, 0.45, 0.0],
        "left_knee": [-0.10, -0.40, 0.0], "right_knee": [0.10, -0.40, 0.0],
        "left_ankle": [-0.10, -0.80, 0.0], "right_ankle": [0.10, -0.80, 0.0],
        "left_foot": [-0.10, -0.90, 0.10], "right_foot": [0.10, -0.90, 0.10],
        "neck": [0.0, 0.55, 0.0], "left_collar": [-0.08, 0.50, 0.0], "right_collar": [0.08, 0.50, 0.0],
        "head": [0.0, 0.65, 0.0],
        "left_shoulder": [-0.20, 0.45, 0.0], "right_shoulder": [0.20, 0.45, 0.0],
        "left_elbow": [-0.45, 0.45, 0.0], "right_elbow": [0.45, 0.45, 0.0],
        "left_wrist": [-0.65, 0.45, 0.0], "right_wrist": [0.65, 0.45, 0.0],
        "left_hand": [-0.72, 0.45, 0.0], "right_hand": [0.72, 0.45, 0.0],
    }
    return np.array([rest[name] for name in SMPL_JOINT_NAMES], dtype=float)


def _swing_arms(base, amplitude=1.1, cycles=2.0):
    names = {name: i for i, name in enumerate(SMPL_JOINT_NAMES)}
    shoulder = base[names["left_shoulder"]].copy()
    arm = ["left_elbow", "left_wrist", "left_hand"]
    frames = []
    for frame in range(COUNT):
        angle = amplitude * np.sin(2.0 * np.pi * cycles * frame / COUNT)
        cosine, sine = np.cos(angle), np.sin(angle)
        rotation = np.array([[cosine, -sine, 0.0], [sine, cosine, 0.0], [0.0, 0.0, 1.0]])
        points = base.copy()
        for joint in arm:
            points[names[joint]] = shoulder + rotation @ (base[names[joint]] - shoulder)
        frames.append(points)
    return np.stack(frames)


def _rotation_spike(points, angle, frame):
    names = {name: i for i, name in enumerate(SMPL_JOINT_NAMES)}
    result = points.copy()
    shoulder = result[frame, names["left_shoulder"]].copy()
    cosine, sine = np.cos(angle), np.sin(angle)
    rotation = np.array([[cosine, -sine, 0.0], [sine, cosine, 0.0], [0.0, 0.0, 1.0]])
    for joint in ("left_elbow", "left_wrist", "left_hand"):
        index = names[joint]
        result[frame, index] = shoulder + rotation @ (result[frame, index] - shoulder)
    return result


def _hand_spike(points, angle, frame):
    """One-frame rigid spin of the left hand about the wrist (bone-length safe)."""
    names = {name: i for i, name in enumerate(SMPL_JOINT_NAMES)}
    result = points.copy()
    wrist = result[frame, names["left_wrist"]].copy()
    cosine, sine = np.cos(angle), np.sin(angle)
    rotation = np.array([[cosine, -sine, 0.0], [sine, cosine, 0.0], [0.0, 0.0, 1.0]])
    hand = names["left_hand"]
    result[frame, hand] = wrist + rotation @ (result[frame, hand] - wrist)
    return result


def _payload(points, reference=None):
    frames = []
    for index, row in enumerate(points):
        frame = {"timeSec": index / FPS,
                 "joints": {name: row[i].tolist() for i, name in enumerate(SMPL_JOINT_NAMES)}}
        if reference is not None:
            frame["sourceJoints"] = {name: reference[index][i].tolist()
                                     for i, name in enumerate(SMPL_JOINT_NAMES)}
        frames.append(frame)
    return {"fps": FPS, "jointNames": list(SMPL_JOINT_NAMES), "frames": frames}


def _peak(points, joint):
    index = SMPL_JOINT_NAMES.index(joint)
    return float(np.linalg.norm(np.diff(points[:, index], axis=0), axis=-1).max())


def _stack(payload):
    return np.asarray([[frame["joints"][name] for name in SMPL_JOINT_NAMES]
                       for frame in payload["frames"]], dtype=float)


# --- unrigged (legacy) behaviour ---------------------------------------------- #

def test_fast_source_motion_without_introduced_excess_is_untouched():
    clean = _swing_arms(_rest_pose())
    payload = _payload(clean, reference=clean)
    result, report = smc.integrate_source_motion_cleanup(payload)
    assert result is payload
    assert report["applied"] is False
    assert "sourceMotionCleanup" not in payload


def test_unrigged_cleanup_applies_and_preserves_source_authority():
    clean = _swing_arms(_rest_pose())
    spiked = _hand_spike(clean, 0.35, 11)
    payload = _payload(spiked, reference=clean)
    original_source_frames = json.dumps([f["sourceJoints"] for f in payload["frames"]], sort_keys=True)

    result, report = smc.integrate_source_motion_cleanup(payload)
    assert report["applied"] is True, report.get("reason")
    assert result is not payload
    # Source identity and timing are untouched.
    assert json.dumps([f["sourceJoints"] for f in result["frames"]], sort_keys=True) == original_source_frames
    assert result["fps"] == payload["fps"]
    assert [f["timeSec"] for f in result["frames"]] == [f["timeSec"] for f in payload["frames"]]
    # The isolated hand glitch is reduced while the genuine 2-cycle swing keeps
    # its speed (no freezing).
    cleaned = _stack(result)
    before = _stack(payload)
    hand = SMPL_JOINT_NAMES.index("left_hand")
    glitch_error_after = float(np.linalg.norm(cleaned[11, hand] - clean[11, hand]))
    glitch_error_before = float(np.linalg.norm(before[11, hand] - clean[11, hand]))
    assert glitch_error_after < glitch_error_before
    assert _peak(cleaned, "left_elbow") >= 0.9 * _peak(clean, "left_elbow")


def test_preservation_audit_rejects_source_identity_change():
    clean = _swing_arms(_rest_pose())
    spiked = _rotation_spike(clean, 0.25, 11)
    payload = _payload(spiked, reference=clean)
    candidate = json.loads(json.dumps(payload))
    candidate["frames"][0]["sourceJoints"]["left_hand"] = [9.0, 9.0, 9.0]
    audit = smc._preservation_audit(payload, candidate)
    assert audit["passed"] is False
    assert "source_identity_changed" in audit["problems"]


# --- envelope / resync fail-closed -------------------------------------------- #

def test_envelope_violation_fails_closed(monkeypatch):
    clean = _swing_arms(_rest_pose())
    spiked = _rotation_spike(clean, 0.25, 11)
    payload = _payload(spiked, reference=clean)
    calls = iter([set(), {"left_elbow"}])
    monkeypatch.setattr(smc, "_envelope_constrained_joints", lambda *a, **k: next(calls))
    result, report = smc.integrate_source_motion_cleanup(payload)
    assert result is payload
    assert report["applied"] is False
    assert report["reason"] == "articulation_envelope_violation"


def test_rig_resync_failure_fails_closed(monkeypatch):
    payload = _retained_calf_with_spike()
    if payload is None:
        pytest.skip("retained calf artifact unavailable")
    import exercise_motion_pkg.bake_and_rank as bake
    monkeypatch.setattr(bake, "_resync_fixed_rig_with_corrected_frames", lambda *a, **k: False)
    result, report = smc.integrate_source_motion_cleanup(payload)
    assert result is payload
    assert report["applied"] is False
    assert report["reason"] == "fixed_rig_resync_failed"


# --- production wiring --------------------------------------------------------- #

def test_production_tail_wires_integration(monkeypatch):
    import exercise_motion_pkg.bake_and_rank as bake
    import exercise_motion_pkg.sequence_stabilization as stabilization

    clean = _swing_arms(_rest_pose())
    payload = _payload(_hand_spike(clean, 0.35, 11), reference=clean)

    # Stub the clip-level owners that precede the tail so the real tail runs.
    monkeypatch.setattr(bake, "constrain_to_source_articulation_envelope",
                        lambda source, proposed, **kw: (proposed, {"applied": False}))
    monkeypatch.setattr(bake, "suppress_post_ik_anatomical_spikes",
                        lambda clip: (clip, {"applied": False}))
    monkeypatch.setattr(bake, "stabilize_distal_foot_heading",
                        lambda clip: (clip, {"applied": False}))
    monkeypatch.setattr(bake, "stabilize_forefoot_ground_contacts",
                        lambda clip, observed: (clip, {"applied": False}))
    monkeypatch.setattr(stabilization, "stabilize_exported_sequence",
                        lambda payload, **kw: (payload, {"applied": False,
                                                        "strategy": "stub"}))

    result, _ = bake.constrain_baked_payload_to_source_articulation(
        payload, use_controlled_motion_fit=False)
    report = result.get("sourceMotionCleanup")
    assert isinstance(report, dict)
    assert report["stage"] == "source_motion_cleanup_integration"
    assert report["applied"] is True, report.get("reason")


# --- retained artifacts -------------------------------------------------------- #

def _retained_calf_with_spike():
    """Calf rig with the pre-existing out-of-order episodes sorted, plus a baked
    one-frame arm spike, so the payload is a self-consistent rigged artifact with
    an introduced glitch the renderer would otherwise show."""
    if not RETAINED_CALF.exists():
        return None
    import exercise_motion_pkg.bake_and_rank as bake
    payload = json.loads(RETAINED_CALF.read_text())
    for side in ("left", "right"):
        track = (payload["fixedRig"].get("contactFootTracks") or {}).get(side)
        if isinstance(track, dict) and track.get("episodes"):
            track["episodes"] = sorted(track["episodes"], key=lambda e: e["startFrame"])
    names = payload["jointNames"]
    frame = 27
    angle = 0.30
    cosine, sine = np.cos(angle), np.sin(angle)
    rotation = np.array([[cosine, -sine, 0.0], [sine, cosine, 0.0], [0.0, 0.0, 1.0]])
    shoulder = np.asarray(payload["frames"][frame]["joints"]["left_shoulder"], float)
    for joint in ("left_elbow", "left_wrist", "left_hand"):
        point = np.asarray(payload["frames"][frame]["joints"][joint], float)
        payload["frames"][frame]["joints"][joint] = (shoulder + rotation @ (point - shoulder)).tolist()
    consistent = bake._resync_fixed_rig_with_corrected_frames(
        payload, payload["frames"], None, reencode_all_bones=True,
        force_reencode=True, tolerance_meters=0.01)
    assert consistent
    assert bake._fixed_rig_reproduction_error(payload, payload["frames"]) <= 0.01
    return payload


def test_rigged_cleanup_is_visible_to_the_renderer():
    payload = _retained_calf_with_spike()
    if payload is None:
        pytest.skip("retained calf artifact unavailable")
    import exercise_motion_pkg.bake_and_rank as bake
    from exercise_motion_pkg.rig_playback import sample_rig, _native_sampling_rig

    spiked_points = _stack(payload)
    result, report = smc.integrate_source_motion_cleanup(payload)
    assert report["applied"] is True, report.get("reason")
    rig = report["fixedRig"]
    # Keyframe reproduction (the renderer's validated sampling view).
    assert rig["residualReproductionErrorMeters"] <= rig["toleranceMeters"]
    # Dense playback stays on the cleaned trajectory.
    assert rig["densePlaybackErrorMeters"] <= rig["denseToleranceMeters"]
    # And the sampled rig at the glitch frame matches the cleaned joints, not the
    # pre-cleanup (spiked) joints the renderer used to show.
    frame = 27
    sampled = sample_rig(_native_sampling_rig(result), [float(frame)])[0]
    cleaned = np.asarray([result["frames"][frame]["joints"][n] for n in result["jointNames"]])
    assert np.max(np.abs(sampled - cleaned)) <= rig["toleranceMeters"]
    assert np.max(np.abs(sampled - spiked_points[frame])) > 0.005
    # Rig authority (track episode ordering/anchors) is preserved.
    assert report["preservation"]["passed"] is True


def test_retained_calf_leg_root_residual_is_diagnosed_not_faked():
    if not RETAINED_CALF.exists():
        pytest.skip("retained calf artifact unavailable")
    payload = json.loads(RETAINED_CALF.read_text())
    original = _stack(payload)
    result, report = smc.clean_source_motion(payload)
    leg = report["legContactIk"]
    assert leg["applied"] is False
    detail = leg["details"]["right"]
    # The old code simply refused with an opaque ``root_motion_not_owned``. The
    # distal solver is now attempted with the hip held as a fixed pelvis socket
    # and rejected only by a concrete preservation gate, while the unownable
    # leg-root residual is reported instead of guessed.
    assert detail.get("reason") != "root_motion_not_owned"
    assert detail.get("reason") in {
        "speed_preservation", "excess_not_reduced", "unreachable_planted_geometry",
        "bone_length_preservation", "leg_root_only_excess_not_owned",
    }
    assert detail["hipRootExcessUntouched"] > 0.0
    # A refused leg pass leaves the planted right chain byte-identical.
    cleaned = _stack(result)
    for name in ("right_hip", "right_knee", "right_ankle", "right_foot"):
        index = payload["jointNames"].index(name)
        assert np.allclose(cleaned[:, index], original[:, index], atol=1e-12)


def test_unsampleable_rig_fails_closed():
    if not RETAINED_CALF.exists():
        pytest.skip("retained calf artifact unavailable")
    payload = json.loads(RETAINED_CALF.read_text())
    # The retained calf carries native contact episodes out of ascending order,
    # so the production sampler cannot reproduce its own frames. Integration must
    # refuse rather than silently ship stale fixedRig coordinates.
    result, report = smc.integrate_source_motion_cleanup(payload)
    assert result is payload
    assert report["applied"] is False
    assert report["reason"] == "fixed_rig_unverifiable"


def test_retained_woodchopper_integrates_unrigged():
    if not RETAINED_WOODCHOPPER.exists():
        pytest.skip("retained woodchopper artifact unavailable")
    payload = json.loads(RETAINED_WOODCHOPPER.read_text())
    assert "fixedRig" not in payload
    source_before = json.dumps([f["sourceJoints"] for f in payload["frames"]], sort_keys=True)
    result, report = smc.integrate_source_motion_cleanup(
        payload, equipment_constraints={"handRelationship": "rigid_pair"})
    assert report["applied"] is True, report.get("reason")
    assert json.dumps([f["sourceJoints"] for f in result["frames"]], sort_keys=True) == source_before
    assert report["preservation"]["passed"] is True
    assert report["cleanup"]["maximumBoneLengthErrorMeters"] <= smc.MAX_BONE_ERROR_METERS


def test_pelvis_translation_is_exactly_reproduced_by_fixed_rig_root_track():
    # A pelvis translation is a rigid whole-body shift; in the shipped rig that is
    # exactly the root track (``fixedRig.coordinates[:, :3]``) that the production
    # resync writes from the keyframe root. Prove the renderer's sampled path
    # reproduces a per-frame rigid shift to machine precision. The retained calf's
    # serialized contact episodes are pre-existing malformed (see v5), which makes
    # the *full* sampler unverifiable for reasons unrelated to a pelvis DOF, so we
    # isolate the skeleton root-track representation the pelvis edit touches.
    if not RETAINED_CALF.exists():
        pytest.skip("retained calf artifact unavailable")
    import copy
    import exercise_motion_pkg.bake_and_rank as bake
    payload = json.loads(RETAINED_CALF.read_text())
    payload["fixedRig"].pop("contactFootTracks", None)
    names = payload["jointNames"]
    baseline = bake._fixed_rig_reproduction_error(payload, payload["frames"])
    assert np.isfinite(baseline) and baseline <= 1e-6
    frames = copy.deepcopy(payload["frames"])
    phase = np.arange(len(frames)) * 0.7
    deltas = 0.02 * np.sin(phase)[:, None] * np.array([1.0, 0.0, 1.0])[None, :]
    for frame, delta in zip(frames, deltas):
        for name in names:
            frame["joints"][name] = (np.asarray(frame["joints"][name], float) + delta).tolist()
    shifted = copy.deepcopy(payload)
    shifted["frames"] = frames
    consistent = bake._resync_fixed_rig_with_corrected_frames(
        shifted, frames, None, force_reencode=False,
        tolerance_meters=max(baseline, 1e-6) + 1e-6)
    assert consistent
    assert bake._fixed_rig_reproduction_error(shifted, frames) <= 1e-6
    assert smc._dense_rig_reproduction_error(shifted) <= smc.DENSE_RIG_REPRODUCTION_TOLERANCE_METERS


def test_retained_cases_report_pelvis_policy_honestly():
    # Neither retained artifact admits a pelvis edit: the woodchopper's root motion
    # is source-faithful (below the material floor) and the calf's introduced root
    # translation coincides with a planted foot, so it is reported, not forced.
    if not RETAINED_WOODCHOPPER.exists() or not RETAINED_CALF.exists():
        pytest.skip("retained artifacts unavailable")
    wood = json.loads(RETAINED_WOODCHOPPER.read_text())
    _, wood_report = smc.clean_source_motion(
        wood, equipment_constraints={"handRelationship": "rigid_pair"})
    assert wood_report["pelvisCleanup"]["translation"]["applied"] is False
    assert wood_report["pelvisCleanup"]["translation"]["reason"] == "source_faithful_below_material"

    calf = json.loads(RETAINED_CALF.read_text())
    _, calf_report = smc.clean_source_motion(calf)
    translation = calf_report["pelvisCleanup"]["translation"]
    assert translation["applied"] is False
    # The coupled root/leg solver is attempted and refused by a concrete
    # physical gate, not the old opaque "blocked_by_planted_contact": on this
    # artifact the straight planted leg has no slack to absorb the root move.
    assert translation["reason"] in {"unreachable_planted_leg", "speed_preservation"}
    assert translation["blockedFrames"]
    assert calf_report["pelvisCleanup"]["rotation"]["applied"] is False


def test_recovered_calf_root_is_contact_supported_not_locally_cleanable():
    # The recovered candidate (current producer episode order) is the canonical
    # base for whole-body cleanup. Its pelvis track is a large arc produced by a
    # fully extended leg pivoting about a pinned, flat sole; that path is
    # contact-supported geometry, not source translation, and the local coupled
    # solver cannot remove its sharper kinks without breaking the sole or adding
    # knee speed. Cleanup still applies to the upper body; the root/leg stage
    # reports the concrete physical refusal and leaves the planted chains intact.
    if not RECOVERED_CALF.exists():
        pytest.skip("recovered calf candidate unavailable")
    payload = json.loads(RECOVERED_CALF.read_text())
    names = payload["jointNames"]
    original = _stack(payload)
    result, report = smc.clean_source_motion(payload)
    assert report["applied"] is True, report.get("reason")
    translation = report["pelvisCleanup"]["translation"]
    assert translation["applied"] is False
    assert translation["reason"] in {"unreachable_planted_leg", "speed_preservation"}
    assert translation.get("coupled_speedFailure") or translation.get("coupled_reachClampedFrames") is not None
    cleaned = _stack(result)
    for name in ("right_hip", "right_knee", "right_ankle", "right_foot"):
        index = names.index(name)
        assert np.allclose(cleaned[:, index], original[:, index], atol=1e-12)


def test_coupled_root_leg_edit_resyncs_recovered_fixed_rig_exactly():
    # Forcing a large coupled edit (test-only relaxed speed gate) proves the
    # reusable root/leg representation on the real recovered rig: the shared
    # resync owner must re-derive the shin and its compensating foot rotation so
    # the held sole is reproduced exactly at keyframes and in dense playback.
    if not RECOVERED_CALF.exists():
        pytest.skip("recovered calf candidate unavailable")
    import copy

    import exercise_motion_pkg.bake_and_rank as bake
    from exercise_motion_pkg.physical_validation import body_scale
    from exercise_motion_pkg.rig_playback import _native_sampling_rig, sample_rig

    payload = json.loads(RECOVERED_CALF.read_text())
    names = payload["jointNames"]
    points = _stack(payload)
    reference = np.asarray([[frame["sourceJoints"][name] for name in names]
                            for frame in payload["frames"]], float)
    protected, planted, _ = smc._support_contact_info(payload, names, len(points))
    root = names.index("pelvis")
    scale = float(body_scale(points, names))
    excess = smc._pelvis_translation_excess(
        points, reference, root, body_scale_m=scale, reference_allowance=1.25,
        floor_ratio=0.0006, cyclic=False)
    candidate_points, report = smc._coupled_root_leg_translation(
        points, reference, names, planted, excess, root_index=root,
        control_radius=2, floor=0.004 * scale, cyclic=False,
        max_speed_growth=10.0)
    assert report["applied"] is True, report.get("reason")
    # The sole is authoritative.
    for side in ("right",):
        for part in ("ankle", "foot"):
            index = names.index(f"{side}_{part}")
            assert np.allclose(candidate_points[:, index], points[:, index], atol=1e-12)

    candidate = copy.deepcopy(payload)
    for frame, row in zip(candidate["frames"], candidate_points):
        frame["joints"].update({name: row[i].tolist() for i, name in enumerate(names)})
    changed = smc._changed_bone_names(payload, candidate, names)
    assert "right_knee" in changed and "right_ankle" in changed
    # Compensating foot rotation must be included or FK rotates the held sole.
    assert "right_foot" in changed
    baseline = bake._fixed_rig_reproduction_error(payload, payload["frames"])
    consistent = bake._resync_fixed_rig_with_corrected_frames(
        candidate, candidate["frames"], None, baseline_error=baseline,
        reencode_bones=set(changed), force_reencode=True,
        tolerance_meters=smc.RIG_REPRODUCTION_TOLERANCE_METERS)
    assert consistent is True
    assert bake._fixed_rig_reproduction_error(candidate, candidate["frames"]) <= (
        smc.RIG_REPRODUCTION_TOLERANCE_METERS)
    assert smc._dense_rig_reproduction_error(candidate) <= (
        smc.DENSE_RIG_REPRODUCTION_TOLERANCE_METERS)
    sampled = sample_rig(_native_sampling_rig(candidate),
                         np.arange(len(candidate_points), dtype=float))
    assert np.max(np.abs(sampled - candidate_points)) <= (
        smc.RIG_REPRODUCTION_TOLERANCE_METERS)


def test_recovered_calf_integrates_and_renders_cleaned_pose():
    # End-to-end CPU proof on the recovered candidate: integration resyncs the
    # fixed rig, the sampler reproduces the cleaned keyframes, and the planted
    # foot is unchanged. No GPU reconstruction and no renderer files involved.
    if not RECOVERED_CALF.exists():
        pytest.skip("recovered calf candidate unavailable")
    from exercise_motion_pkg.rig_playback import sample_rig, _native_sampling_rig
    payload = json.loads(RECOVERED_CALF.read_text())
    names = payload["jointNames"]
    original = _stack(payload)
    result, report = smc.integrate_source_motion_cleanup(payload)
    assert report["applied"] is True, report.get("reason")
    assert report["preservation"]["passed"] is True
    fixed = report["fixedRig"]
    assert fixed["consistent"] is True
    assert fixed["residualReproductionErrorMeters"] <= fixed["toleranceMeters"]
    assert fixed["densePlaybackErrorMeters"] <= fixed["denseToleranceMeters"]
    cleaned = _stack(result)
    foot = names.index("right_foot")
    assert np.allclose(cleaned[:, foot], original[:, foot], atol=1e-12)
    frame = 27
    sampled = sample_rig(_native_sampling_rig(result), [float(frame)])[0]
    keyframe = cleaned[frame]
    assert np.max(np.abs(sampled - keyframe)) <= fixed["toleranceMeters"]


def test_recovered_calf_merges_source_and_baked_contact_authority():
    # The recovered calf carries both a source observation (right_foot planted)
    # and the serialized baked track that pins the same sole. The merged mask is
    # identical to the source-only mask, so the delivered artifact is unchanged:
    # the planted-leg pass is still attempted and still refuses on a concrete
    # physical gate (the leg is ~full-reach), never forced.
    if not RECOVERED_CALF.exists():
        pytest.skip("recovered calf candidate unavailable")
    payload = json.loads(RECOVERED_CALF.read_text())
    names = payload["jointNames"]
    count = len(payload["frames"])
    mask, planted, report = smc._support_contact_info(payload, names, count)
    assert report["source"] == "sourceFootSupportEvidence+bakedContactFootTracks"
    assert report["protectedJointNames"] == ["right_foot"]
    assert int(planted["right"].sum()) == count
    assert int(planted["left"].sum()) == 0

    result, integration = smc.integrate_source_motion_cleanup(payload)
    assert integration["applied"] is True, integration.get("reason")
    leg = integration["cleanup"]["legContactIk"]
    assert leg["applied"] is False
    assert leg["details"]["right"]["reason"] in {
        "speed_preservation", "unreachable_planted_geometry", "excess_not_reduced"}
    # Planted chain untouched and the renderer reproduces the cleaned upper body.
    cleaned = _stack(result)
    original = _stack(payload)
    for name in ("right_hip", "right_knee", "right_ankle", "right_foot"):
        index = names.index(name)
        assert np.allclose(cleaned[:, index], original[:, index], atol=1e-12)
    fixed = integration["fixedRig"]
    assert fixed["residualReproductionErrorMeters"] <= fixed["toleranceMeters"]
    assert fixed["densePlaybackErrorMeters"] <= fixed["denseToleranceMeters"]
