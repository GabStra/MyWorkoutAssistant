"""Focused causal tests for source-observed grounded support.

The producer must (1) ground a floating foot using observed support, (2) never
carry a correction into a phase without observed support, (3) keep the
correction temporally smooth across the cyclic seam, (4) never push a sample
below the floor, and (5) realise the drop through a bone-length-preserving leg
IK that leaves a zero correction and a heel-up pivot exactly unchanged.
"""
import numpy as np

from exercise_motion_pkg.source_grounded_support import (
    _bone_directions,
    _restore_unchanged_track_directions,
    _track_directions,
    bridge_short_support_gaps,
    grounded_correction_field,
    grounded_leg_reach_deficit,
    observed_ground_support_masks,
    observed_patch_ground_masks,
    realize_bilateral_root_articulation,
    realize_leg_grounding,
)


def test_correction_field_grounds_supported_float_without_penetration():
    gap = np.full(41, 0.03)
    gap[20] = 0.0
    support = np.ones(41, dtype=bool)
    delta = grounded_correction_field(gap, support, sigma=1.0, floor_tolerance=0.002)
    residual = gap - delta
    assert residual.min() >= -0.002 - 1e-12                 # never penetrate
    assert np.max(np.abs(residual[np.abs(gap - 0.03) < 1e-12])) < 0.02  # float removed


def test_correction_field_does_not_fabricate_grounding_without_support():
    gap = np.array([0.0, 0.0, 0.08, 0.08, 0.0, 0.0])
    support = np.array([True, True, False, False, False, True])
    delta = grounded_correction_field(gap, support, sigma=1.0, cyclic=False)
    # Unobserved frames receive no drop even though the measured gap is large.
    assert np.all(delta[~support] == 0.0)


def test_correction_field_is_cyclic_and_bounded_at_the_seam():
    n = 61
    gap = np.concatenate([np.linspace(0.03, 0.0, 30), np.linspace(0.0, 0.03, 31)])
    support = np.ones(n, dtype=bool)
    delta = grounded_correction_field(gap, support, sigma=2.0, cyclic=True)
    # A cyclic field cannot snap between the two seam-adjacent samples.
    assert abs(delta[0] - delta[-1]) < 0.02
    curvature = np.abs(np.roll(delta, 1) - 2 * delta + np.roll(delta, -1))
    assert curvature.max() < 0.05


def test_realize_leg_grounding_preserves_bone_lengths_and_lowers_ankle():
    names = ["left_hip", "left_knee", "left_ankle", "left_foot"]
    hip = np.array([0.0, 0.80, 0.0])
    knee = np.array([0.0, 0.55, 0.22])
    ankle = np.array([0.0, 0.10, 0.0])
    toe = np.array([0.10, 0.05, 0.12])
    points = np.stack([hip, knee, ankle, toe])[None]
    delta = np.array([0.03])
    out, reachable = realize_leg_grounding(points, names, "left", delta)
    assert reachable.all()
    before = points[0]
    after = out[0]
    for a, b in (("hip", "knee"), ("knee", "ankle"), ("ankle", "foot")):
        lb = np.linalg.norm(before[names.index("left_" + a)] - before[names.index("left_" + b)])
        la = np.linalg.norm(after[names.index("left_" + a)] - after[names.index("left_" + b)])
        assert abs(la - lb) < 1e-5
    assert after[names.index("left_ankle"), 1] < before[names.index("left_ankle"), 1] - 0.02
    assert after[names.index("left_hip"), 1] == before[names.index("left_hip"), 1]


def test_realize_leg_grounding_reaches_toe_via_foot_bone_not_thigh_plus_shin():
    """A steep toe-down foot is reachable even when hip->toe exceeds thigh+shin.

    The rigid ankle->foot bone already spans the lower part of the hip->toe
    distance, so the ankle drop must use hip->ankle-target reach (what
    ``realize_leg_grounding`` checks), never the foot-blind hip->toe span. The
    foot-blind span wrongly demands a body drop of about the foot length and is
    the defect that inflated the mid-cycle root compression to ~15.8 cm.
    """
    names = ["left_hip", "left_knee", "left_ankle", "left_foot"]
    hip = np.array([0.0, 0.80, 0.0])
    knee = np.array([0.0, 0.42, 0.10])
    ankle = np.array([0.0, 0.05, 0.0])
    toe = ankle + np.array([0.02, -0.125, 0.0])       # foot points steeply down
    points = np.stack([hip, knee, ankle, toe])[None]
    leg = np.linalg.norm(knee - hip) + np.linalg.norm(ankle - knee)
    hip_to_toe = np.linalg.norm(toe - hip)
    hip_to_ankle = np.linalg.norm(ankle - hip)
    assert hip_to_toe > leg + 0.05       # naive foot-blind span over-states reach
    assert hip_to_ankle <= leg + 1e-9    # true ankle reach is within the leg
    _, reachable = realize_leg_grounding(points, names, "left", np.array([0.0]))
    assert reachable.all()


def test_realize_leg_grounding_zero_delta_is_identity_and_pivot_preserved():
    names = ["left_hip", "left_knee", "left_ankle", "left_foot"]
    points = np.array([[[0.0, 0.80, 0.0], [0.0, 0.42, 0.0],
                        [0.0, 0.05, 0.0], [0.20, 0.35, 0.0]]])
    out, reachable = realize_leg_grounding(points, names, "left", np.array([0.0]))
    assert reachable.all()
    np.testing.assert_allclose(out[0, [0, 1, 2, 3]], points[0], atol=1e-9)


def test_observed_masks_use_visible_level_heel_and_reject_heel_up():
    frames = []
    def add(heel_y, conf):
        frames.append({"joints": {
            "left_heel": {"image": [0.30, heel_y], "confidence": conf},
            "left_toe": {"image": [0.40, 0.50], "confidence": 0.95},
        }})
    for _ in range(4):
        add(0.50, 0.9)       # 0-3 flat, visible
    for _ in range(2):
        add(0.40, 0.9)       # 4-5 heel-up, visible -> reject
    for _ in range(2):
        add(0.50, 0.5)       # 6-7 hidden heel -> neither
    for _ in range(3):
        add(0.50, 0.9)       # 8-10 flat, visible
    observations = {"imageWidth": 640, "imageHeight": 360, "frames": frames}
    masks = observed_ground_support_masks(observations, sides=("left",))["left"]
    assert masks["full_sole"][[0, 1, 2, 3, 8, 9, 10]].all()
    assert not masks["full_sole"][4] and not masks["full_sole"][5]
    assert masks["reject"][[4, 5]].all()
    assert not masks["full_sole"][[6, 7]].any() and not masks["reject"][[6, 7]].any()


def test_track_directions_restored_when_foot_orientation_is_unchanged():
    # The renderer requires contact-track ``directions`` perpendicular to
    # ``sideAxes``.  A pure vertical grounding translation must not overwrite the
    # native track directions with the ankle->toe bone direction.
    names = ["left_ankle", "left_foot"]
    frame = {"joints": {"left_ankle": [0.0, 0.1, 0.0], "left_foot": [0.1, 0.0, 0.0]}}
    payload = {
        "jointNames": names,
        "frames": [frame],
        "fixedRig": {"contactFootTracks": {"left": {
            "directions": [[0.7415, -0.2332, -0.6291]],
            "sideAxes": [[0.6606, 0.0901, 0.7453]],
        }}},
    }
    original_tracks = _track_directions(payload)
    original_bones = _bone_directions(payload, ["left"], names)
    # Simulate a resync that replaced directions with the bone direction.
    payload["fixedRig"]["contactFootTracks"]["left"]["directions"] = [[1.0, 0.0, 0.0]]
    _restore_unchanged_track_directions(payload, original_tracks, original_bones)
    np.testing.assert_allclose(
        payload["fixedRig"]["contactFootTracks"]["left"]["directions"],
        [[0.7415, -0.2332, -0.6291]], atol=1e-12)


def _synthetic_patch_evidence(*, left_runs, right_runs, count=12):
    """Build minimal foot-patch evidence with per-frame heel/toe image points."""
    def observation(index, heel_y, toe_y, heel_x=0.40, toe_x=0.55):
        return {
            "sourceFrameIndex": index,
            "heelImagePoint": [heel_x, heel_y],
            "heelConfidence": 0.95,
            "toeImagePoint": [toe_x, toe_y],
            "toeConfidence": 0.95,
        }

    def side(runs):
        heel_rows, ray_rows = [], []
        for start, end, state in runs:
            for index in range(start, end + 1):
                toe_y = 0.90
                if state == "full_sole":
                    heel_rows.append(observation(index, 0.90, toe_y))
                elif state == "heel_up":
                    heel_rows.append(observation(index, 0.70, toe_y))
                # "occluded": no heel observation, toe observation only.
                ray_rows.append({"sourceFrameIndex": index,
                                 "toeImagePoint": [0.55, toe_y],
                                 "confidence": 0.95})
        return {"heelImageObservations": heel_rows, "rayObservations": ray_rows,
                "states": ["unknown"] * count}

    return {
        "footPatchEvidence": {
            "available": True, "sourceFrameCount": count,
            "imageWidth": 480, "imageHeight": 640,
            "feet": {"left": side(left_runs), "right": side(right_runs)},
        },
        "contacts": [],
    }


def test_observed_patch_masks_use_stored_heel_visibility():
    evidence = _synthetic_patch_evidence(
        left_runs=[(0, 5, "full_sole"), (6, 7, "occluded"), (8, 11, "heel_up")],
        right_runs=[(0, 11, "heel_up")],
    )
    masks = observed_patch_ground_masks(evidence)
    assert masks is not None
    left = masks["left"]
    assert left["full_sole"][:6].all() and not left["full_sole"][6:].any()
    assert left["reject"][8:].all() and not left["reject"][:8].any()
    # Occluded frames are neither a full sole nor a reliable heel-up pivot.
    assert not left["full_sole"][6:8].any() and not left["reject"][6:8].any()
    # The whole-side stale "heel_unobserved" scalar is not consulted: right is
    # a genuine heel-up toe pivot, never a fabricated flat sole.
    assert not masks["right"]["full_sole"].any()


def test_promote_replaces_only_matching_inferred_height_only():
    from exercise_motion_pkg.source_grounded_support import (
        promote_observed_ground_support,
    )

    evidence = _synthetic_patch_evidence(
        left_runs=[(0, 5, "full_sole"), (6, 7, "occluded"), (8, 11, "heel_up")],
        right_runs=[(0, 11, "heel_up")],
    )
    height_source = (
        "exact_visual_contact_and_independent_stationary_ankle_height_only")
    # Two inferred obligations: one over observed full sole (0-5), one over an
    # occluded span (6-7) that must be preserved unresolved.
    evidence["contacts"] = [
        {"jointName": "left_foot", "contactState": "toe_only",
         "contactMotion": "stationary", "verticalOnly": True,
         "worldHeightResolved": False, "source": height_source,
         "_fitFrameBounds": [0, 5], "_fitFrameCount": 12},
        {"jointName": "left_foot", "contactState": "toe_only",
         "contactMotion": "stationary", "verticalOnly": True,
         "worldHeightResolved": False, "source": height_source,
         "_fitFrameBounds": [6, 7], "_fitFrameCount": 12},
    ]
    promoted = promote_observed_ground_support(evidence)
    left = [c for c in promoted["contacts"] if c.get("jointName") == "left_foot"]
    resolved = [c for c in left if c.get("contactState") == "full_sole"]
    assert len(resolved) == 1
    assert resolved[0]["_fitFrameBounds"] == [0, 5]
    assert resolved[0]["worldHeightResolved"] is True
    assert resolved[0]["verticalOnly"] is False
    assert resolved[0]["anchorGroupId"]
    # The occluded inferred obligation is preserved exactly, unresolved.
    unresolved = [c for c in left if c.get("verticalOnly") is True]
    assert len(unresolved) == 1 and unresolved[0]["_fitFrameBounds"] == [6, 7]
    # The fully replaced inferred row is gone (no duplicate height-only row).
    assert not any(c.get("verticalOnly") is True
                   and c.get("_fitFrameBounds") == [0, 5] for c in left)


def test_promote_never_promotes_occluded_frames():
    from exercise_motion_pkg.source_grounded_support import (
        promote_observed_ground_support,
    )

    evidence = _synthetic_patch_evidence(
        left_runs=[(0, 1, "full_sole"), (2, 9, "occluded"), (10, 11, "heel_up")],
        right_runs=[(0, 11, "heel_up")],
    )
    height_source = (
        "exact_visual_contact_and_independent_stationary_ankle_height_only")
    evidence["contacts"] = [
        {"jointName": "left_foot", "contactState": "toe_only",
         "contactMotion": "stationary", "verticalOnly": True,
         "worldHeightResolved": False, "source": height_source,
         "_fitFrameBounds": [2, 9], "_fitFrameCount": 12},
    ]
    promoted = promote_observed_ground_support(evidence)
    left = [c for c in promoted["contacts"] if c.get("jointName") == "left_foot"]
    assert all(c.get("verticalOnly") is True for c in left)
    assert not any(c.get("contactState") == "full_sole" for c in left)


def test_promote_returns_input_without_observation_evidence():
    from exercise_motion_pkg.source_grounded_support import (
        promote_observed_ground_support,
    )

    evidence = {"contacts": [{"jointName": "left_foot", "verticalOnly": True}]}
    assert promote_observed_ground_support(evidence) is evidence

def test_promote_emits_native_clock_contract_and_expands_visible_run():
    from exercise_motion_pkg.source_grounded_support import (
        promote_observed_ground_support,
    )

    evidence = _synthetic_patch_evidence(
        left_runs=[(0, 1, "occluded"), (2, 5, "full_sole"), (6, 11, "occluded")],
        right_runs=[(0, 11, "heel_up")],
    )
    evidence["footPatchEvidence"]["sourceVideoSha256"] = "a" * 64
    height_source = (
        "exact_visual_contact_and_independent_stationary_ankle_height_only")
    evidence["contacts"] = [
        {"jointName": "left_foot", "contactState": "toe_only",
         "contactMotion": "stationary", "verticalOnly": True,
         "worldHeightResolved": False, "source": height_source,
         "_fitFrameBounds": [4, 5], "_fitFrameCount": 12},
    ]
    promoted = promote_observed_ground_support(evidence)
    resolved = [c for c in promoted["contacts"]
                if c.get("jointName") == "left_foot"
                and c.get("contactState") == "full_sole"]
    assert len(resolved) == 1
    contact = resolved[0]
    # The promoted stance covers the whole visible contiguous full-sole run,
    # not only the inferred sub-span it replaced.
    assert contact["sourceFrameBounds"] == [2, 5]
    assert contact["_fitFrameBounds"] == [2, 5]
    # The shared fit clock re-times this row from these native fields; without
    # them the fit-local view recomputes an empty _fitFrameRuns and never pins.
    assert contact["sourceVideoSha256"] == "a" * 64
    assert contact["sourceFrameCount"] == 12
    assert contact["supportKind"] == "observed_source_stance_interval"
    # Occluded frames are still never promoted.
    assert not any(c.get("contactState") == "full_sole"
                   and c.get("_fitFrameBounds", [0, 0])[0] < 2
                   for c in promoted["contacts"])


def test_bridge_short_support_gaps_fills_bounded_island():
    support = np.array([True, True, False, False, True, True])
    clearance = np.array([0.010, 0.012, 0.020, 0.015, 0.013, 0.011])
    bridged_support, bridged = bridge_short_support_gaps(
        support, clearance, max_frames=2, cyclic=False)
    assert bridged.tolist() == [False, False, True, True, False, False]
    assert bridged_support.all()


def test_bridge_short_support_gaps_rejects_long_high_or_edge_islands():
    # A four-frame run exceeds max_frames=3.
    support = np.array([True, False, False, False, False, True])
    clearance = np.full(6, 0.01)
    bridged_support, bridged = bridge_short_support_gaps(
        support, clearance, max_frames=3, cyclic=False)
    assert not bridged.any() and not bridged_support[1:5].any()

    # A brief island whose clearance is airborne is not contact exhaustion.
    support = np.array([True, False, True])
    clearance = np.array([0.01, 0.20, 0.01])
    _, bridged = bridge_short_support_gaps(support, clearance, max_frames=2, cyclic=False)
    assert not bridged.any()

    # A large boundary jump is a genuine rising/falling trajectory.
    clearance = np.array([0.01, 0.03, 0.08])
    _, bridged = bridge_short_support_gaps(support, clearance, max_frames=2, cyclic=False)
    assert not bridged.any()

    # With a non-cyclic mask, edge runs have no two-sided support and stay unknown.
    support = np.array([False, False, True, True, False, False])
    clearance = np.full(6, 0.01)
    _, bridged = bridge_short_support_gaps(support, clearance, max_frames=2, cyclic=False)
    assert not bridged.any()


def test_bridge_short_support_gaps_is_cyclic_across_the_seam():
    support = np.array([False, False, True, True, False, False])
    clearance = np.full(6, 0.01)
    bridged_support, bridged = bridge_short_support_gaps(
        support, clearance, max_frames=4, cyclic=True)
    # The four-frame run wraps the seam and is bounded by support on both sides.
    assert bridged.tolist() == [True, True, False, False, True, True]
    assert bridged_support.all()


def test_correction_field_bridges_brief_island_only_when_requested():
    gap = np.array([0.030, 0.030, 0.040, 0.040, 0.030, 0.030])
    support = np.array([True, True, False, False, True, True])
    without = grounded_correction_field(gap, support, sigma=0.5, cyclic=False)
    assert np.all(without[~support] == 0.0)
    with_bridge = grounded_correction_field(
        gap, support, sigma=0.5, cyclic=False, bridge_max_frames=2)
    assert np.all(with_bridge[2:4] > 0.02)


def test_correction_field_does_not_bridge_airborne_island():
    gap = np.array([0.030, 0.030, 0.200, 0.200, 0.030, 0.030])
    support = np.array([True, True, False, False, True, True])
    delta = grounded_correction_field(
        gap, support, sigma=0.5, cyclic=False, bridge_max_frames=2)
    assert np.all(delta[2:4] == 0.0)


def test_grounded_leg_reach_deficit_uses_foot_aware_reach_and_bend_margin():
    names = ["left_hip", "left_knee", "left_ankle", "left_foot"]
    hip = np.array([0.0, 0.85, 0.0])
    knee = np.array([0.0, 0.45, 0.0])
    ankle = np.array([0.0, 0.05, 0.0])
    toe = np.array([0.0, 0.05, 0.10])
    points = np.stack([hip, knee, ankle, toe])[None]
    gap = np.array([0.0])
    support = np.array([True])
    deficit = grounded_leg_reach_deficit(
        points, names, "left", gap, support, knee_bend_margin_m=0.010)
    # thigh = shin = 0.40 m, hip->ankle is exactly 0.80 m, so the bend margin
    # itself is the required drop; the foot bone must not be double-counted.
    assert deficit.shape == (1,)
    assert abs(float(deficit[0]) - 0.010) < 1e-9
    without_margin = grounded_leg_reach_deficit(
        points, names, "left", gap, support, knee_bend_margin_m=0.0)
    assert abs(float(without_margin[0])) < 1e-9
    unobserved = grounded_leg_reach_deficit(
        points, names, "left", gap, np.array([False]), knee_bend_margin_m=0.010)
    assert float(unobserved[0]) == 0.0

def _bilateral_leg_pose(hip_y_left, hip_y_right, *, thigh=0.5, shin=0.5,
                        foot=0.15, toe_z=0.2):
    """Build a two-leg pose whose knees are solved from the given hip heights."""
    from exercise_motion_pkg.foot_kinematics import _flat_leg_pose, _source_knee_poles

    names = ["pelvis", "left_hip", "left_knee", "left_ankle", "left_foot",
             "right_hip", "right_knee", "right_ankle", "right_foot"]
    pose = np.zeros((len(names), 3))
    for side, x, hip_y in (("left", -0.1, hip_y_left), ("right", 0.1, hip_y_right)):
        hip = np.array([x, hip_y, 0.0])
        toe = np.array([x, 0.0, toe_z])
        ankle = np.array([x, 0.0, toe_z - foot])
        knees, ankles, _, distance = _flat_leg_pose(
            hip[None], toe[None], np.array([[0.0, 0.0, 1.0]]), thigh, shin, foot,
            knee_poles=_source_knee_poles(
                hip[None], np.array([[x, hip_y - 0.4, 0.0]]), ankle[None]),
            source_axes=ankle[None] - hip[None])
        assert distance[0] <= thigh + shin + 1e-6
        for part, value in (("hip", hip), ("knee", knees[0]),
                            ("ankle", ankles[0]), ("foot", toe)):
            pose[names.index(f"{side}_{part}")] = value
    return pose[None], names


def _leg_lengths(pose, names, side):
    joints = {part: names.index(f"{side}_{part}")
              for part in ("hip", "knee", "ankle", "foot")}
    return tuple(float(np.linalg.norm(pose[joints[a]] - pose[joints[b]]))
                 for a, b in (("hip", "knee"), ("knee", "ankle"), ("ankle", "foot")))


def test_bilateral_root_articulation_recovers_symmetric_knee_rigidly():
    reference, _ = _bilateral_leg_pose(0.99, 0.99)
    current, names = _bilateral_leg_pose(0.93, 0.93)
    support = {side: np.ones(1, dtype=bool) for side in ("left", "right")}
    out, reachable, receipt = realize_bilateral_root_articulation(
        current, names, ("left", "right"), support, reference,
        max_root_offset=0.1, samples=401)
    for side in ("left", "right"):
        assert reachable[side].all()
        assert receipt["sides"][side]["afterMaxErrorDegrees"] < 0.05
        # The foot stays fixed (sole floor + orientation), every bone length is
        # preserved and pelvis-to-hip remains rigid.
        foot = names.index(f"{side}_foot")
        assert np.allclose(out[0, foot], current[0, foot])
        assert np.allclose(_leg_lengths(out[0], names, side),
                           _leg_lengths(current[0], names, side), atol=1e-9)
        hip = names.index(f"{side}_hip")
        assert np.isclose(np.linalg.norm(out[0, hip] - out[0, 0]),
                          np.linalg.norm(current[0, hip] - current[0, 0]),
                          atol=1e-9)
    # Both legs request the same raise, so the shared root offset is exact.
    assert abs(receipt["maxRootOffsetMeters"] - 0.06) < 0.002


def test_bilateral_root_articulation_reports_shared_offset_residual():
    # The two legs need different raises; one shared root offset cannot satisfy
    # both, so the best compromise must still improve both and report the gap.
    reference, _ = _bilateral_leg_pose(0.99, 0.97)
    current, names = _bilateral_leg_pose(0.93, 0.93)
    support = {side: np.ones(1, dtype=bool) for side in ("left", "right")}
    _, _, receipt = realize_bilateral_root_articulation(
        current, names, ("left", "right"), support, reference,
        max_root_offset=0.1, samples=401)
    for side in ("left", "right"):
        record = receipt["sides"][side]
        assert record["afterMaxErrorDegrees"] < record["beforeMaxErrorDegrees"]
    assert receipt["sides"]["left"]["afterMaxErrorDegrees"] > 1.0
    assert receipt["maxRootOffsetMeters"] <= 0.1 + 1e-9


def test_bilateral_root_articulation_leaves_unsupported_frames_untouched():
    reference, _ = _bilateral_leg_pose(0.99, 0.99)
    current, names = _bilateral_leg_pose(0.93, 0.93)
    points = np.repeat(current, 3, axis=0)
    reference = np.repeat(reference, 3, axis=0)
    support = {side: np.array([False, True, False]) for side in ("left", "right")}
    out, _, _ = realize_bilateral_root_articulation(
        points, names, ("left", "right"), support, reference,
        max_root_offset=0.1, samples=401)
    np.testing.assert_array_equal(out[0], points[0])
    np.testing.assert_array_equal(out[2], points[2])
    assert not np.allclose(out[1], points[1])

def test_bilateral_root_articulation_translates_unsupported_chain_rigidly():
    """A shared root move must carry the unsupported leg too.

    Pinning the unsupported hip back to its old world position while the pelvis
    translates would change the pelvis-to-hip edge. The unsupported chain has no
    contact, so every joint must receive the same rigid root translation.
    """
    reference, _ = _bilateral_leg_pose(0.99, 0.99)
    current, names = _bilateral_leg_pose(0.93, 0.93)
    support = {"left": np.array([True]), "right": np.array([False])}
    out, _, _ = realize_bilateral_root_articulation(
        current, names, ("left", "right"), support, reference,
        max_root_offset=0.1, samples=401)
    pelvis_index = names.index("pelvis")
    offset = out[0, pelvis_index] - current[0, pelvis_index]
    assert np.linalg.norm(offset) > 0.0
    for part in ("hip", "knee", "ankle", "foot"):
        index = names.index(f"right_{part}")
        np.testing.assert_allclose(out[0, index], current[0, index] + offset,
                                   atol=1e-9)
        np.testing.assert_allclose(
            np.linalg.norm(out[0, index] - out[0, pelvis_index]),
            np.linalg.norm(current[0, index] - current[0, pelvis_index]),
            atol=1e-9)
    # Every skeletal edge, including pelvis-to-unsupported-hip, is preserved.
    for side in ("left", "right"):
        for a, b in (("hip", "knee"), ("knee", "ankle"), ("ankle", "foot")):
            ai, bi = names.index(f"{side}_{a}"), names.index(f"{side}_{b}")
            assert abs(np.linalg.norm(out[0, ai] - out[0, bi])
                       - np.linalg.norm(current[0, ai] - current[0, bi])) < 1e-9
        hip = names.index(f"{side}_hip")
        assert abs(np.linalg.norm(out[0, hip] - out[0, pelvis_index])
                   - np.linalg.norm(current[0, hip] - current[0, pelvis_index])) < 1e-9
