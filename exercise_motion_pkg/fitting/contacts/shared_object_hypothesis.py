"""Source-bound geometric hypotheses; never metric measurements or admission.

The explicit camera model is intentionally independent of the hands being
validated. Occluded depth, orientation and grip symmetry remain assumptions.
Uncertainty is propagated as conservative bounds, not used to relax attachment.
"""
import copy
import hashlib
from pathlib import Path

import cv2
import numpy as np
from scipy.spatial.transform import Rotation, Slerp

from exercise_motion_pkg.infrastructure.verified_frame_clock import load_verified_source_frame_clock


def _digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def orthographic_rigid_head_lifts(projection, offset, head_pixels, body_centers,
                                  *, head_spacing_meters, depth_offsets_meters):
    """Enumerate rigid head tracks in the supplied camera's domain.

    Head pixels may be interpolated proposals, not observations. Depth offsets
    are explicit relative priors; opposite tilt signs are observationally
    indistinguishable. None of these candidates carries admission authority.
    """
    projection, offset, pixels, centers, depths = (
        np.asarray(value, dtype=float) for value in
        (projection, offset, head_pixels, body_centers, depth_offsets_meters)
    )
    spacing = float(head_spacing_meters)
    if (projection.shape != (2, 3) or offset.shape != (2,)
            or pixels.ndim != 3 or pixels.shape[1:] != (2, 2) or not len(pixels)
            or centers.shape != (len(pixels), 3) or depths.ndim != 1 or not depths.size
            or not all(np.isfinite(a).all() for a in
                       (projection, offset, pixels, centers, depths))
            or not np.isfinite(spacing) or spacing <= 0
            or np.linalg.matrix_rank(projection) != 2):
        raise ValueError("invalid orthographic head-lift inputs")
    _, _, axes = np.linalg.svd(projection)
    depth_axis = axes[-1]
    # Give signed depth offsets a deterministic meaning for this projection.
    depth_axis *= np.sign(depth_axis[np.argmax(abs(depth_axis))])
    inverse = np.linalg.pinv(projection)
    planar_centers = (pixels.mean(axis=1) - offset) @ inverse.T
    planar_span = (pixels[:, 1] - pixels[:, 0]) @ inverse.T
    planar_length = np.linalg.norm(planar_span, axis=1)
    if np.any(planar_length > spacing + 1e-10):
        raise ValueError("head pixels exceed projected capacity of rigid spacing")
    depth_span = np.sqrt(np.maximum(0., spacing**2 - planar_length**2))
    for depth in depths:
        midpoint = planar_centers + ((centers @ depth_axis) + depth)[:, None] * depth_axis
        for tilt in (-1, 1):
            span = planar_span + tilt * depth_span[:, None] * depth_axis
            yield {
                "depthOffsetMeters": float(depth), "tiltSign": tilt,
                "geometryProvenance": "inferred", "metricGeometryMeasured": False,
                "headCenters": np.stack((midpoint - span/2, midpoint + span/2), axis=1),
            }


def order_head_enclosures(boxes, named_directions, *, cyclic=False, continuity=1.,
                          exposure_frames=None, cycle_frames=None):
    """Associate unordered head boxes with one directed material axis.

    ``named_directions`` contains projected second-minus-first endpoint
    observations in the same order as the object-local grip pair. Missing
    observations supply no unary preference. When exposure times are known,
    a change of direction costs more across a short interval. This is a
    proposal prior, not evidence that the object did not rotate.
    """
    boxes = np.asarray(boxes, dtype=float)
    directions = np.asarray(named_directions, dtype=float)
    if (boxes.ndim != 3 or boxes.shape[1:] != (2, 4) or not len(boxes)
            or directions.shape != (len(boxes), 2)
            or not np.isfinite(boxes).all()
            or np.any(boxes[..., :2] > boxes[..., 2:])
            or not np.isfinite(continuity) or continuity < 0):
        raise ValueError("invalid head association inputs")
    centers = (boxes[..., :2] + boxes[..., 2:]) / 2
    spans = centers[:, 1] - centers[:, 0]
    spans /= np.maximum(np.linalg.norm(spans, axis=1, keepdims=True), 1e-12)
    directions = np.where(np.isfinite(directions).all(axis=1, keepdims=True),
                          directions, 0.)
    directions /= np.maximum(np.linalg.norm(directions, axis=1, keepdims=True), 1e-12)
    signs = np.array([1., -1.])
    unary = -(spans * directions).sum(axis=1)[:, None] * signs
    sign_products = np.outer(signs, signs)
    weights = np.full(len(boxes), continuity, dtype=float)
    if exposure_frames is not None:
        frames = np.asarray(exposure_frames, dtype=float)
        if (frames.shape != (len(boxes),) or not np.isfinite(frames).all()
                or np.any(np.diff(frames) <= 0)):
            raise ValueError("head association exposures must be strictly increasing")
        gaps = np.diff(frames)
        if cyclic:
            if cycle_frames is None or not np.isfinite(cycle_frames) or cycle_frames <= frames[-1] - frames[0]:
                raise ValueError("head association cycle must contain all exposures")
            gaps = np.r_[gaps, cycle_frames - (frames[-1] - frames[0])]
        if len(gaps):
            weights[:len(gaps)] *= np.median(gaps) / gaps
    best = None
    for first in range(2):
        cost = np.full(2, np.inf)
        cost[first] = unary[0, first]
        predecessors = []
        for i in range(1, len(boxes)):
            scores = cost[:, None] - weights[i-1] * (spans[i-1] @ spans[i]) * sign_products
            predecessor = scores.argmin(axis=0)
            predecessors.append(predecessor)
            cost = scores[predecessor, np.arange(2)] + unary[i]
        if cyclic:
            cost -= weights[-1] * (spans[-1] @ spans[0]) * sign_products[:, first]
        terminal = int(cost.argmin())
        if best is None or cost[terminal] < best[0]:
            states = [terminal]
            for predecessor in reversed(predecessors):
                states.append(int(predecessor[states[-1]]))
            best = (cost[terminal], states[::-1])
    indices = np.asarray(best[1])[:, None] ^ np.arange(2)
    return boxes[np.arange(len(boxes))[:, None], indices]


def orthographic_material_object_seed(projection, offset, head_pixels, palm_points,
                                      local_heads, local_palms, *, tilt_sign,
                                      head_enclosures=None, cyclic_roll_weight=0.):
    """Lift projected head centers and initialize depth/roll from material palms.

    Head correspondences must already be ordered in the object frame. Palms
    choose only the unobserved roll and common depth; they do not overwrite
    head pixels or change declared object dimensions. If enclosures are
    supplied, latent pixel centers may move within them to fit rigid spacing.
    A positive cyclic roll weight (in square meters) couples inferred rolls
    across keys without changing ordered head centers. This is a joint-fit
    seed, not proof of source contact or depth.
    """
    palms, heads, contacts = (
        np.asarray(values, dtype=float) for values in (palm_points, local_heads, local_palms)
    )
    if (palms.shape != (len(head_pixels), 2, 3)
            or heads.shape != (2, 3) or contacts.shape != (2, 3)
            or tilt_sign not in (-1, 1)
            or not np.isfinite(cyclic_roll_weight) or cyclic_roll_weight < 0
            or not all(np.isfinite(a).all() for a in (palms, heads, contacts))):
        raise ValueError("invalid two-palm object seed")
    head_vector = heads[1] - heads[0]
    spacing = np.linalg.norm(head_vector)
    if head_enclosures is not None:
        pixels = np.asarray(head_pixels, dtype=float)
        boxes = np.asarray(head_enclosures, dtype=float)
        if (boxes.shape != (*pixels.shape[:2], 4)
                or not np.isfinite(boxes).all()
                or np.any(boxes[..., :2] > boxes[..., 2:])):
            raise ValueError("invalid ordered head enclosures")
        inverse = np.linalg.pinv(np.asarray(projection, dtype=float))
        lengths = np.linalg.norm((pixels[:, 1] - pixels[:, 0]) @ inverse.T, axis=1)
        factors = np.minimum(1., spacing / np.maximum(lengths, 1e-12))
        midpoints = pixels.mean(axis=1, keepdims=True)
        head_pixels = midpoints + factors[:, None, None] * (pixels - midpoints)
        if (np.any(head_pixels < boxes[..., :2]) or np.any(head_pixels > boxes[..., 2:])):
            raise ValueError("rigid head seed lies outside supplied enclosures")
    hypotheses = orthographic_rigid_head_lifts(
        projection, offset, head_pixels, palms.mean(axis=1),
        head_spacing_meters=spacing, depth_offsets_meters=[0.])
    lifted = next(row["headCenters"] for row in hypotheses if row["tiltSign"] == tilt_sign)
    projection = np.asarray(projection, dtype=float)
    depth_axis = np.linalg.svd(projection)[2][-1]
    local_axis = head_vector / spacing
    world_axis = (lifted[:, 1] - lifted[:, 0]) / spacing
    # Make the axial gauge explicit. An inter-palm vector parallel to the
    # shaft has no roll leverage; contact midpoint can still constrain roll.
    origin = heads.mean(axis=0)
    local_relative = contacts - origin
    local_radial = local_relative - (local_relative @ local_axis)[:, None] * local_axis
    axis = np.eye(3)[np.argmin(abs(local_axis))]
    axis -= (axis @ local_axis) * local_axis
    axis /= np.linalg.norm(axis)
    local_basis = np.stack((local_axis, axis, np.cross(local_axis, axis)), axis=1)
    side = np.cross(depth_axis, world_axis)
    axial = np.linalg.norm(side, axis=1) < 1e-10
    side[axial] = np.cross(projection[0], world_axis[axial])
    side /= np.linalg.norm(side, axis=1)[:, None]
    world_basis = np.stack((world_axis, side, np.cross(world_axis, side)), axis=-1)
    center = lifted.mean(axis=1)
    along = (local_relative @ local_axis)[None, :, None] * world_axis[:, None]
    target = palms - center[:, None] - along
    radial = local_radial @ local_basis[:, 1:]
    first = np.einsum("fij,hj->fhi", world_basis[..., 1:], radial)
    second = np.cross(world_axis[:, None], first)
    # Eliminate a free depth translation before choosing the axial roll.
    def remove_common_depth(vectors):
        return vectors - (vectors.mean(axis=1) @ depth_axis)[:, None, None] * depth_axis

    target, first, second = map(remove_common_depth, (target, first, second))
    # With depth eliminated the two radial basis vectors need not have equal
    # projected length. Search the bounded, one-dimensional roll gauge.
    angles = np.linspace(-np.pi, np.pi, 72, endpoint=False)
    residual = (target[:, None] - np.cos(angles)[None, :, None, None] * first[:, None]
                - np.sin(angles)[None, :, None, None] * second[:, None])
    roll_cost = np.sum(residual**2, axis=(2, 3))
    if cyclic_roll_weight:
        # Compare actual material orientation across keys, not gauge angles:
        # the camera-derived transverse basis may itself turn abruptly.
        matrices = (Rotation.from_rotvec(
            (world_axis[:, None] * angles[None, :, None]).reshape(-1, 3)
        ).as_matrix().reshape(len(world_axis), len(angles), 3, 3)
            @ world_basis[:, None] @ local_basis.T)
        next_matrices = np.roll(matrices, -1, axis=0)
        transition = cyclic_roll_weight * (
            3. - np.einsum("ftij,fsij->fts", matrices, next_matrices))
        # Solve the circular chain exactly over the same bounded roll grid.
        states = np.arange(len(angles))
        costs = np.full((len(angles), len(angles)), np.inf)
        costs[states, states] = roll_cost[0]
        predecessors = []
        for i in range(1, len(roll_cost)):
            scores = costs[:, :, None] + transition[i-1]
            parents = scores.argmin(axis=1)
            costs = np.take_along_axis(scores, parents[:, None], axis=1)[:, 0] + roll_cost[i]
            predecessors.append(parents)
        start, end = np.unravel_index((costs + transition[-1].T).argmin(), costs.shape)
        path = [end]
        for parents in reversed(predecessors):
            path.append(parents[start, path[-1]])
        roll = angles[path[::-1]]
    else:
        roll = angles[roll_cost.argmin(axis=1)]
    rotations = (Rotation.from_rotvec(world_axis * roll[:, None]).as_matrix()
                 @ world_basis @ local_basis.T)
    offsets = np.einsum("fij,hj->fhi", rotations, local_relative)
    center += ((palms - center[:, None] - offsets).mean(axis=1) @ depth_axis)[:, None] * depth_axis
    translations = center - np.einsum("fij,j->fi", rotations, origin)
    return translations, Rotation.from_matrix(rotations).as_quat()


def lift_perspective_region(region, intrinsics, world_from_camera, world_origin,
                            *, depth_meters, depth_error_meters, pixel_error_pixels):
    """Lift an enclosure centre with an explicit camera-z prior, not measured depth.

    Pixel uncertainty is an Euclidean image-plane bound supplied by the caller.
    The returned conservative 3D bound includes the pixel/depth cross term.
    Camera calibration uncertainty is NOT included; callers must retain it
    separately rather than presenting this conditional bound as ground truth.
    """
    box = np.asarray(region, dtype=float)
    camera = np.asarray(intrinsics, dtype=float)
    rotation = np.asarray(world_from_camera, dtype=float)
    origin = np.asarray(world_origin, dtype=float)
    values = np.asarray([depth_meters, depth_error_meters, pixel_error_pixels], float)
    if (box.shape != (4,) or camera.shape != (3, 3)
            or rotation.shape != (3, 3) or origin.shape != (3,)
            or not all(np.isfinite(v).all() for v in (box, camera, rotation, origin, values))
            or np.any(box[2:] <= box[:2])
            or values[0] <= values[1] or np.any(values[1:] < 0)
            or not np.allclose(camera[2], [0., 0., 1.], atol=1e-12, rtol=0.)
            or camera[0, 0] <= 0 or camera[1, 1] <= 0
            or abs(np.linalg.det(camera)) < 1e-12
            or not np.allclose(rotation.T @ rotation, np.eye(3), atol=1e-8, rtol=0.)
            or not np.isclose(np.linalg.det(rotation), 1., atol=1e-8, rtol=0.)):
        raise ValueError("invalid perspective region or explicit positive depth interval")
    inverse = np.linalg.inv(camera)
    ray = inverse @ np.r_[(box[:2] + box[2:]) / 2., 1.]
    ray_error = np.linalg.norm(inverse[:, :2], ord=2) * values[2]
    bound = np.linalg.norm(ray) * values[1] + (values[0] + values[1]) * ray_error
    return rotation @ (ray * values[0]) + origin, float(bound)


def _verify_source_pixels(clock, rows, frame_paths):
    """Hash-matching annotation PNGs alone do not prove original-video pixels."""
    wanted = {row["originalFrameIndex"]: row for row in rows}
    capture = cv2.VideoCapture(clock["sourceVideoPath"])
    try:
        for index in range(max(wanted) + 1):
            ok, image = capture.read()
            if not ok:
                raise ValueError("cannot decode original object evidence")
            if index not in wanted:
                continue
            row = wanted[index]
            retained = cv2.imread(str(frame_paths[row["candidateFrameIndex"]]))
            if retained is None or not np.array_equal(image, retained):
                raise ValueError("object observation pixels differ from original source")
            height, width = image.shape[:2]
            if row["imageSizePixels"] != [width, height]:
                raise ValueError("object observation image dimensions mismatch")
    finally:
        capture.release()


def produce_shared_object_hypothesis(observations, model, *, video_path, clock_path,
                                     frame_paths, attachment_tolerance_meters):
    """Lift rough pixel enclosures using an explicitly supplied metric model.

    model contains pixelsPerMeter, scaleRelativeError, originPixels,
    worldFromCamera (proper rotation), worldOrigin, and one poseAssumptions row
    per observation with depthMeters, depthErrorMeters, quaternionXYZW and
    rotationErrorRadians. localContacts and contactErrorMeters are declared
    object-local geometry. pixelErrorPixels is an *assumed* enclosure-centre
    bound, not a claim that the enclosure is a measured endpoint error.

    With projection="perspective", each pose assumption instead supplies
    intrinsicsFullImage, worldFromCamera and cameraOriginWorld. depthMeters is
    camera-z, not distance along the ray. Its interval must stay in front of
    the camera. Bounds are conditional on the supplied camera calibration.
    """
    clock = load_verified_source_frame_clock(
        Path(clock_path), expected_video_path=Path(video_path))
    binding = {
        "sourceVideoSha256": clock["sourceVideoSha256"],
        "candidateSha256": clock["outputVideoSha256"],
        "clockSha256": _digest(clock_path),
    }
    if any(observations.get(key) != value for key, value in binding.items()):
        raise ValueError("shared object source identity mismatch")
    rows = observations.get("observations")
    if not isinstance(rows, list) or len(rows) < 2:
        raise ValueError("shared object needs at least two source observations")
    if not isinstance(model.get("basis"), str) or not model["basis"].strip():
        raise ValueError("explicit inference basis required")
    count = len(clock["frames"])
    indices = [row["candidateFrameIndex"] for row in rows]
    if (any(type(i) is not int for i in indices) or indices != sorted(set(indices))
            or indices[0] < 0 or indices[-1] >= count):
        raise ValueError("observations must be ordered unique source-clock frames")
    for row, index in zip(rows, indices):
        expected = clock["frames"][index]
        if (row["originalFrameIndex"] != expected["sourceFrameIndex"]
                or row["sourceTimeSec"] != expected["sourceTimeSec"]
                or _digest(frame_paths[index]) != row["frameSha256"]):
            raise ValueError("shared object observation frame/clock mismatch")
    _verify_source_pixels(clock, rows, frame_paths)
    projection = model.get("projection", "orthographic")
    if projection not in ("orthographic", "perspective"):
        raise ValueError("unsupported hypothesis projection")
    scale = float(model["pixelsPerMeter"]) if projection == "orthographic" else 1.
    relative = float(model["scaleRelativeError"]) if projection == "orthographic" else 0.
    pixel_error = float(model["pixelErrorPixels"])
    contact_error = float(model["contactErrorMeters"])
    scalar_values = [scale, relative, pixel_error, contact_error, attachment_tolerance_meters]
    if (not np.isfinite(scalar_values).all() or scale <= 0 or not 0 <= relative < 1
            or min(scalar_values[2:]) < 0):
        raise ValueError("invalid hypothesis scale or uncertainty")
    origin = np.asarray(model["originPixels"] if projection == "orthographic" else [0, 0], float)
    world_origin = np.asarray(model["worldOrigin"] if projection == "orthographic" else [0, 0, 0], float)
    world_rotation = np.asarray(model["worldFromCamera"] if projection == "orthographic" else np.eye(3), float)
    if (origin.shape != (2,) or world_origin.shape != (3,) or world_rotation.shape != (3, 3)
            or not all(np.isfinite(v).all() for v in (origin, world_origin, world_rotation))
            or not np.allclose(world_rotation.T @ world_rotation, np.eye(3), atol=1e-8)
            or not np.isclose(np.linalg.det(world_rotation), 1.)):
        raise ValueError("invalid camera/world model")
    contacts = model["localContacts"]
    local = np.asarray(list(contacts.values()), float)
    if (len(contacts) != 2 or local.shape != (2, 3) or not np.isfinite(local).all()
            or not all(isinstance(n, str) and n for n in contacts)):
        raise ValueError("two explicit local contact hypotheses required")
    distance = float(np.linalg.norm(local[0] - local[1]))
    if distance <= .001:
        raise ValueError("degenerate local contacts")
    assumptions = model["poseAssumptions"]
    if len(assumptions) != len(rows):
        raise ValueError("pose assumptions must cover observed frames")
    translations, rotations, bounds = [], [], []
    for row, assumption in zip(rows, assumptions):
        # A visible fragment is not an enclosure centre. Only an explicit,
        # complete object enclosure may initialize a geometric pose.
        if row.get("implementStatus", "visible") != "visible":
            raise ValueError("partial implement evidence cannot initialize object pose")
        box = np.asarray(row["implementRegionXYXY"], float)
        size = np.asarray(row["imageSizePixels"], float)
        if (box.shape != (4,) or size.shape != (2,)
                or not np.isfinite(box).all() or not np.isfinite(size).all()
                or np.any(box[:2] < 0) or np.any(box[2:] > size)
                or np.any(box[2:] <= box[:2])):
            raise ValueError("invalid observed enclosure")
        depth, depth_error, angle_error = (
            float(assumption[key]) for key in
            ("depthMeters", "depthErrorMeters", "rotationErrorRadians"))
        quat = np.asarray(assumption["quaternionXYZW"], float)
        if (not np.isfinite([depth, depth_error, angle_error]).all()
                or depth_error < 0 or not 0 <= angle_error <= np.pi
                or quat.shape != (4,) or not np.isfinite(quat).all()
                or not np.isclose(np.linalg.norm(quat), 1., atol=1e-6)):
            raise ValueError("invalid occluded pose assumption")
        if projection == "perspective":
            position, position_error = lift_perspective_region(
                box, assumption["intrinsicsFullImage"],
                assumption["worldFromCamera"], assumption["cameraOriginWorld"],
                depth_meters=depth, depth_error_meters=depth_error,
                pixel_error_pixels=pixel_error)
        else:
            xy = ((box[:2] + box[2:]) / 2 - origin) / scale
            position = world_rotation @ np.r_[xy, depth] + world_origin
            position_error = (
                pixel_error / scale + np.linalg.norm(xy) * relative
            ) / (1 - relative) + depth_error
        translations.append(position.tolist())
        rotations.append(quat)
        # Worst-case norm bound; no independence or Gaussian noise assumption.
        bounds.append(float(position_error + contact_error
                            + 2 * np.max(np.linalg.norm(local, axis=1)) * np.sin(angle_error / 2)))
    times = np.asarray([row["sourceTimeSec"] for row in rows])
    all_times = np.asarray([row["sourceTimeSec"] for row in clock["frames"]])
    if np.any(np.diff(times) <= 0) or np.any(np.diff(all_times) <= 0):
        raise ValueError("strictly increasing source times required")
    translations = np.asarray(translations)
    positions = np.stack([np.interp(all_times, times, translations[:, axis])
                          for axis in range(3)], axis=1)
    quaternions = Slerp(times, Rotation.from_quat(rotations))(all_times).as_quat()
    shared = {
        "hypothesisSchemaVersion": 1, "sourceBinding": binding,
        "geometryProvenance": "inferred", "inferenceBasis": model["basis"],
        "sourceObservations": copy.deepcopy(observations),
        "modelAssumptions": copy.deepcopy(model),
        "uncertaintyConditioning": "supplied_camera_calibration",
        "sourceAdmissionEstablished": False,
        "interpolationProvenance": "inferred_linear_translation_shortest_arc_rotation",
        "contactErrorBoundMetersAtObservations": bounds,
        "intermediateUncertainty": "unbounded_without_acceleration_model",
        "localContacts": copy.deepcopy(contacts),
        "attachmentToleranceMeters": float(attachment_tolerance_meters),
        "poses": [{"translation": p.tolist(), "quaternionXYZW": q.tolist()}
                  for p, q in zip(positions, quaternions)],
        "observedFrameIndices": indices,
        "poseEvidence": {
            "observed": "model_assumption_at_complete_implement_enclosures",
            "unobserved": "inferred_interpolation",
            "partialFragmentBoundsUsedAsPoseCenters": False,
            "headObservationsUsedAsMeasuredCenters": False,
            "depthRollAndScale": "unknown_unless_explicitly_assumed_by_model",
        },
    }
    return {
        "handRelationship": "rigid_pair", "available": True,
        "endpointPair": list(contacts), "distanceMeters": distance,
        "distanceSource": "explicit_inferred_object_geometry",
        "toleranceMeters": float(attachment_tolerance_meters), "sharedObject": shared,
    }


def validate_hypothesis_binding(shared, binding):
    """A consumer must supply its own source identity, not trust the object."""
    expected = shared.get("sourceBinding")
    if (not isinstance(binding, dict) or not isinstance(expected, dict)
            or set(expected) != {"sourceVideoSha256", "candidateSha256", "clockSha256"}
            or any(not isinstance(value, str) or len(value) != 64
                   or any(c not in "0123456789abcdef" for c in value)
                   for value in expected.values())
            or any(binding.get(key) != value for key, value in expected.items())):
        raise ValueError("shared object playback source binding missing or mismatched")


def hypothesis_uncertainty_report(shared):
    """Keep model-relative attachment separate from source-contact evidence.

    A small residual to an inferred target does not resolve that target's
    uncertainty. Never interpret missing/intermediate bounds as zero error.
    """
    bounds = np.asarray(shared.get("contactErrorBoundMetersAtObservations"), float)
    source_observations = shared.get("sourceObservations")
    if not isinstance(source_observations, dict):
        raise ValueError("invalid shared object source observations")
    observations = source_observations.get("observations")
    if not isinstance(observations, list):
        raise ValueError("invalid shared object source observations")
    tolerance = shared.get("attachmentToleranceMeters")
    if (bounds.ndim != 1 or len(bounds) != len(observations) or len(bounds) < 2
            or not np.isfinite(bounds).all() or np.any(bounds < 0.)
            or isinstance(tolerance, bool) or not isinstance(tolerance, (int, float))
            or not np.isfinite(tolerance) or tolerance < 0.):
        raise ValueError("invalid shared object contact uncertainty")
    maximum = float(np.max(bounds))
    # Schema v1 has no bounded interpolation error model. Sparse observation
    # bounds cannot certify the unobserved trajectory or the loop seam.
    return {
        "geometryProvenance": "inferred",
        "maximumObservationContactErrorBoundMeters": maximum,
        "uncertaintyConditioning": shared.get(
            "uncertaintyConditioning", "supplied_camera_calibration"),
        "cameraCalibrationUncertainty": "not_bounded",
        "observationUncertaintyWithinAttachmentTolerance": maximum <= tolerance,
        "intermediateUncertainty": "unbounded_without_acceleration_model",
        "sourceContactEstablished": False,
        "reason": "inferred_target_residual_is_not_source_contact_evidence",
    }
