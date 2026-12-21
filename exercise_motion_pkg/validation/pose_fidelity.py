"""Observation vetoes, exact preview evidence and historical camera exports."""
from __future__ import annotations

import copy

from exercise_motion_pkg.contracts.source_pose_digest import (
    _SOURCE_PHASE_ASSOCIATION_AUTHORITY,
    _SOURCE_PHASE_ASSOCIATION_KEY,
    _SourcePhaseAssociationAuthority,
    _canonical_source_pose_sha256,
    _payload_digest,
)
from exercise_motion_pkg.contracts.pose_timeline import (
    _canonical_source_pose_timeline,
    source_timeline_mapping_identity,
    _source_timeline_mapping_declared,
    _canonical_source_pose_pair,
    source_pose_reference_for_motion,
    source_comparison_time,
)
from exercise_motion_pkg.fitting.anatomy.projection_geometry import (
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
from exercise_motion_pkg.fitting.anatomy.pose_projection import (
    PROJECTION_COARSE_ANGLE_STEP_DEGREES,
    PROJECTION_REFINEMENT_STEPS_DEGREES,
    _CAMERA_FIDELITY_CACHE,
    _CAMERA_FIDELITY_CACHE_LIMIT,
    _CAMERA_FIDELITY_CACHE_LOCK,
    registered_camera_pose_fidelity_metrics,
    _registered_camera_pose_fidelity_metrics_uncached,
    _registered_projection_metrics,
    _recenter_constant_image_offset,
    pose_frames_for_source_comparison,
    materialized_camera_placement_transform,
    materialized_camera_pose_fidelity_metrics,
    source_to_motion_pose_fidelity_metrics,
    source_to_motion_pose_fidelity_metrics_for_projection,
    _projection_metrics_for_angle,
    _projection_selection_key,
    _projection_metrics,
    _endpoint_angle_metrics,
    _unavailable_metrics,
)


def apply_source_observation_vetoes(source_payload, *, source_video_sha256, vetoes):
    """Preserve raw points while marking independently reviewed mismatches unknown.

    _pose_frames already applies confidence to calibration and source fidelity;
    a veto supplies no replacement measurement and never edits retained caches.
    """
    if source_payload.get('sourceVideoSha256') != source_video_sha256:
        raise ValueError('Observation review belongs to different source bytes')
    result = copy.deepcopy(source_payload)
    records = []
    for veto in vetoes:
        index = veto.get('sourcePoseSampleIndex')
        if (veto.get('sourceVideoSha256') != source_video_sha256
                or not isinstance(index, int) or not 0 <= index < len(result.get('frames', []))
                or not veto.get('reviewAuthority')):
            raise ValueError('Source observation veto lacks exact reviewed identity')
        frame = result['frames'][index]
        joint = veto.get('jointName')
        if (joint not in frame.get('joints', {}) or
                abs(float(frame.get('sourceTimeSec'))-float(veto.get('sourceTimeSec'))) > 1e-9):
            raise ValueError('Source observation veto does not match its sampled exposure')
        confidence = frame.setdefault('jointConfidence', {})
        records.append({**veto, 'originalPoint': copy.deepcopy(frame['joints'][joint]),
                        'originalConfidence': confidence.get(joint)})
        confidence[joint] = 0.
    if records:
        audit = result.setdefault('sourcePoseEvidenceAudit', {})
        audit['observationParentPayloadSha256'] = _canonical_source_pose_sha256(source_payload)
        audit['observationVetoes'] = records
    return result


def exact_preview_frame_placement(input_frames, placed_frames, joint_names):
    """Verify a rigid pre-IK preview point map without interpolating exposures.

    Inputs must come from the preview producer and its exact bake, not from
    reconstructions or repaired candidate joints. Unlike the fidelity camera,
    a transported seed must include the actual translation of each exposure.
    """
    import numpy as np

    keys = ('sourceFrameIndex', 'inferenceFrameIndex', 'sourceTimeSec')
    if not input_frames or len(input_frames) != len(placed_frames) or len(joint_names) < 4:
        raise ValueError('incomplete preview placement evidence')

    def clock(frames):
        result = [tuple(row[k] for k in keys) for row in frames]
        if (any(type(a) is not int or type(b) is not int or min(a, b) < 0
                or type(t) not in (int, float) or not np.isfinite(t)
                for a, b, t in result)
                or any(not all(a < b for a, b in zip(left, right))
                       for left, right in zip(result, result[1:]))
                or any(row.get('syntheticLoopBridge') for row in frames)):
            raise ValueError('invalid preview exposure clock')
        return result

    def points(frames, field):
        array = np.asarray([[row[field][name] for name in joint_names] for row in frames],
                           dtype=float)
        if array.shape != (len(frames), len(joint_names), 3) or not np.isfinite(array).all():
            raise ValueError('invalid preview placement points')
        return array

    try:
        if clock(input_frames) != clock(placed_frames):
            raise ValueError('preview exposure clocks differ')
        source = points(input_frames, 'joints')
        placed = points(placed_frames, 'cameraPlacementReferenceJoints')
    except (KeyError, TypeError) as error:
        raise ValueError('incomplete preview placement evidence') from error
    x = (source - source[:, :1]).reshape(-1, 3)
    y = (placed - placed[:, :1]).reshape(-1, 3)
    if np.linalg.matrix_rank(x, tol=1e-8) != 3:
        raise ValueError('preview placement basis is degenerate')
    result = _rigid_camera_placement(x, y, source[:, 0], placed[:, 0],
                                     lambda reason: {'available': False, 'reason': reason})
    if not result['available']:
        raise ValueError(result['reason'])
    rotation, scale = result['orientation'], result['scale']
    if not np.isclose(scale, 1., rtol=0., atol=1e-8):
        raise ValueError('preview placement changed metric scale')
    translation = placed[:, 0] - source[:, 0] @ rotation
    if not np.allclose(source @ rotation + translation[:, None], placed, rtol=0., atol=1e-8):
        raise ValueError('preview placement is not a shared rigid transform')
    return rotation, translation


def exact_preview_placement_for_payload(motion_payload):
    """Resolve the exact pre-IK point map for a native preview interval.

    Unlike the fidelity-camera fit, this cannot fall back to time interpolation,
    a fitted joint map, or a single clip-wide origin.
    """
    frames = motion_payload.get('frames') or []
    reference = motion_payload.get('sourcePoseCameraReference') or {}
    source_frames = (reference.get('coordinateReference') or {}).get('frames') or []
    by_id = {}
    for frame in source_frames:
        identity = frame.get('inferenceFrameIndex')
        if type(identity) is not int or identity in by_id:
            raise ValueError('invalid preview reference exposure identity')
        by_id[identity] = frame
    try:
        selected = [by_id[frame['inferenceFrameIndex']] for frame in frames]
    except KeyError as error:
        raise ValueError('missing exact preview reference exposure') from error
    return exact_preview_frame_placement(selected, frames, motion_payload.get('jointNames') or [])
