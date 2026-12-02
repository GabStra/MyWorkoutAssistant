import numpy as np
import pytest

from exercise_motion_pkg.foot_contact_observation import (
    _calibrated_ground_heel_up,
    _materialize_foot_patch_contacts,
    _observed_ground_full_sole,
    classify_foot_contacts,
)

W, H = 640.0, 360.0
AXES = np.array([W, H])


def _side_frames(*, side, heel_y, toe_y, heel_conf):
    frames = []
    for index in range(len(heel_y)):
        frames.append({"timeSeconds": index / 30., "joints": {
            f"{side}_ankle": {"image": [.5, .9], "world": [0., 0., 0.], "confidence": .99},
            f"{side}_heel": {"image": [.5, heel_y[index] / H],
                             "world": [0., 0., 0.], "confidence": heel_conf[index]},
            f"{side}_toe": {"image": [.56, toe_y[index] / H],
                            "world": [.2, 0., 0.], "confidence": .99},
        }})
    return frames


def _track(frames, side, possible, ground_heel_up=None, ground_valid=None,
           allow_legacy=True):
    count = len(frames)
    toe = np.array([frame["joints"][f"{side}_toe"]["image"] for frame in frames])
    heel = np.array([frame["joints"][f"{side}_heel"]["image"] for frame in frames])
    return _observed_ground_full_sole(
        frames=frames, side=side, count=count,
        toe_valid=np.ones(count, dtype=bool), toe_points=toe, heel_points=heel,
        possible_contact=possible, image_axes=AXES,
        ground_heel_up=ground_heel_up, ground_heel_up_valid=ground_valid,
        allow_legacy_image=allow_legacy,
    )


def _phase_heel_up(count=24):
    heel_up = np.zeros(count, dtype=float)
    heel_up[9:17] = np.deg2rad(30.0)
    return heel_up


def test_calibrated_pitch_is_perspective_symmetric_across_sides():
    count = 24
    heel_up = _phase_heel_up(count)
    possible = np.ones(count, dtype=bool)
    # Left foot points along the image vertical: flat endpoints read flat.
    left = _side_frames(side="left", heel_y=[321.0] * 9 + [300.0] * 8 + [321.0] * 7,
                        toe_y=[321.0] * count, heel_conf=[.99] * count)
    # Right foot is splayed the other way: the same physical motion projects an
    # opposite raw heel-minus-toe separation at the flat endpoints.
    right = _side_frames(side="right", heel_y=[300.0] * 9 + [321.0] * 8 + [300.0] * 7,
                         toe_y=[321.0] * count, heel_conf=[.99] * count)

    legacy_left = _track(left, "left", possible)
    legacy_right = _track(right, "right", possible)
    # The raw image measure is what reverses heel timing across the two sides.
    assert legacy_left[0][:9].all() != legacy_right[0][:9].all()

    full_l, reject_l = _track(left, "left", possible, heel_up, np.ones(count, dtype=bool))
    full_r, reject_r = _track(right, "right", possible, heel_up, np.ones(count, dtype=bool))
    np.testing.assert_array_equal(full_l, full_r)
    np.testing.assert_array_equal(reject_l, reject_r)
    assert full_l[:9].all() and full_l[17:].all()
    assert reject_l[9:17].all() and not full_l[9:17].any()


def test_calibrated_heel_up_sign_survives_normal_orientation_flip():
    count = 4
    hip = np.tile([0.0, 1.0, 0.0], (count, 1))
    ankle = np.tile([0.0, 0.1, 0.0], (count, 1))
    lengths = np.full(count, 0.2)
    up_pitch = np.array([0.0, -np.deg2rad(20.0), np.deg2rad(5.0), 0.0])
    up = np.array([0.0, 1.0, 0.0])
    heel_up_up, valid_up = _calibrated_ground_heel_up(
        world_pitch=up_pitch, world_foot_lengths=lengths, normal=up,
        hip_world=hip, ankle_world=ankle)
    heel_up_down, valid_down = _calibrated_ground_heel_up(
        world_pitch=-up_pitch, world_foot_lengths=lengths, normal=-up,
        hip_world=hip, ankle_world=ankle)
    np.testing.assert_allclose(heel_up_up, heel_up_down)
    np.testing.assert_array_equal(valid_up, valid_down)
    assert heel_up_up[1] > 0  # positive means heel above toe
    assert heel_up_up[2] < 0
    assert valid_up.all()


def test_calibrated_pitch_fails_closed_on_degenerate_foot_length():
    count = 8
    heel_up = np.zeros(count)
    valid = np.ones(count, dtype=bool)
    valid[3] = False
    frames = _side_frames(side="left", heel_y=[321.0] * count, toe_y=[321.0] * count,
                          heel_conf=[.99] * count)
    full, reject = _track(frames, "left", np.ones(count, dtype=bool), heel_up, valid)
    assert not full[3] and not reject[3]
    assert full[0:3].all() and full[4:].all()


def test_hidden_heel_is_never_full_sole_with_calibrated_pitch():
    count = 12
    heel_conf = [.99, .99, .99, .2, .2, .2, .2, .2, .99, .99, .99, .99]
    frames = _side_frames(side="left", heel_y=[321.0] * count, toe_y=[321.0] * count,
                          heel_conf=heel_conf)
    full, reject = _track(frames, "left", np.ones(count, dtype=bool),
                          np.zeros(count), np.ones(count, dtype=bool))
    assert not full[3:8].any()
    assert full[0:3].all() and full[8:].all()


def test_lifted_toe_is_not_ground_with_calibrated_pitch():
    count = 12
    frames = _side_frames(side="left", heel_y=[321.0] * count,
                          toe_y=[321.0] * 6 + [300.0] * 6,
                          heel_conf=[.99] * count)
    full, reject = _track(frames, "left", np.ones(count, dtype=bool),
                          np.zeros(count), np.ones(count, dtype=bool))
    assert not full[6:].any() and not reject[6:].any()


def test_seeded_side_fails_closed_without_ground_reference():
    count = 12
    frames = _side_frames(side="right", heel_y=[321.0] * count, toe_y=[321.0] * count,
                          heel_conf=[.99] * count)
    possible = np.ones(count, dtype=bool)
    full, reject = _track(frames, "right", possible, None, None, allow_legacy=False)
    assert not full.any() and not reject.any()
    # The same image data still resolves for a side with its own anchor.
    full_legacy, _ = _track(frames, "right", possible, None, None, allow_legacy=True)
    assert full_legacy.any()


def test_raised_surface_is_not_promoted_to_ground():
    count = 6
    contacts = _materialize_foot_patch_contacts(
        side="left", states=["full_sole"] * count,
        valid=np.ones(count, dtype=bool), toe_valid=np.ones(count, dtype=bool),
        heel_points=np.zeros((count, 2)),
        toe_points=np.tile([.56, .9], (count, 1)),
        foot_sizes=np.ones(count), image_pitch=np.zeros(count),
        world_pitch=np.zeros(count), image_only_toe=np.zeros(count, dtype=bool),
        unresolved_heel_recontact=np.zeros(count, dtype=bool), references=[0., 0.],
        tolerances=[.1, .1], uncalibrated_toe=True,
        uncalibrated_surface_kind="observed_raised_support_surface",
        support_contacts=[], observed_ground_full_sole=np.ones(count, dtype=bool),
    )
    assert contacts
    assert all(contact["surfaceKind"] == "observed_raised_support_surface"
               for contact in contacts)


def _classify_fixture(heel_y_by_side, count=24):
    observations = {
        "available": True, "source": "fixture", "sourceVideoSha256": "x" * 64,
        "fps": 30.0, "imageWidth": 640, "imageHeight": 360, "frames": [],
    }
    pose_frames = []
    for index in range(count):
        joints = {}
        for side in ("left", "right"):
            joints[f"{side}_ankle"] = {"image": [.5, .9], "world": [0., 0., 0.],
                                       "confidence": .99}
            joints[f"{side}_heel"] = {"image": [.5, heel_y_by_side[side][index] / 360.],
                                      "world": [0., 0., 0.], "confidence": .99}
            joints[f"{side}_toe"] = {"image": [.56, 321.0 / 360.], "world": [.2, 0., 0.],
                                     "confidence": .99}
        observations["frames"].append({"timeSeconds": index / 30., "joints": joints})
        pose_frames.append({"sourceTimeSec": index / 30.,
                            "joints": {"left_ankle": [.5, .9], "right_ankle": [.5, .9]}})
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
            "observation": {
                "leftFoot": "stationary_full_sole", "leftFootSurface": "ground",
                "leftFootContactContinuity": "continuous",
                "rightFoot": "stationary_full_sole", "rightFootSurface": "ground",
                "rightFootContactContinuity": "continuous",
            },
        },
        "footContactCandidates": [{
            "jointName": "left_ankle", "contactMotion": "stationary",
            "supportKind": "foot", "verticalOnly": False,
            "startFrame": 17, "endFrame": 23, "startRatio": 17 / 23, "endRatio": 1.,
        }],
    }
    return observations, evidence, source_pose


def test_right_foot_seeded_from_observation_but_not_fabricated_without_ground():
    count = 24
    heel = {"left": [321.0] * count, "right": [321.0] * count}
    observations, evidence, source_pose = _classify_fixture(heel, count)
    result = classify_foot_contacts(observations, evidence, source_pose)
    right_plane = result["feet"]["right"]["observedSolePlane"]
    assert right_plane["possibleContactSeeded"] is True
    assert right_plane["measurementBasis"] == "unavailable_fail_closed"
    assert not any(state == "full_sole" for state in result["feet"]["right"]["states"])
    # An ankle anchor cannot identify the heel's ground projection either.
    assert result["feet"]["left"]["observedSolePlane"]["measurementBasis"] == "unavailable_fail_closed"
    assert "full_sole" not in result["feet"]["left"]["states"]


@pytest.mark.parametrize("normal", [[0., -1., 0.], [.5, -.5, .7071], [1., 0., 0.]])
def test_camera_plane_cannot_register_or_certify_landmark_world(normal):
    observations, evidence, pose = _classify_fixture(
        {"left": [321.] * 24, "right": [321.] * 24})
    baseline = classify_foot_contacts(observations, evidence, pose)
    result = classify_foot_contacts(
        observations, evidence, pose, camera_normal=normal,
        depth_alignment={"cameraGroundPlane": {"normal": normal, "rmsError": .001}})
    assert result["groundPitchAuthority"]["reason"] == "landmark_world_not_registered_to_camera"
    assert result["groundPitchAuthority"]["pitchUncertaintyRadians"] is None
    for side in ("left", "right"):
        assert result["feet"][side]["states"] == baseline["feet"][side]["states"]
        assert "full_sole" not in result["feet"][side]["states"]


@pytest.mark.parametrize("yaw", [0., .7, 1.5])
def test_identical_image_rays_do_not_identify_flatness(yaw):
    # Independent pinhole counterexample: a grounded heel and a raised heel
    # on the same viewing ray have identical pixels. Rotating the whole camera
    # and foot arrangement must not change that ambiguity.
    camera = np.array([0., 1., 0.])
    heel_flat = np.array([.1, 0., 4.])
    heel_raised = camera + .98 * (heel_flat - camera)
    rotation = np.array([[np.cos(yaw), 0., np.sin(yaw)],
                         [0., 1., 0.],
                         [-np.sin(yaw), 0., np.cos(yaw)]])
    def project(point):
        camera_point = rotation.T @ (rotation @ point - rotation @ camera)
        return camera_point[:2] / camera_point[2]
    np.testing.assert_allclose(project(heel_flat), project(heel_raised))
    assert heel_flat[1] == 0.
    assert heel_raised[1] > .019


def test_missing_tracking_and_occluded_heel_do_not_create_sole_authority():
    observations, evidence, pose = _classify_fixture(
        {"left": [321.] * 24, "right": [321.] * 24})
    for frame in observations["frames"]:
        frame["joints"]["left_heel"]["confidence"] = .1
        frame["joints"].pop("right_toe")
    result = classify_foot_contacts(observations, evidence, pose, camera_normal=[0., -1., 0.])
    for foot in result["feet"].values():
        assert "full_sole" not in foot["states"]
