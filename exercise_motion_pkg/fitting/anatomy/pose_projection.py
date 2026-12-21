"""Measure pose alignment and joint errors under one fixed camera per clip."""
from __future__ import annotations

import copy
import math
import statistics
import threading
from collections import OrderedDict
from typing import Any

from ...contracts.source_pose_digest import _payload_digest
from ...contracts.pose_timeline import (
    _canonical_source_pose_timeline,
    source_timeline_mapping_identity,
    _source_timeline_mapping_declared,
    _canonical_source_pose_pair,
    source_pose_reference_for_motion,
    source_comparison_time,
)
from .projection_geometry import (
    POSE_JOINTS,
    LOWER_BODY_JOINTS,
    ANGLE_CHAINS,
    ALIGNMENT_JOINTS,
    _global_similarity_transform,
    _bilateral_name,
    _pose_frames,
    _motion_frame_at_time,
    _nearest_normalized_frame,
    _point,
    _project_motion_point,
    _motion_point_in_camera_frame,
    _lift_source_joint_to_camera_frame,
    _invert_similarity,
    _projection_axis_label,
    _similarity_transform,
    _apply_similarity,
    _angle_degrees,
    _angle_degrees_3d,
    _body_span,
    _body_span_3d,
    _median,
    _percentile,
    _number_or_inf,
    _rigid_camera_placement,
)


PROJECTION_COARSE_ANGLE_STEP_DEGREES = 15.0
PROJECTION_REFINEMENT_STEPS_DEGREES = (3.0, 0.5)


_CAMERA_FIDELITY_CACHE: "OrderedDict[tuple[str, str, str | None, str | None], dict[str, Any]]" = OrderedDict()
_CAMERA_FIDELITY_CACHE_LIMIT = 256
_CAMERA_FIDELITY_CACHE_LOCK = threading.Lock()


def registered_camera_pose_fidelity_metrics(source_payload, motion_payload, *, camera_reference=None,
                                            camera_orientation=None):
    """Fit one scaled orthographic camera using proximal joints, never each pose.

    Camera elevation and scene rotation are nuisance parameters. Distal joints
    are held out of registration so their errors cannot steer the camera fit.
    """
    # The refinement chain re-evaluates the unchanged baseline clip once per
    # proposal; the camera registration (a least_squares fit per bilateral
    # swap) dominates that repeat cost. Results are pure functions of the
    # payloads, so they memoize safely.
    source_payload, mapping_error = _canonical_source_pose_timeline(source_payload, motion_payload)
    if mapping_error:
        return _unavailable_metrics(
            source_frame_count=len((source_payload or {}).get("frames", [])),
            motion_frame_count=len((motion_payload or {}).get("frames", [])),
            reason=mapping_error,
        )
    cache_key = None
    if camera_orientation is None or isinstance(camera_orientation, list):
        try:
            reference_digest = _payload_digest(camera_reference) if camera_reference is not None else None
            orientation_digest = (
                _payload_digest(list(camera_orientation)) if camera_orientation is not None else None)
            cache_key = (
                _payload_digest(source_payload), _payload_digest(motion_payload),
                reference_digest, orientation_digest)
        except (TypeError, ValueError):
            cache_key = None
    if cache_key is not None:
        with _CAMERA_FIDELITY_CACHE_LOCK:
            cached = _CAMERA_FIDELITY_CACHE.get(cache_key)
            if cached is not None:
                _CAMERA_FIDELITY_CACHE.move_to_end(cache_key)
                cached = copy.deepcopy(cached)
        if cached is not None:
            return cached
    metrics = _registered_camera_pose_fidelity_metrics_uncached(
        source_payload, motion_payload,
        camera_reference=camera_reference, camera_orientation=camera_orientation)
    if cache_key is not None and metrics.get("available") is not None:
        with _CAMERA_FIDELITY_CACHE_LOCK:
            _CAMERA_FIDELITY_CACHE[cache_key] = copy.deepcopy(metrics)
            while len(_CAMERA_FIDELITY_CACHE) > _CAMERA_FIDELITY_CACHE_LIMIT:
                _CAMERA_FIDELITY_CACHE.popitem(last=False)
    return metrics


def _registered_camera_pose_fidelity_metrics_uncached(source_payload, motion_payload, *,
                                                      camera_reference=None, camera_orientation=None):
    """Fit one scaled orthographic camera using proximal joints, never each pose.

    Camera elevation and scene rotation are nuisance parameters. Distal joints
    are held out of registration so their errors cannot steer the camera fit.
    """
    import numpy as np
    from scipy.optimize import least_squares
    from scipy.spatial.transform import Rotation

    source = _pose_frames(source_payload, source=True)
    motion = pose_frames_for_source_comparison(source_payload, motion_payload)
    retained = motion_payload.get('sourcePoseRegistration')
    if camera_reference is None and isinstance(retained, dict):
        evidence = retained.get('sourcePose', {})
        expected_mapping_identity = source_timeline_mapping_identity(
            source_payload.get("_sourceTimelineMappingApplied")
        )
        retained_camera = retained.get("camera")
        retained_mapping_identity = (
            retained_camera.get("sourceTimelineMappingIdentity")
            if isinstance(retained_camera, dict) else None
        )
        mapping_matches = (
            expected_mapping_identity is None
            or retained_mapping_identity == expected_mapping_identity
        )
        if mapping_matches and all(evidence.get(key) == source_payload.get(key)
                                   for key in ('frames', 'coordinateSpace', 'imageWidth', 'imageHeight', 'sourceTimeOriginSec')):
            camera_reference = retained.get('camera')
    if len(source) < 5 or len(motion) < 5:
        return _unavailable_metrics(source_frame_count=len(source), motion_frame_count=len(motion),
                                    reason="insufficient_pose_frames")
    if camera_reference is not None:
        rotation = np.asarray(camera_reference.get('cameraRotation', []), dtype=float)
        if rotation.shape != (3, 3) or not np.isfinite(rotation).all():
            return _unavailable_metrics(source_frame_count=len(source), motion_frame_count=len(motion),
                                        reason="fixed_camera_registration_unavailable")
        transform = camera_reference.get('cameraImageTransform')
        if not isinstance(transform, (list, tuple)) or len(transform) != 6 or not np.isfinite(transform).all():
            return _unavailable_metrics(source_frame_count=len(source), motion_frame_count=len(motion),
                                        reason="fixed_camera_image_transform_unavailable")
        return _registered_projection_metrics(source, motion, rotation,
                    camera_reference.get('bilateralAssignment') == 'swapped', image_transform=tuple(transform))
    if camera_orientation is not None:
        rotation = np.asarray(camera_orientation, dtype=float)
        if (rotation.shape != (3, 3) or not np.isfinite(rotation).all()
                or not np.allclose(rotation.T @ rotation, np.eye(3), atol=1e-6)
                or not np.isclose(np.linalg.det(rotation), 1.0, atol=1e-6)):
            return _unavailable_metrics(source_frame_count=len(source), motion_frame_count=len(motion),
                                        reason="invalid_reconstruction_camera_orientation")
        metrics = _registered_projection_metrics(source, motion, rotation, False)
        metrics['cameraOrientationAuthority'] = 'reconstruction_camera_coordinates'
        return metrics
    candidates = []
    for swap in (False, True):
        pairs = []
        for frame in source:
            other = _motion_frame_at_time(motion, frame['time'])
            if other is None:
                continue
            pairs.extend((other['joints'][_bilateral_name(name, swap=swap)], frame['joints'][name])
                         for name in ALIGNMENT_JOINTS if name in frame['joints']
                         and _bilateral_name(name, swap=swap) in other['joints'])
        if len(pairs) < 6:
            continue
        x, y = (np.asarray(values) for values in zip(*pairs))
        center_x, center_y = x.mean(0), y.mean(0)
        x, y = x-center_x, y-center_y
        if np.linalg.matrix_rank(x, tol=1e-8) < 2:
            continue
        affine = np.linalg.lstsq(x, y, rcond=None)[0].T
        u, singular, vt = np.linalg.svd(affine, full_matrices=False)
        rows = u @ vt
        orientation = np.vstack([rows, np.cross(rows[0], rows[1])])
        initial = np.r_[Rotation.from_matrix(orientation).as_rotvec(), np.log(max(float(singular.mean()), 1e-8))]
        def residual(parameters):
            rotation = Rotation.from_rotvec(parameters[:3]).as_matrix()
            return (np.exp(parameters[3]) * (x @ rotation[:2].T)-y).ravel()
        solved = least_squares(residual, initial, max_nfev=80)
        if not solved.success or not np.isfinite(solved.x).all():
            continue
        rotation = Rotation.from_rotvec(solved.x[:3]).as_matrix()
        metrics = _registered_projection_metrics(source, motion, rotation, swap)
        metrics['cameraRegistrationRms'] = float(np.sqrt(np.mean(residual(solved.x)**2)))
        candidates.append(metrics)
    if not candidates:
        return _unavailable_metrics(source_frame_count=len(source), motion_frame_count=len(motion),
                                    reason="camera_registration_unavailable")
    # Registration selection uses only held-in proximal evidence.
    return min(candidates, key=lambda metric: metric['cameraRegistrationRms'])


def _registered_projection_metrics(source, motion, rotation, swap, *, image_transform=None):
    import numpy as np
    transformed = [{**frame, 'joints': {name: tuple((rotation @ np.asarray(point)) * [1., -1., -1.])
                    for name, point in frame['joints'].items()}} for frame in motion]
    if image_transform is None:
        image_transform = _global_similarity_transform(source, transformed, horizontal_vector=(1., 0.),
                                                       mirror=False, swap_bilateral=swap)
    if image_transform is None:
        return _unavailable_metrics(source_frame_count=len(source), motion_frame_count=len(motion),
                                    reason='camera_image_alignment_unavailable')
    image_transform = _recenter_constant_image_offset(
        source, transformed, swap, tuple(image_transform))
    metrics = _projection_metrics(source, transformed, horizontal_vector=(1., 0.), mirror=False,
                                   swap_bilateral=swap, image_transform=image_transform)
    return {**metrics, 'cameraModel': 'fixed_scaled_orthographic', 'cameraRotation': rotation.tolist(),
            'cameraImageTransform': list(image_transform),
            'available': True, 'sourceFrameCount': len(source), 'motionFrameCount': len(motion)}


def _recenter_constant_image_offset(source, transformed, swap, image_transform):
    """Absorb one constant whole-body image offset estimated from proximal joints.

    A retained camera is registered before scene placement and support-driven
    whole-body corrections, so the baked clip can sit at a constant offset in
    the camera frame. That offset is placement, not pose error: pose, angles,
    and the SHAPE of root travel remain fully measured without it. Only the
    translation component is re-fit here (never scale or rotation), and only
    from torso/proximal joints, so time-varying drift stays measurable.
    """
    import numpy as np
    residuals = ([], [])
    for source_frame in source:
        motion_frame = _motion_frame_at_time(transformed, source_frame['time'])
        if motion_frame is None:
            continue
        for name in ALIGNMENT_JOINTS:
            source_point = source_frame['joints'].get(name)
            mapped = _bilateral_name(name, swap=swap)
            motion_point = motion_frame['joints'].get(mapped)
            if source_point is None or motion_point is None:
                continue
            projected = _apply_similarity(
                (motion_point[0], -motion_point[1]), image_transform)
            residuals[0].append(projected[0] - source_point[0])
            residuals[1].append(projected[1] - source_point[1])
    if len(residuals[0]) < 6:
        return image_transform
    offset = (float(np.median(residuals[0])), float(np.median(residuals[1])))
    transform = list(image_transform)
    transform[4] -= offset[0]
    transform[5] -= offset[1]
    return tuple(transform)


def pose_frames_for_source_comparison(source_payload, motion_payload):
    """View motion on the selected source-reference clock without mutating it.

    Playback ``timeSec`` remains the clip's output timeline. Source comparisons
    must instead pair retained observations with the native exposure timestamp
    carried by ``sourceTimeSec``. The returned pose frames are a comparison-only
    view rebased to the same origin used by ``_pose_frames(source=True)``.
    """
    source_payload, mapping_error = _canonical_source_pose_timeline(source_payload, motion_payload)
    if mapping_error or not isinstance(source_payload, dict):
        return []
    frames = motion_payload.get("frames")
    mapping_declared = _source_timeline_mapping_declared(motion_payload)
    if not isinstance(frames, list) or not frames:
        return _pose_frames(motion_payload, source=False)
    source_times = []
    for frame in frames:
        if not isinstance(frame, dict) or frame.get("sourceTimeSec") is None:
            return [] if mapping_declared else _pose_frames(motion_payload, source=False)
        try:
            source_time = float(frame["sourceTimeSec"])
        except (TypeError, ValueError, OverflowError):
            return [] if mapping_declared else _pose_frames(motion_payload, source=False)
        if not math.isfinite(source_time):
            return [] if mapping_declared else _pose_frames(motion_payload, source=False)
        source_times.append(source_time)
    try:
        source_origin = float(source_payload.get("sourceTimeOriginSec", 0.0))
    except (TypeError, ValueError, OverflowError):
        return [] if mapping_declared else _pose_frames(motion_payload, source=False)
    if not math.isfinite(source_origin):
        return [] if mapping_declared else _pose_frames(motion_payload, source=False)
    comparison_payload = {
        **motion_payload,
        "frames": [
            {**frame, "timeSec": source_time - source_origin}
            for frame, source_time in zip(frames, source_times)
        ],
    }
    return _pose_frames(comparison_payload, source=False)


def materialized_camera_placement_transform(source_payload, motion_payload):
    """Carry the correction camera through unchanged root-relative body shape.

    Registration uses retained pre-fit coordinates, never the fitted output
    under review. Shape changes make registration unavailable. A single constant
    origin preserves time-varying root-motion differences in the comparison.
    """
    import numpy as np

    reference = motion_payload.get('sourcePoseCameraReference')
    if reference is None:
        return {'available': True, 'orientation': np.eye(3), 'scale': 1., 'origin': np.zeros(3)}
    def unavailable(reason):
        source_frames = source_payload.get('frames', []) if isinstance(source_payload, dict) else []
        return _unavailable_metrics(source_frame_count=len(source_frames),
                                    motion_frame_count=len(motion_payload.get('frames', [])), reason=reason)
    if not isinstance(reference, dict):
        return unavailable('invalid_source_camera_reference')
    source_payload, canonical_evidence = _canonical_source_pose_pair(source_payload, reference)
    if source_payload is None:
        return unavailable('source_timeline_mapping_or_pose_identity_mismatch')
    if canonical_evidence is not None:
        reference = {**reference, 'sourcePose': canonical_evidence}
    evidence = reference.get('sourcePose', {})
    for field in ('coordinateSpace', 'imageWidth', 'imageHeight'):
        if evidence.get(field) != source_payload.get(field):
            return unavailable('source_camera_evidence_mismatch')
    observed = {f.get('sourceTimeSec'): f for f in evidence.get('frames', [])}
    if any(observed.get(f.get('sourceTimeSec')) != f for f in source_payload.get('frames', [])):
        return unavailable('source_camera_evidence_mismatch')
    # Retained observations use the parent video clock; a selected cycle's
    # playback starts at zero. Align by explicit provenance, also when the
    # caller supplies the whole parent reference. This is idempotent for an
    # already selected reference and never stretches sparse observations.
    if motion_payload.get('frames') and all('sourceTimeSec' in frame for frame in motion_payload['frames']):
        source_payload = source_pose_reference_for_motion(source_payload, motion_payload)
    # The retained pre-fit coordinate reference has playback `timeSec` and a
    # distinct native-media `sourceTimeSec`. Placement pairs must use the same
    # source clock as the materialized motion; using its 30 Hz playback clock
    # can clamp the last reference samples and make an unchanged pose appear
    # unavailable or non-rigid.
    coordinate_frames = _pose_frames(
        reference.get('coordinateReference', {}), source=False, time_field='sourceTimeSec',
    )
    coordinate_by_inference_index = {}
    for frame in reference.get('coordinateReference', {}).get('frames', []):
        if not isinstance(frame, dict) or frame.get('inferenceFrameIndex') is None:
            continue
        try:
            inference_index = int(frame['inferenceFrameIndex'])
        except (TypeError, ValueError, OverflowError):
            continue
        if inference_index < 0 or inference_index != frame['inferenceFrameIndex']:
            continue
        joints = frame.get('joints')
        if isinstance(joints, dict):
            coordinate_by_inference_index[inference_index] = {
                'joints': {str(name): point for name, value in joints.items()
                           if (point := _point(value, dimensions=3)) is not None}
            }
    original_points, placed_points, original_roots, placed_roots = [], [], [], []
    for frame in motion_payload.get('frames', []):
        if frame.get('syntheticLoopBridge'):
            continue
        before = None
        if frame.get('inferenceFrameIndex') is not None:
            try:
                inference_index = int(frame['inferenceFrameIndex'])
            except (TypeError, ValueError, OverflowError):
                inference_index = None
            if inference_index is not None:
                before = coordinate_by_inference_index.get(inference_index)
        if before is None:
            before = _motion_frame_at_time(
                coordinate_frames, float(frame.get('sourceTimeSec', frame.get('timeSec', 0.))))
        placed = frame.get('cameraPlacementReferenceJoints', frame.get('controlledSourceJoints'))
        if before is None or not isinstance(placed, dict):
            return unavailable('source_camera_placement_reference_unavailable')
        root_name = next((n for n in ('pelvis', 'hips') if n in before['joints'] and n in placed), None)
        if root_name is None:
            return unavailable('source_camera_placement_root_unavailable')
        original_root, placed_root = np.asarray(before['joints'][root_name]), np.asarray(placed[root_name])
        original_roots.append(original_root)
        placed_roots.append(placed_root)
        for name in POSE_JOINTS:
            if name in before['joints'] and name in placed:
                original_points.append(np.asarray(before['joints'][name])-original_root)
                placed_points.append(np.asarray(placed[name])-placed_root)
    if len(original_points) < 6:
        return unavailable('source_camera_placement_reference_unavailable')
    return _rigid_camera_placement(original_points, placed_points, original_roots,
                                   placed_roots, unavailable)


def materialized_camera_pose_fidelity_metrics(source_payload, motion_payload):
    """Evaluate placed motion with the same retained camera used by fitting."""
    import numpy as np
    reference = motion_payload.get('sourcePoseCameraReference')
    if reference is None:
        return registered_camera_pose_fidelity_metrics(source_payload, motion_payload)
    placement = materialized_camera_placement_transform(source_payload, motion_payload)
    if not placement.get('available'):
        return placement
    orientation, scale, origin = (placement[key] for key in ('orientation', 'scale', 'origin'))
    if motion_payload.get('frames') and all('sourceTimeSec' in f for f in motion_payload['frames']):
        source_payload = source_pose_reference_for_motion(source_payload, motion_payload)
    restored = {**motion_payload, 'frames': [{**f, 'joints': {
        n: ((np.asarray(p)-origin) @ orientation.T/scale).tolist()
        for n, p in f['joints'].items()
    }} for f in motion_payload.get('frames', [])]}
    camera = reference.get('camera')
    if not isinstance(camera, dict):
        return _unavailable_metrics(source_frame_count=len(source_payload.get('frames', [])),
                                    motion_frame_count=len(motion_payload.get('frames', [])),
                                    reason='invalid_source_camera_reference')
    metrics = registered_camera_pose_fidelity_metrics(source_payload, restored, camera_reference=camera)
    return {**metrics, 'cameraAuthority': 'retained_source_correction_camera',
            'cameraPlacementMaximumError': placement['maximumError'],
            'cameraPlacementBasis': 'root_relative_shape_and_one_constant_origin',
            'cameraReferenceRootTranslationRange': placement['rootTranslationRange']}


def source_to_motion_pose_fidelity_metrics(
    source_payload: dict[str, Any],
    motion_payload: dict[str, Any],
) -> dict[str, Any]:
    """Compare source 2D pose with raw RECONSTRUCTION without assuming camera scale or yaw.

    A similarity fit uses only the torso and proximal lower body. All limbs are
    then evaluated outside that fit, so a wrong support posture or asymmetric
    arm reconstruction cannot optimize its own error away. Camera-horizontal
    directions spanning the world XZ plane and a mirrored source view are
    evaluated, but one projection is selected for the entire clip. This is
    required for three-quarter sources: treating them as pure X or pure Z
    injects visible sagittal motion into the model's lateral axis.
    """
    source_payload, mapping_error = _canonical_source_pose_timeline(source_payload, motion_payload)
    if mapping_error or not isinstance(source_payload, dict):
        return _unavailable_metrics(
            source_frame_count=len((source_payload or {}).get("frames", [])),
            motion_frame_count=len((motion_payload or {}).get("frames", [])),
            reason=mapping_error or "source_pose_invalid",
        )
    source_frames = _pose_frames(source_payload, source=True)
    motion_frames = pose_frames_for_source_comparison(source_payload, motion_payload)
    if len(source_frames) < 5 or len(motion_frames) < 5:
        return _unavailable_metrics(
            source_frame_count=len(source_frames),
            motion_frame_count=len(motion_frames),
            reason="insufficient_pose_frames",
        )

    mode_metrics: list[dict[str, Any]] = []
    coarse_angles = [
        float(value)
        for value in range(0, 180, round(PROJECTION_COARSE_ANGLE_STEP_DEGREES))
    ]
    for mirror in (False, True):
        for swap_bilateral in (False, True):
            branch_metrics = [
                _projection_metrics_for_angle(
                    source_frames,
                    motion_frames,
                    angle_degrees=angle_degrees,
                    mirror=mirror,
                    swap_bilateral=swap_bilateral,
                )
                for angle_degrees in coarse_angles
            ]
            mode_metrics.extend(branch_metrics)
            usable_branch = [
                metrics
                for metrics in branch_metrics
                if metrics.get("comparableFrameCount", 0) >= 5
            ]
            if not usable_branch:
                continue
            branch_best = min(usable_branch, key=_projection_selection_key)
            best_angle = float(branch_best["projectionHorizontalAngleDegrees"])
            search_radius = PROJECTION_COARSE_ANGLE_STEP_DEGREES
            for refinement_step in PROJECTION_REFINEMENT_STEPS_DEGREES:
                offsets = range(
                    -round(search_radius / refinement_step),
                    round(search_radius / refinement_step) + 1,
                )
                refinements = [
                    _projection_metrics_for_angle(
                        source_frames,
                        motion_frames,
                        angle_degrees=(best_angle + offset * refinement_step) % 180.0,
                        mirror=mirror,
                        swap_bilateral=swap_bilateral,
                    )
                    for offset in offsets
                ]
                mode_metrics.extend(refinements)
                usable_refinements = [
                    metrics
                    for metrics in refinements
                    if metrics.get("comparableFrameCount", 0) >= 5
                ]
                if usable_refinements:
                    branch_best = min(usable_refinements, key=_projection_selection_key)
                    best_angle = float(branch_best["projectionHorizontalAngleDegrees"])
                search_radius = refinement_step
    usable = [metrics for metrics in mode_metrics if metrics.get("comparableFrameCount", 0) >= 5]
    if not usable:
        return _unavailable_metrics(
            source_frame_count=len(source_frames),
            motion_frame_count=len(motion_frames),
            reason="pose_alignment_unavailable",
        )
    selected = min(
        usable,
        key=_projection_selection_key,
    )
    return {
        **selected,
        "available": True,
        "sourceFrameCount": len(source_frames),
        "motionFrameCount": len(motion_frames),
        "evaluatedProjectionCount": len(mode_metrics),
    }


def source_to_motion_pose_fidelity_metrics_for_projection(
    source_payload: dict[str, Any],
    motion_payload: dict[str, Any],
    *,
    projection_reference: dict[str, Any],
) -> dict[str, Any]:
    """Evaluate a motion with an already selected camera projection branch.

    Refinement transactions compare two versions of the same reconstructed
    clip.  Re-selecting yaw, mirroring, or bilateral assignment independently
    for each version changes the measuring coordinate system and can reject an
    improvement for an apparent error created only by that branch change.
    """
    source_frames = _pose_frames(source_payload, source=True)
    motion_frames = pose_frames_for_source_comparison(source_payload, motion_payload)
    horizontal_vector = projection_reference.get("projectionHorizontalVector")
    if (
        len(source_frames) < 5
        or len(motion_frames) < 5
        or not isinstance(horizontal_vector, (list, tuple))
        or len(horizontal_vector) < 2
    ):
        return _unavailable_metrics(
            source_frame_count=len(source_frames),
            motion_frame_count=len(motion_frames),
            reason="fixed_projection_reference_unavailable",
        )
    selected = _projection_metrics(
        source_frames,
        motion_frames,
        horizontal_vector=(float(horizontal_vector[0]), float(horizontal_vector[1])),
        mirror=projection_reference.get("mirrored") is True,
        swap_bilateral=projection_reference.get("bilateralAssignment") == "swapped",
    )
    if selected.get("comparableFrameCount", 0) < 5:
        return _unavailable_metrics(
            source_frame_count=len(source_frames),
            motion_frame_count=len(motion_frames),
            reason="fixed_projection_alignment_unavailable",
        )
    return {
        **selected,
        "available": True,
        "sourceFrameCount": len(source_frames),
        "motionFrameCount": len(motion_frames),
        "evaluatedProjectionCount": 1,
        "projectionSelection": "fixed_reference",
    }


def _projection_metrics_for_angle(
    source_frames: list[dict[str, Any]],
    motion_frames: list[dict[str, Any]],
    *,
    angle_degrees: float,
    mirror: bool,
    swap_bilateral: bool,
) -> dict[str, Any]:
    angle_radians = math.radians(angle_degrees)
    return _projection_metrics(
        source_frames,
        motion_frames,
        horizontal_vector=(math.cos(angle_radians), math.sin(angle_radians)),
        mirror=mirror,
        swap_bilateral=swap_bilateral,
    )


def _projection_selection_key(metrics: dict[str, Any]) -> tuple[float, float]:
    return (
        _number_or_inf(metrics.get("medianJointErrorBodyRatio")),
        _number_or_inf(metrics.get("p90JointErrorBodyRatio")),
    )


def _projection_metrics(
    source_frames: list[dict[str, Any]],
    motion_frames: list[dict[str, Any]],
    *,
    horizontal_vector: tuple[float, float],
    mirror: bool,
    swap_bilateral: bool,
    image_transform: tuple[float, ...] | None = None,
) -> dict[str, Any]:
    joint_errors: dict[str, list[float]] = {name: [] for name in POSE_JOINTS}
    angle_errors: dict[str, list[float]] = {name: [] for name in ANGLE_CHAINS}
    angle_samples: dict[str, list[tuple[float, float]]] = {name: [] for name in ANGLE_CHAINS}
    output_unobservable = {name: 0 for name in ANGLE_CHAINS}
    comparable_frames = 0
    expected_observations = len(source_frames) * len(POSE_JOINTS)
    observed = 0

    transform = image_transform if image_transform is not None else _global_similarity_transform(
        source_frames,
        motion_frames,
        horizontal_vector=horizontal_vector,
        mirror=mirror,
        swap_bilateral=swap_bilateral,
    )
    if transform is None:
        return {
            "projectionHorizontalAxis": _projection_axis_label(horizontal_vector),
            "projectionHorizontalVector": list(horizontal_vector),
            "projectionHorizontalAngleDegrees": math.degrees(
                math.atan2(horizontal_vector[1], horizontal_vector[0])
            ),
            "mirrored": mirror,
            "bilateralAssignment": "swapped" if swap_bilateral else "identity",
            "comparableFrameCount": 0,
            "comparableFrameRatio": 0.0,
            "jointObservationCoverage": 0.0,
            "medianJointErrorBodyRatio": None,
            "p90JointErrorBodyRatio": None,
            "medianLowerJointErrorBodyRatio": None,
            "p90JointAngleErrorDegrees": None,
            "perJointMedianErrorBodyRatio": {},
            "perAngleMedianErrorDegrees": {},
            "angleComparisonSpace": "camera_frame_3d_lifted_source",
        }

    for source_frame in source_frames:
        motion_frame = _motion_frame_at_time(motion_frames, source_frame["time"])
        if motion_frame is None:
            continue
        source_joints = source_frame["joints"]
        motion_joints = motion_frame["joints"]
        fit_names = [
            name
            for name in ALIGNMENT_JOINTS
            if name in source_joints
            and _bilateral_name(name, swap=swap_bilateral) in motion_joints
        ]
        if len(fit_names) < 3:
            continue
        body_span = _body_span(source_joints.values())
        if body_span <= 1e-9:
            continue
        comparable_frames += 1
        projected: dict[str, tuple[float, float]] = {}
        camera_motion: dict[str, tuple[float, float, float]] = {}
        for name, point in motion_joints.items():
            mapped = _bilateral_name(name, swap=swap_bilateral)
            camera_point = _motion_point_in_camera_frame(
                point,
                horizontal_vector=horizontal_vector,
                mirror=mirror,
            )
            if camera_point is None:
                continue
            camera_motion[mapped] = camera_point
            projected[mapped] = _apply_similarity(
                (camera_point[0], -camera_point[1]),
                transform,
            )
        for name in POSE_JOINTS:
            source_point = source_joints.get(name)
            motion_point = projected.get(name)
            if source_point is None or motion_point is None:
                continue
            observed += 1
            joint_errors[name].append(math.dist(source_point, motion_point) / body_span)
        for name, chain in ANGLE_CHAINS.items():
            if any(joint not in source_joints or joint not in camera_motion for joint in chain):
                continue
            confidence = source_frame.get("jointConfidence", {})
            if not all(confidence.get(joint, 1.0) >= 0.35 for joint in chain):
                continue
            if not all(
                math.dist(source_joints[a], source_joints[b]) > body_span * 0.07
                for a, b in zip(chain, chain[1:])
            ):
                continue
            # Same-space angles: lift each 2D source landmark into the registered
            # camera frame using that joint's motion depth, then compare 3D chain
            # angles. Avoids mixing image-plane angles with projected-3D angles.
            lifted: dict[str, tuple[float, float, float]] = {}
            well_conditioned = True
            for joint in chain:
                lifted_point = _lift_source_joint_to_camera_frame(
                    source_joints[joint],
                    camera_motion[joint],
                    transform=transform,
                )
                if lifted_point is None:
                    well_conditioned = False
                    break
                lifted[joint] = lifted_point
            if not well_conditioned:
                output_unobservable[name] += 1
                continue
            body_span_3d = _body_span_3d(camera_motion.values())
            if body_span_3d <= 1e-9:
                output_unobservable[name] += 1
                continue
            if not all(
                math.dist(lifted[a], lifted[b]) > body_span_3d * 0.07
                and math.dist(camera_motion[a], camera_motion[b]) > body_span_3d * 0.07
                for a, b in zip(chain, chain[1:])
            ):
                output_unobservable[name] += 1
                continue
            source_angle = _angle_degrees_3d(*(lifted[joint] for joint in chain))
            motion_angle = _angle_degrees_3d(*(camera_motion[joint] for joint in chain))
            if source_angle is None or motion_angle is None:
                output_unobservable[name] += 1
                continue
            angle_samples[name].append((source_angle, motion_angle))
            angle_errors[name].append(abs(source_angle - motion_angle))

    all_joint_errors = [value for values in joint_errors.values() for value in values]
    lower_errors = [value for name in LOWER_BODY_JOINTS for value in joint_errors[name]]
    all_angle_errors = [value for values in angle_errors.values() for value in values]
    return {
        "projectionHorizontalAxis": _projection_axis_label(horizontal_vector),
        "projectionHorizontalVector": list(horizontal_vector),
        "projectionHorizontalAngleDegrees": math.degrees(
            math.atan2(horizontal_vector[1], horizontal_vector[0])
        ),
        "mirrored": mirror,
        "bilateralAssignment": "swapped" if swap_bilateral else "identity",
        "comparableFrameCount": comparable_frames,
        "comparableFrameRatio": comparable_frames / len(source_frames) if source_frames else 0.0,
        "jointObservationCoverage": observed / expected_observations if expected_observations else 0.0,
        "medianJointErrorBodyRatio": _median(all_joint_errors),
        "p90JointErrorBodyRatio": _percentile(all_joint_errors, 0.90),
        "medianLowerJointErrorBodyRatio": _median(lower_errors),
        "p90JointAngleErrorDegrees": _percentile(all_angle_errors, 0.90),
        "perJointMedianErrorBodyRatio": {
            name: _median(values) for name, values in joint_errors.items()
        },
        "perAngleMedianErrorDegrees": {
            name: _median(values) for name, values in angle_errors.items()
        },
        "perAngleEndpointMetrics": {
            name: {
                **_endpoint_angle_metrics(values),
                "conditionedSampleCount": len(values),
                "outputForeshortenedSampleCount": output_unobservable[name],
                "comparisonUnresolved": len(values) < 6
                and len(values) + output_unobservable[name] >= 6,
            }
            for name, values in angle_samples.items()
        },
        "angleComparisonSpace": "camera_frame_3d_lifted_source",
    }


def _endpoint_angle_metrics(samples: list[tuple[float, float]]) -> dict[str, Any]:
    """Check each visible limb at its own extrema, without a bilateral average."""
    if len(samples) < 6:
        return {"available": False, "mismatch": False}
    angles = [sample[0] for sample in samples]
    extrema = (min(angles), max(angles))
    errors = []
    for extreme in extrema:
        phase = [abs(source - output) for source, output in samples if abs(source - extreme) <= 8]
        if len(phase) >= 3:
            errors.append(statistics.median(phase))
    return {"available": bool(errors), "maxEndpointMedianErrorDegrees": max(errors, default=0),
            "mismatch": any(error > 30 for error in errors)}


def _unavailable_metrics(
    *,
    source_frame_count: int,
    motion_frame_count: int,
    reason: str,
) -> dict[str, Any]:
    return {
        "available": False,
        "reason": reason,
        "sourceFrameCount": source_frame_count,
        "motionFrameCount": motion_frame_count,
        "comparableFrameCount": 0,
        "comparableFrameRatio": 0.0,
    }
