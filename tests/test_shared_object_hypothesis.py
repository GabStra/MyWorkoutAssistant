import copy
import hashlib

import cv2
import numpy as np
import pytest

from exercise_motion_pkg import shared_object_hypothesis as producer
from exercise_motion_pkg.equipment_constraints import validate_grip, validate_grip_keyframes
from exercise_motion_pkg.rig_playback import validate_rig_playback
from test_controlled_motion_pipeline import accepted_payload


def test_head_association_preserves_named_polarity_across_cyclic_seam():
    boxes = np.array([[[0., 0., 2., 2.], [8., 0., 10., 2.]],
                      [[8., 1., 10., 3.], [0., 1., 2., 3.]],
                      [[0., 2., 2., 4.], [8., 2., 10., 4.]]])
    # Last observation disagrees but independently flipping the symmetric
    # heads there would reverse the named shaft at both adjacent boundaries.
    directions = [[1., 0.], [np.nan, np.nan], [-1., .3]]
    ordered = producer.order_head_enclosures(boxes, directions, cyclic=True)
    np.testing.assert_array_equal(ordered, np.stack((boxes[0], boxes[1, ::-1], boxes[2])))


def test_head_association_charges_reversal_across_short_wrap_gap():
    boxes = np.tile([[[0., 0., 2., 2.], [8., 0., 10., 2.]]], (10, 1, 1))
    directions = [[1., 0.]] * 6 + [[-1., 0.]] * 4
    uniform = producer.order_head_enclosures(boxes, directions, cyclic=True)
    timed = producer.order_head_enclosures(
        boxes, directions, cyclic=True, exposure_frames=[0, 5, 10, 15, 20, 25, 26, 27, 28, 29],
        cycle_frames=30)
    assert uniform[0, 0, 0] != uniform[-1, 0, 0]
    assert timed[0, 0, 0] == timed[-1, 0, 0]
    assert timed[1, 0, 0] != timed[-1, 0, 0]  # Still permits a reversal across a longer gap.


def test_cyclic_roll_proposal_smooths_twist_without_moving_ordered_head_pixels():
    heads = np.array([[-.2, 0., 0.], [.2, 0., 0.]])
    palms = heads / 4 + [0., .02, 0.]
    projection = np.array([[700., 0., 0.], [0., -700., 0.]])
    twists = producer.Rotation.from_euler("x", [[0.], [0.], [0.], [150.]], degrees=True)
    world_palms = np.stack([twists.apply(np.tile(point, (4, 1))) for point in palms], axis=1)
    pixels = np.tile(heads @ projection.T, (4, 1, 1))

    def fit(weight):
        positions, quaternions = producer.orthographic_material_object_seed(
            projection, np.zeros(2), pixels, world_palms, heads, palms,
            tilt_sign=1, cyclic_roll_weight=weight)
        rotations = producer.Rotation.from_quat(quaternions)
        projected = (positions[:, None] + np.stack(
            [rotations.apply(np.tile(point, (4, 1))) for point in heads], axis=1)) @ projection.T
        np.testing.assert_allclose(projected, pixels, atol=1e-10)
        return (rotations[-1].inv() * rotations[0]).magnitude()

    assert fit(.01) < fit(0.) / 2


def test_material_seed_preserves_head_pixels_and_recovers_common_palm_depth():
    heads = np.array([[-.20, .04, 0.], [.20, .04, 0.]])
    contacts = np.array([[-.06, .08, .03], [.06, .08, .03]])
    projection = np.array([[730., 0., 0.], [0., -710., 0.]])
    offset = np.array([320., 240.])
    rotation = producer.Rotation.from_euler("y", -.3)
    translation = np.array([[.25, .12, 1.1], [.28, .13, 1.2]])
    world_heads = rotation.apply(heads) + translation[:, None]
    palms = rotation.apply(contacts) + translation[:, None]
    positions, quaternions = producer.orthographic_material_object_seed(
        projection, offset, world_heads @ projection.T + offset,
        palms, heads, contacts, tilt_sign=1)
    matrices = producer.Rotation.from_quat(quaternions).as_matrix()
    fitted_heads = positions[:, None] + np.einsum("fij,hj->fhi", matrices, heads)
    fitted_palms = positions[:, None] + np.einsum("fij,hj->fhi", matrices, contacts)
    np.testing.assert_allclose(fitted_heads @ projection.T, world_heads @ projection.T)
    np.testing.assert_allclose(fitted_palms.mean(axis=1)[:, 2], palms.mean(axis=1)[:, 2])
    np.testing.assert_allclose(np.linalg.norm(fitted_palms[:, 1] - fitted_palms[:, 0], axis=1),
                               np.linalg.norm(contacts[1] - contacts[0]))


def test_rigid_head_lifts_preserve_pixels_without_claiming_observed_depth():
    projection = np.array([[200., 0., 0.], [0., -200., 0.]])
    offset = np.array([100., 80.])
    pixels = np.array([[[80., 80.], [120., 80.]], [[90., 85.], [110., 75.]]])
    body = np.array([[0., 0., 1.], [0., 0., 1.2]])
    candidates = list(producer.orthographic_rigid_head_lifts(
        projection, offset, pixels, body,
        head_spacing_meters=.25, depth_offsets_meters=[-.08, .08]))
    assert len(candidates) == 4
    for candidate in candidates:
        heads = candidate["headCenters"]
        np.testing.assert_allclose(heads @ projection.T + offset, pixels)
        np.testing.assert_allclose(np.linalg.norm(heads[:, 1] - heads[:, 0], axis=1), .25)
        assert candidate["geometryProvenance"] == "inferred"
        assert not candidate["metricGeometryMeasured"]
    np.testing.assert_allclose(
        (candidates[2]["headCenters"] - candidates[0]["headCenters"])[..., 2], .16)
    with pytest.raises(ValueError, match="projected capacity"):
        list(producer.orthographic_rigid_head_lifts(
            projection, offset, pixels, body,
            head_spacing_meters=.15, depth_offsets_meters=[0.]))


@pytest.mark.parametrize("projection", ["orthographic", "perspective"])
def test_source_bound_inferred_producer_and_actual_playback(tmp_path, monkeypatch, projection):
    payload = accepted_payload()
    count = len(payload["frames"])
    clock_path = tmp_path / "clock.json"
    clock_path.write_text("clock bytes")
    pixel = tmp_path / "frame.png"
    original = tmp_path / "original.avi"
    writer = cv2.VideoWriter(str(original), cv2.VideoWriter_fourcc(*"MJPG"), 10., (10, 10))
    for _ in range(count):
        writer.write(np.zeros((10, 10, 3), dtype=np.uint8))
    writer.release()
    capture = cv2.VideoCapture(str(original))
    ok, image = capture.read()
    capture.release()
    assert ok
    cv2.imwrite(str(pixel), image)
    clock = {
        "sourceVideoSha256": "a" * 64, "outputVideoSha256": "b" * 64,
        "sourceVideoPath": str(original),
        "frames": [{"sourceFrameIndex": i, "sourceTimeSec": float(i)} for i in range(count)],
    }
    monkeypatch.setattr(producer, "load_verified_source_frame_clock", lambda *a, **k: clock)
    binding = {
        "sourceVideoSha256": "a" * 64, "candidateSha256": "b" * 64,
        "clockSha256": hashlib.sha256(clock_path.read_bytes()).hexdigest(),
    }
    observations = {**binding, "observations": [
        {"candidateFrameIndex": i, "originalFrameIndex": i, "sourceTimeSec": float(i),
         "frameSha256": hashlib.sha256(pixel.read_bytes()).hexdigest(),
         "implementRegionXYXY": [0, 0, 2, 2], "imageSizePixels": [10, 10],
         "objectDepth": None, "objectLocalAttachments": None}
        for i in (0, count - 1)]}
    names = ["left_hand", "right_hand"]
    model = {
        "basis": "synthetic orthographic model; occluded depth and symmetric contacts inferred",
        "pixelsPerMeter": 100., "scaleRelativeError": .1, "pixelErrorPixels": 2.,
        "contactErrorMeters": .01, "originPixels": [1, 1],
        "worldOrigin": [0, 0, 0], "worldFromCamera": np.eye(3).tolist(),
        "localContacts": {n: payload["frames"][0]["joints"][n] for n in names},
        "poseAssumptions": [
            {"depthMeters": 0., "depthErrorMeters": .2,
             "rotationErrorRadians": .1, "quaternionXYZW": [0, 0, 0, 1]}
            for _ in range(2)],
    }
    if projection == "perspective":
        model["projection"] = projection
        for field in ("pixelsPerMeter", "scaleRelativeError", "originPixels",
                      "worldOrigin", "worldFromCamera"):
            del model[field]
        for assumption in model["poseAssumptions"]:
            assumption.update(
                depthMeters=2.,
                intrinsicsFullImage=[[100., 0., 1.], [0., 100., 1.], [0., 0., 1.]],
                worldFromCamera=np.eye(3).tolist(), cameraOriginWorld=[0., 0., -2.])
    kwargs = dict(video_path=tmp_path / "candidate.mp4", clock_path=clock_path,
                  frame_paths={0: pixel, count - 1: pixel}, attachment_tolerance_meters=1e-6)
    constraint = producer.produce_shared_object_hypothesis(observations, model, **kwargs)
    payload["equipmentConstraints"] = constraint
    payload["sourceObjectBinding"] = binding
    report = validate_rig_playback(payload)
    assert report["equipment"]["attachment"]["passed"]
    joint_names = list(payload["frames"][0]["joints"])
    points = np.array([[f["joints"][name] for name in joint_names] for f in payload["frames"]])
    assert not validate_grip(points, joint_names, constraint)["attachment"]["passed"]
    assert validate_grip_keyframes(payload, points, joint_names, constraint)["attachment"]["passed"]
    evidence = report["equipment"]["attachment"]["sourceEvidence"]
    assert not evidence["sourceContactEstablished"]
    assert evidence["cameraCalibrationUncertainty"] == "not_bounded"
    assert not evidence["observationUncertaintyWithinAttachmentTolerance"]
    assert evidence["maximumObservationContactErrorBoundMeters"] > .2
    assert evidence["intermediateUncertainty"] == "unbounded_without_acceleration_model"
    invalid = copy.deepcopy(payload)
    invalid["equipmentConstraints"]["sharedObject"]["contactErrorBoundMetersAtObservations"] = [0.]
    assert not validate_rig_playback(invalid)["equipment"]["passed"]
    assert constraint["sharedObject"]["geometryProvenance"] == "inferred"
    assert constraint["sharedObject"]["sourceObservations"]["observations"][0]["objectDepth"] is None
    assert min(constraint["sharedObject"]["contactErrorBoundMetersAtObservations"]) > .2
    payload["sourceObjectBinding"] = {**binding, "candidateSha256": "c" * 64}
    assert not validate_rig_playback(payload)["equipment"]["passed"]
    assert not validate_grip_keyframes(payload, points, joint_names, constraint)["passed"]
    for field in ("candidateSha256", "clockSha256", "sourceVideoSha256"):
        wrong = copy.deepcopy(observations)
        wrong[field] = "d" * 64
        with pytest.raises(ValueError, match="identity mismatch"):
            producer.produce_shared_object_hypothesis(wrong, model, **kwargs)
    wrong = copy.deepcopy(observations)
    wrong["observations"][0]["sourceTimeSec"] += .1
    with pytest.raises(ValueError, match="frame/clock mismatch"):
        producer.produce_shared_object_hypothesis(wrong, model, **kwargs)
    pixel.write_bytes(b"changed")
    with pytest.raises(ValueError, match="frame/clock mismatch"):
        producer.produce_shared_object_hypothesis(observations, model, **kwargs)


def test_source_bound_producer_refuses_partial_fragment_even_with_valid_clock(tmp_path, monkeypatch):
    payload = accepted_payload()
    count = len(payload["frames"])
    clock_path = tmp_path / "clock.json"
    clock_path.write_text("clock bytes")
    pixel = tmp_path / "frame.png"
    original = tmp_path / "original.avi"
    writer = cv2.VideoWriter(str(original), cv2.VideoWriter_fourcc(*"MJPG"), 10., (10, 10))
    for _ in range(count):
        writer.write(np.zeros((10, 10, 3), dtype=np.uint8))
    writer.release()
    capture = cv2.VideoCapture(str(original))
    ok, image = capture.read()
    capture.release()
    assert ok
    cv2.imwrite(str(pixel), image)
    clock = {
        "sourceVideoSha256": "a" * 64, "outputVideoSha256": "b" * 64,
        "sourceVideoPath": str(original),
        "frames": [{"sourceFrameIndex": i, "sourceTimeSec": float(i)} for i in range(count)],
    }
    monkeypatch.setattr(producer, "load_verified_source_frame_clock", lambda *a, **k: clock)
    binding = {
        "sourceVideoSha256": "a" * 64, "candidateSha256": "b" * 64,
        "clockSha256": hashlib.sha256(clock_path.read_bytes()).hexdigest(),
    }
    observations = {**binding, "observations": [
        {"candidateFrameIndex": index, "originalFrameIndex": index,
         "sourceTimeSec": float(index),
         "frameSha256": hashlib.sha256(pixel.read_bytes()).hexdigest(),
         "implementRegionXYXY": [0, 0, 2, 2], "implementStatus": status,
         "imageSizePixels": [10, 10]}
        for index, status in ((0, "partial"), (1, "visible"))]}
    model = {
        "basis": "explicit synthetic assumptions", "pixelsPerMeter": 100.,
        "scaleRelativeError": 0., "pixelErrorPixels": 0., "contactErrorMeters": 0.,
        "originPixels": [0., 0.], "worldOrigin": [0., 0., 0.],
        "worldFromCamera": np.eye(3).tolist(),
        "localContacts": {"left_hand": [0., 0., 0.], "right_hand": [.1, 0., 0.]},
        "poseAssumptions": [{
            "depthMeters": 0., "depthErrorMeters": 0.,
            "rotationErrorRadians": 0., "quaternionXYZW": [0., 0., 0., 1.],
        } for _ in range(2)],
    }
    with pytest.raises(ValueError, match="partial implement evidence"):
        producer.produce_shared_object_hypothesis(
            observations, model, video_path=tmp_path / "candidate.mp4",
            clock_path=clock_path, frame_paths={0: pixel, 1: pixel},
            attachment_tolerance_meters=.01)


def test_perspective_lift_preserves_projection_and_bounds_depth_prior():
    camera = np.array([[700., 25., 320.], [0., 500., 180.], [0., 0., 1.]])
    region = [390., 90., 410., 110.]
    rotation = producer.Rotation.from_rotvec([.2, -.3, .1]).as_matrix()
    origin = np.array([1., 2., 3.])
    arguments = dict(depth_meters=3., depth_error_meters=.4, pixel_error_pixels=8.)
    position, bound = producer.lift_perspective_region(
        region, camera, rotation, origin, **arguments)
    camera_position = rotation.T @ (position-origin)
    projected = camera @ camera_position
    np.testing.assert_allclose(projected[:2]/projected[2], [400., 100.])
    # Independent corner-depth/pixel-circle replay, including the cross term.
    for depth in (2.6, 3.4):
        for angle in np.linspace(0., 2*np.pi, 33):
            pixel = np.array([400., 100.]) + 8*np.array([np.cos(angle), np.sin(angle)])
            point = rotation @ (np.linalg.solve(camera, np.r_[pixel, 1.])*depth) + origin
            assert np.linalg.norm(point-position) <= bound + 1e-12
    for invalid_depth in (0., .4, float("nan")):
        with pytest.raises(ValueError, match="positive depth interval"):
            producer.lift_perspective_region(
                region, camera, rotation, origin,
                **{**arguments, "depth_meters": invalid_depth})


@pytest.mark.parametrize("status", ["partial", "occluded"])
def test_fragment_or_missing_object_identity_is_not_a_valid_pose_center(status):
    observation = {"implementStatus": status,
                   "visibleImplementRegionXYXY": [20, 20, 40, 40],
                   "headObservations": [
                       {"status": "visible", "visibleRegionXYXY": [20, 20, 30, 30]}]}
    assert observation["implementStatus"] != "visible"
    assert "implementRegionXYXY" not in observation
    # One visible head or an occlusion does not define the rigid object's center.
    assert not observation.get("headRegionsXYXY")
