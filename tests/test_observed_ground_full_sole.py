import numpy as np
import pytest

from exercise_motion_pkg.foot_contact_observation import (
    _observed_ground_full_sole,
    observed_occluded_toe_support,
)

W, H = 640.0, 360.0
AXES = np.array([W, H])


def _frames(*, heel_y, toe_y, heel_conf, count, side="left"):
    frames = []
    for index in range(count):
        joints = {
            f"{side}_ankle": {"image": [.5, .9], "world": [0., 0., 0.], "confidence": .99},
            f"{side}_heel": {"image": [.5, heel_y[index] / H], "world": [0., 0., 0.],
                             "confidence": heel_conf[index]},
            f"{side}_toe": {"image": [.56, toe_y[index] / H], "world": [.2, 0., 0.],
                            "confidence": .99},
        }
        frames.append({"timeSeconds": index / 30., "joints": joints})
    return frames


def _image_tracks(frames):
    count = len(frames)
    toe = np.zeros((count, 2))
    heel = np.zeros((count, 2))
    for index, frame in enumerate(frames):
        joints = frame["joints"]
        toe[index] = joints["left_toe"]["image"]
        heel[index] = joints["left_heel"]["image"]
    return toe, heel


def _track(frames, possible_contact, axes=AXES):
    toe, heel = _image_tracks(frames)
    return _observed_ground_full_sole(
        frames=frames, side="left", count=len(frames),
        toe_valid=np.ones(len(frames), dtype=bool), toe_points=toe,
        heel_points=heel, possible_contact=possible_contact, image_axes=axes,
    )


def _occluded_toe(frames, possible_contact, full, reject, states, axes=AXES):
    toe, heel = _image_tracks(frames)
    return observed_occluded_toe_support(
        frames=frames, side="left", count=len(frames),
        toe_valid=np.ones(len(frames), dtype=bool), toe_points=toe,
        heel_points=heel, possible_contact=possible_contact, image_axes=axes,
        full=full, reject=reject, states=states,
    )


def test_flat_grounded_run_is_full_sole_and_toe_pivot_is_rejected():
    count = 24
    heel_y = [320.0] * 9 + [300.0] * 8 + [320.0] * 7
    toe_y = [321.0] * count
    frames = _frames(heel_y=heel_y, toe_y=toe_y, heel_conf=[.99] * count, count=count)
    possible = np.zeros(count, dtype=bool)
    possible[17:] = True

    full, reject = _track(frames, possible)

    # Flat parked sole phases become a full sole; the heel-up pivot never does.
    assert full[0:9].all()
    assert full[17:].all()
    assert not full[9:17].any()
    # The pivot is positively identified as heel-up so a coarse review cannot
    # promote it later.
    assert reject[9:17].all()


def test_hidden_heel_can_never_be_full_sole():
    count = 12
    frames = _frames(
        heel_y=[320.0] * count, toe_y=[321.0] * count,
        heel_conf=[.99, .99, .99, .2, .2, .2, .2, .2, .99, .99, .99, .99],
        count=count,
    )
    possible = np.ones(count, dtype=bool)

    full, reject = _track(frames, possible)

    assert not full[3:8].any()
    assert full[0:3].all() and full[8:].all()
    assert not reject.any()


def test_lifted_toe_is_not_a_ground_contact():
    count = 12
    toe_y = [321.0] * 6 + [300.0] * 6   # 21 px of visible lift
    frames = _frames(heel_y=[320.0] * count, toe_y=toe_y, heel_conf=[.99] * count, count=count)
    possible = np.ones(count, dtype=bool)

    full, reject = _track(frames, possible)

    assert not full[6:].any()
    assert not reject[6:].any()


def test_no_independent_contact_means_no_observed_ground():
    count = 12
    frames = _frames(heel_y=[320.0] * count, toe_y=[321.0] * count,
                     heel_conf=[.99] * count, count=count)
    possible = np.zeros(count, dtype=bool)

    full, reject = _track(frames, possible)

    assert not full.any() and not reject.any()


def test_legacy_unitless_cache_does_not_infer_support():
    count = 8
    frames = []
    for index in range(count):
        frames.append({"timeSeconds": index / 30., "joints": {
            "left_ankle": {"image": [.5, .9], "world": [0., 0., 0.], "confidence": .99},
            "left_heel": {"image": [.5, .9], "world": [0., 0., 0.], "confidence": .99},
            "left_toe": {"image": [.56, .9], "world": [.2, 0., 0.], "confidence": .99},
        }})
    toe = np.tile([.56, .9], (count, 1))
    heel = np.tile([.5, .9], (count, 1))
    full, reject = _observed_ground_full_sole(
        frames=frames, side="left", count=count, toe_valid=np.ones(count, dtype=bool),
        toe_points=toe, heel_points=heel, possible_contact=np.ones(count, dtype=bool),
        image_axes=np.array([1.0, 1.0]),
    )
    assert not full.any() and not reject.any()


def test_occluded_heel_bracketed_grounded_toe_is_bounded_toe_support():
    count = 30
    heel_conf = [.99] * 10 + [.2] * 10 + [.99] * 10
    frames = _frames(heel_y=[320.0] * count, toe_y=[321.0] * count,
                     heel_conf=heel_conf, count=count)
    possible = np.ones(count, dtype=bool)
    full, reject = _track(frames, possible)
    states = ["unknown"] * count

    toe_support, detail = _occluded_toe(frames, possible, full, reject, states)

    # Only the hidden-heel span is inferred, and only as toe support.
    assert toe_support[10:20].all()
    assert not toe_support[:10].any() and not toe_support[20:].any()
    # The hidden heel stays explicitly unresolved: never a flat/full sole.
    assert detail["uncertainty"]["heelHeight"] == "unresolved"
    assert detail["uncertainty"]["wholeSoleFlat"] is False
    assert detail["uncertainty"]["soleOrientation"] == "unresolved"
    assert not full[10:20].any()
    run = detail["runs"][0]
    assert run["accepted"] is True
    assert run["boundingSupportFrames"] == [9, 20]
    assert run["minimumHeelConfidence"] < .8


def test_occluded_heel_inference_refuses_explicit_airborne():
    count = 30
    heel_conf = [.99] * 10 + [.2] * 10 + [.99] * 10
    frames = _frames(heel_y=[320.0] * count, toe_y=[321.0] * count,
                     heel_conf=heel_conf, count=count)
    possible = np.ones(count, dtype=bool)
    full, reject = _track(frames, possible)
    states = ["unknown"] * count
    states[14] = "airborne"

    toe_support, detail = _occluded_toe(frames, possible, full, reject, states)

    assert not toe_support.any()
    assert detail["reason"] == "not_bracketed_by_observed_support"


def test_occluded_heel_inference_refuses_toe_relocation():
    count = 30
    heel_conf = [.99] * 10 + [.2] * 10 + [.99] * 10
    frames = _frames(heel_y=[320.0] * count, toe_y=[321.0] * count,
                     heel_conf=heel_conf, count=count)
    # A visible translation of the toe across the hidden span is relocation,
    # not a stationary support continuity.
    frames[15]["joints"]["left_toe"]["image"][0] += 30.0 / W
    possible = np.ones(count, dtype=bool)
    full, reject = _track(frames, possible)
    states = ["unknown"] * count

    toe_support, detail = _occluded_toe(frames, possible, full, reject, states)

    assert not toe_support.any()
    assert detail["reason"] == "toe_relocation"
    assert detail["runs"][0]["toeExcursionPixels"] > detail["runs"][0][
        "toeExcursionTolerancePixels"]


def test_occluded_heel_inference_refuses_long_occlusion():
    count = 40
    heel_conf = [.99] * 5 + [.2] * 30 + [.99] * 5
    frames = _frames(heel_y=[320.0] * count, toe_y=[321.0] * count,
                     heel_conf=heel_conf, count=count)
    possible = np.ones(count, dtype=bool)
    full, reject = _track(frames, possible)
    states = ["unknown"] * count

    toe_support, detail = _occluded_toe(frames, possible, full, reject, states)

    assert not toe_support.any()
    assert detail["reason"] == "occluded_run_too_long"


def test_occluded_toe_support_mask_is_a_separate_tier():
    from exercise_motion_pkg.contact_constraints import (
        observed_sole_ground_mask, observed_sole_plane_mask,
        observed_toe_support_mask)

    count = 6
    sha = "a" * 64
    grounded = [False] * count
    state_list = ["unknown"] * count
    toe_flags = [False, False, True, True, False, False]
    evidence = {
        "sourceVideoSha256": sha,
        "footPatchEvidence": {
            "available": True, "sourceVideoSha256": sha,
            "sourcePoseVideoSha256": sha, "sourceFrameCount": count,
            "feet": {"left": {
                "states": state_list,
                "observedSolePlane": {
                    "version": 1,
                    "source": "observed_toe_ground_line_visible_heel",
                    "sourceVideoSha256": sha, "grounded": grounded,
                    "heelUp": [False] * count},
                "observedSupportInference": {
                    "version": 1,
                    "source": "occluded_heel_toe_ground_line_continuity",
                    "sourceVideoSha256": sha, "toeGrounded": toe_flags},
            }},
        },
    }
    names = ["left_foot"]
    # Visible plane authority never absorbs the inferred tier.
    assert not observed_sole_plane_mask(evidence, names, count).any()
    assert observed_toe_support_mask(evidence, names, count)[:, 0].tolist() == toe_flags
    assert observed_sole_ground_mask(evidence, names, count)[:, 0].tolist() == toe_flags
    # Airborne rows clear the inferred support.
    evidence["footPatchEvidence"]["feet"]["left"]["states"][2] = "airborne"
    assert not observed_toe_support_mask(evidence, names, count)[2, 0]
    # The source-clock mapping is honoured, never rescaled.
    evidence["_fitFrameStateIndices"] = [5, 2, -1, 3]
    assert observed_toe_support_mask(evidence, names, 4)[:, 0].tolist() == [
        False, False, False, True]
    # A wrong source digest refuses the whole tier.
    evidence["sourceVideoSha256"] = "b" * 64
    assert not observed_toe_support_mask(evidence, names, 4).any()


from pathlib import Path

import numpy as np
import pytest

from exercise_motion_pkg.foot_contact_observation import classify_foot_contacts

ROOT = Path(__file__).resolve().parents[1]
_RETAINED_ARTIFACT = (
    ROOT / ".scratch" / "workflow-execution-fix" / "woodchopper-closure"
    / "production-rebind-validated-reconciled-regenerated.json"
)
_RETAINED_VIDEO = (
    ROOT / ".scratch" / "v1542-hhmx-production-authority" / "authority-workspace"
    / "dumbbell-woodchopper-001-hhmx-mnpw40" / "input" / "selected_segment.mp4"
)


def _classify_fixture(heel_y, heel_conf, count=24):
    toe_y = [321.0] * count
    observations = {
        "available": True, "source": "fixture", "sourceVideoSha256": "x" * 64,
        "fps": 30.0, "imageWidth": 640, "imageHeight": 360, "frames": [],
    }
    pose_frames = []
    for index in range(count):
        observations["frames"].append({"timeSeconds": index / 30., "joints": {
            "left_ankle": {"image": [.5, .9], "world": [0., 0., 0.], "confidence": .99},
            "left_heel": {"image": [.5, heel_y[index] / 360.], "world": [0., 0., 0.],
                          "confidence": heel_conf[index]},
            "left_toe": {"image": [.56, toe_y[index] / 360.], "world": [.2, 0., 0.],
                         "confidence": .99},
        }})
        pose_frames.append({"sourceTimeSec": index / 30.,
                            "joints": {"left_ankle": [.5, .9]}})
    source_pose = {
        "sourceVideoSha256": "x" * 64, "sourceTimeOriginSec": 0.,
        "imageWidth": 640, "imageHeight": 360, "frames": pose_frames,
    }
    from exercise_motion_pkg.body_support_observation import POLICY_VERSION

    evidence = {
        "sourceVideoSha256": "x" * 64,
        "bodySupportObservation": {
            "status": "observed",
            "source": "exact_source_visual_support_observation",
            "policyVersion": POLICY_VERSION,
            "sourceVideoSha256": "x" * 64,
            "observation": {"leftFoot": "stationary_full_sole",
                            "leftFootSurface": "ground"},
        },
        "footContactCandidates": [{
            "jointName": "left_ankle", "contactMotion": "stationary",
            "supportKind": "foot", "verticalOnly": False,
            "startFrame": 17, "endFrame": 23, "startRatio": 17 / 23, "endRatio": 1.,
        }],
    }
    return observations, evidence, source_pose


def test_classifier_fails_closed_on_ankle_only_flat_foot_but_not_pivot():
    """An ankle contact candidate alone cannot certify a world sole plane.

    The image ground line is still measurable for a side with an independent
    foot anchor (the direct ``_observed_ground_full_sole`` test above), but
    ``classify_foot_contacts`` must not promote an ankle-only candidate to a
    full sole without a calibrated pitch or a frame-bound source review.
    """
    heel_y = [320.0] * 9 + [300.0] * 8 + [320.0] * 7
    observations, evidence, source_pose = _classify_fixture(heel_y, [.99] * 24)

    result = classify_foot_contacts(observations, evidence, source_pose)
    states = result["feet"]["left"]["states"]

    # Support presence is retained as forefoot contact only; the heel-up pivot
    # is never promoted to a full sole, and no sole plane is invented.
    assert all(state == "toe_only" for state in states[17:])
    assert all(state == "unknown" for state in states[:17])
    assert not any(state == "full_sole" for state in states)
    plane = result["feet"]["left"]["observedSolePlane"]
    assert plane["measurementBasis"] == "unavailable_fail_closed"
    assert not any(plane["grounded"])
    assert not any(plane["heelUp"])
    assert not any(c["contactState"] == "full_sole" for c in result["contacts"]
                   if c["jointName"] == "left_foot")


def test_classifier_does_not_infer_full_sole_from_hidden_heel():
    heel_conf = [.99, .99, .99, .2, .2, .2, .2, .2, .99, .99, .99, .99]
    observations, evidence, source_pose = _classify_fixture(
        [320.0] * 12, heel_conf, count=12)
    # Only the tail is an independent contact; the flat head must be observed
    # from the source image alone.
    evidence["footContactCandidates"][0].update(
        {"startFrame": 8, "endFrame": 11, "startRatio": 8 / 11, "endRatio": 1.})

    result = classify_foot_contacts(observations, evidence, source_pose)
    states = result["feet"]["left"]["states"]

    # A hidden heel never satisfies a full-sole claim, and the ankle candidate
    # cannot promote the visible toe support into a sole plane.
    assert all(state == "unknown" for state in states[:8])
    assert all(state == "toe_only" for state in states[8:])
    assert not any(state == "full_sole" for state in states)
    assert not any(result["feet"]["left"]["observedSolePlane"]["grounded"])


def test_sole_plane_mask_rejects_airborne_unknown_and_wrong_source():
    from copy import deepcopy
    from exercise_motion_pkg.contact_constraints import observed_sole_plane_mask

    count = 24
    sha = "x" * 64
    grounded = [True] * count
    evidence = {
        "sourceVideoSha256": sha,
        "footPatchEvidence": {
            "available": True, "sourceVideoSha256": sha,
            "sourcePoseVideoSha256": sha, "sourceFrameCount": count,
            "feet": {"left": {
                "states": ["unknown"] * count,
                "observedSolePlane": {
                    "version": 1,
                    "source": "observed_toe_ground_line_visible_heel",
                    "sourceVideoSha256": sha, "grounded": grounded,
                    "heelUp": [False] * count},
            }},
        },
    }
    names = ["left_foot", "right_foot"]
    mask = observed_sole_plane_mask(evidence, names, count)
    assert mask[:, 0].all() and not mask[:, 1].any()
    left = evidence["footPatchEvidence"]["feet"]["left"]
    left["states"][10] = "airborne"
    left["observedSolePlane"]["grounded"][11] = False
    mask = observed_sole_plane_mask(evidence, names, count)
    assert not mask[10:12].any()
    # Unknown orientation with independently observed plane is supported; an
    # unknown frame without plane evidence is not.
    assert mask[12, 0]
    bad = deepcopy(evidence)
    bad["sourceVideoSha256"] = "wrong-source"
    assert not observed_sole_plane_mask(bad, names, count).any()
    bad = deepcopy(evidence)
    del bad["footPatchEvidence"]["feet"]["left"]["observedSolePlane"]
    assert not observed_sole_plane_mask(bad, names, count).any()
    evidence["_fitFrameStateIndices"] = [12, -1, 10, 11]
    assert observed_sole_plane_mask(evidence, names, 4)[:, 0].tolist() == [
        True, False, False, False]


@pytest.mark.skipif(
    not (_RETAINED_ARTIFACT.is_file() and _RETAINED_VIDEO.is_file()),
    reason="retained woodchopper artifact/landmarks are unavailable",
)
def test_retained_woodchopper_fails_closed_without_frame_bound_sole_plane():
    import copy
    import json

    from exercise_motion_pkg.foot_contact_observation import (
        add_observed_foot_contacts, load_cached_foot_landmarks)
    from exercise_motion_pkg.foot_geometry import validate_material_shoes

    artifact = json.loads(_RETAINED_ARTIFACT.read_text())
    support = artifact["sourceFootSupportEvidence"]
    source_pose = artifact["sourcePoseReference"]
    observations = load_cached_foot_landmarks(
        _RETAINED_VIDEO, cache_dir=_RETAINED_VIDEO.parent / "foot_landmarks")
    if observations is None:
        pytest.skip("retained foot landmark cache is unavailable")

    refreshed = add_observed_foot_contacts(
        copy.deepcopy(support), observations, source_pose,
        source_video_path=_RETAINED_VIDEO)

    left = refreshed["footPatchEvidence"]["feet"]["left"]
    left_states = left["states"]
    assert left["pitchReferenceSource"] == "heel_unobserved"
    # The retained coarse support names a stationary full sole, but it is not
    # frame-bound and the ankle-only candidate cannot certify a world sole
    # plane. The classifier fails closed instead of inventing one.
    assert not any(state == "full_sole" for state in left_states)
    assert all(state == "unknown" for state in left_states[:48])
    assert all(state == "toe_only" for state in left_states[48:])
    plane = left["observedSolePlane"]
    assert plane["measurementBasis"] == "unavailable_fail_closed"
    assert not any(plane["grounded"])
    # Without an independently observed support bracket the hidden heel span
    # stays unresolved instead of becoming toe-only support.
    inference = left["observedSupportInference"]
    assert inference["uncertainty"]["heelHeight"] == "unresolved"
    assert inference["uncertainty"]["wholeSoleFlat"] is False
    assert not any(inference["toeGrounded"])
    assert not [run for run in inference["runs"] if run["accepted"]]
    assert not refreshed["footPatchEvidence"]["materialStationarityEvidence"]["episodes"]

    # The unchanged artifact carries no observed sole-plane authority, so the
    # gate must not claim a verified full-sole or toe-support contact.
    candidate = copy.deepcopy(artifact)
    candidate["sourceFootSupportEvidence"] = refreshed
    names = candidate["jointNames"]
    points = np.array([[frame["joints"][name] for name in names]
                       for frame in candidate["frames"]], dtype=float)
    cursors = np.arange(len(candidate["frames"]), dtype=float)
    gate = validate_material_shoes(candidate, points, cursors,
                                   floor_limit=.01, contact_limit=.05)
    assert gate["observedSolePlaneFrameCount"] == 0
    assert gate["observedToeSupportFrameCount"] == 0


def test_retained_inferred_material_vertical_owner_is_source_plane_only():
    """Exercise the actual track producer on the retained penetrating pose."""
    import copy
    import json
    from exercise_motion_pkg.contact_constraints import motion_space_support_evidence
    from exercise_motion_pkg.contact_interpolation import build_native_foot_contact_tracks
    from exercise_motion_pkg.foot_contact_observation import load_cached_foot_landmarks
    from exercise_motion_pkg.foot_geometry import _sample_material_foot_geometry

    path = (ROOT / ".scratch/workflow-execution-fix/woodchopper-closure"
            "/left-foot-float-evidence/observed-ground-fix/coupled-initializer"
            "/captured_payload_2.json")
    if not path.is_file() or not _RETAINED_VIDEO.is_file():
        pytest.skip("retained production capture unavailable")
    candidate = json.loads(path.read_text())
    observations = load_cached_foot_landmarks(
        _RETAINED_VIDEO, cache_dir=_RETAINED_VIDEO.parent / "foot_landmarks")
    assert observations is not None
    evidence = candidate["sourceFootSupportEvidence"]
    patch = classify_foot_contacts(observations, evidence, candidate["sourcePoseReference"])
    for side in ("left", "right"):
        evidence["footPatchEvidence"]["feet"][side]["observedSolePlane"] = (
            patch["feet"][side]["observedSolePlane"])
    names = candidate["jointNames"]
    points = np.asarray([[frame["joints"][name] for name in names]
                         for frame in candidate["frames"]])
    geometry = _sample_material_foot_geometry(candidate, np.arange(len(points)), points)
    axes = {side: values["lateral"] for side, values in geometry.items()}
    support = motion_space_support_evidence(candidate)

    def build(authority):
        return build_native_foot_contact_tracks(
            {"jointNames": names}, points, np.zeros(points.shape[:2], dtype=bool),
            axes, authority, candidate["nativeFootGeometry"],
            floor=candidate["renderFloorY"])[0]

    from exercise_motion_pkg.contact_constraints import observed_sole_plane_mask

    # The classifier correctly refuses an ankle-only sole plane.
    assert not any(patch["feet"]["right"]["observedSolePlane"]["grounded"])
    unverified = build(support)
    unknown = copy.deepcopy(support)
    for foot in unknown["footPatchEvidence"]["feet"].values():
        foot.pop("observedSolePlane", None)
    baseline = build(unknown)
    right = unverified["right"]["episodes"]
    assert right and all(e["anchorId"].startswith("inferred-qualified") for e in right)
    for actual, old in zip(right, baseline["right"]["episodes"]):
        # No source-bound plane: the inferred run keeps the source median and
        # must not fabricate the probe floor as a vertical anchor.
        assert actual["targetWorld"][1] == pytest.approx(old["targetWorld"][1])
        assert actual["targetWorld"][1] < candidate["renderFloorY"] - .02
        np.testing.assert_allclose(np.asarray(actual["targetWorld"])[[0, 2]],
                                   np.asarray(old["targetWorld"])[[0, 2]])
        assert actual["triangleIndex"] == old["triangleIndex"]
        assert actual["barycentric"] == old["barycentric"]
    # Existing physical observed material episodes are unchanged, not re-grounded.
    assert unverified["left"]["episodes"] == baseline["left"]["episodes"]

    # A source-bound observed sole plane is the only vertical owner.  Build a
    # valid plane contract explicitly here because the retained classifier
    # output is (correctly) fail-closed.
    grounded_support = copy.deepcopy(support)
    right_plane = grounded_support["footPatchEvidence"]["feet"]["right"][
        "observedSolePlane"]
    right_plane["grounded"] = [True] * len(points)
    right_index = names.index("right_foot")
    assert observed_sole_plane_mask(
        grounded_support, names, len(points))[:, right_index].all()
    grounded = build(grounded_support)
    for actual, unverified_episode in zip(grounded["right"]["episodes"], right):
        assert actual["targetWorld"][1] == pytest.approx(candidate["renderFloorY"])
        np.testing.assert_allclose(np.asarray(actual["targetWorld"])[[0, 2]],
                                   np.asarray(unverified_episode["targetWorld"])[[0, 2]])
        assert actual["triangleIndex"] == unverified_episode["triangleIndex"]
        assert actual["barycentric"] == unverified_episode["barycentric"]
    assert grounded["left"]["episodes"] == unverified["left"]["episodes"]
