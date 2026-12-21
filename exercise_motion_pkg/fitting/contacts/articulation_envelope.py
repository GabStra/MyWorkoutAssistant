"""Preserve the measured three-dimensional hinge envelope and supported bend branch."""
from __future__ import annotations

from dataclasses import replace
import math

from ...contracts.articulation_limits import SOURCE_ARTICULATION_ENVELOPE_TOLERANCE_DEGREES
from ...models import MotionClip, Point3
from ..anatomy.body_frame import (
    _add, _body_local_frame, _cross, _dot, _length, _local_hinge_bend,
    _normalize, _rotate_vector_about_axis, _scale, _source_branch_is_temporally_supported,
    _subtract, _transport_hinge_bend,
)


SOURCE_PRESERVED_ARTICULATION_CHAINS = (
    (
        "left_elbow", "left_shoulder", "left_elbow", "left_wrist",
        ("left_wrist", "left_hand"),
    ),
    (
        "right_elbow", "right_shoulder", "right_elbow", "right_wrist",
        ("right_wrist", "right_hand"),
    ),
    (
        "left_knee", "left_hip", "left_knee", "left_ankle",
        ("left_ankle", "left_foot"),
    ),
    (
        "right_knee", "right_hip", "right_knee", "right_ankle",
        ("right_ankle", "right_foot"),
    ),
)


def _point_angle_degrees_3d(
    first: Point3,
    middle: Point3,
    last: Point3,
) -> float | None:
    left = _subtract(first, middle)
    right = _subtract(last, middle)
    denominator = _length(left) * _length(right)
    if denominator <= 1e-9:
        return None
    cosine = max(-1.0, min(1.0, _dot(left, right) / denominator))
    return math.degrees(math.acos(cosine))


def _rotate_hinge_descendants(joints, *, parent, hinge, child, descendants, target_child):
    """Move a hinge's child by rotating its complete distal chain rigidly."""
    origin = joints[hinge]
    before = _normalize(_subtract(joints[child], origin))
    after = _normalize(_subtract(target_child, origin))
    if before is None or after is None:
        return
    cross = _cross(before, after)
    sine = _length(cross)
    cosine = max(-1., min(1., _dot(before, after)))
    if sine > 1e-9:
        axis = _scale(cross, 1 / sine)
    elif cosine < 0:
        proximal = _subtract(joints[parent], origin)
        axis = _normalize(_subtract(proximal, _scale(before, _dot(proximal, before))))
        if axis is None:
            basis = min(((1., 0., 0.), (0., 1., 0.), (0., 0., 1.)), key=lambda v: abs(_dot(v, before)))
            axis = _normalize(_cross(before, basis))
    else:
        return
    angle = math.atan2(sine, cosine)
    for name in descendants:
        if name in joints:
            joints[name] = _add(origin, _rotate_vector_about_axis(
                _subtract(joints[name], origin), axis=axis, angle_radians=angle))
    joints[child] = target_child


def constrain_to_source_articulation_envelope(
    source: MotionClip,
    proposed: MotionClip,
    *,
    phase_tolerance_degrees: float | None = None,
) -> tuple[MotionClip, dict[str, object]]:
    """Keep cleanup from inventing articulation absent from the 3D source.

    Monocular 2D evidence can improve where a limb appears in the camera plane,
    but it cannot resolve the hidden-depth branch reliably.  Preserve the 3D
    reconstruction's observed hinge envelope and constrain only proposals that
    leave it; the remaining correction is retained.
    """
    from ...contact_constraints import ANGLE_NUMERICAL_TOLERANCE_RADIANS

    numerical_tolerance_degrees = math.degrees(ANGLE_NUMERICAL_TOLERANCE_RADIANS)
    constrained_frames = [
        frame.with_joints(dict(frame.joints))
        for frame in proposed.frames
    ]
    constrained_samples = 0
    prevented_branch_flips = 0
    ignored_unstable_source_branches = 0
    maximum_excess_degrees = 0.0
    constrained_joints: set[str] = set()
    envelopes: dict[str, dict[str, float]] = {}
    for name, parent, hinge, child, descendants in SOURCE_PRESERVED_ARTICULATION_CHAINS:
        source_angles = [
            angle
            for frame in source.frames
            if all(joint_name in frame.joints for joint_name in (parent, hinge, child))
            for angle in (
                _point_angle_degrees_3d(
                    frame.joints[parent], frame.joints[hinge], frame.joints[child]
                ),
            )
            if angle is not None
        ]
        if not source_angles:
            continue
        minimum = min(source_angles) - SOURCE_ARTICULATION_ENVELOPE_TOLERANCE_DEGREES
        maximum = max(source_angles) + SOURCE_ARTICULATION_ENVELOPE_TOLERANCE_DEGREES
        envelopes[name] = {"minimumDegrees": minimum, "maximumDegrees": maximum}
        source_bend_track = [_local_hinge_bend(frame, parent, hinge, child) for frame in source.frames]
        for frame_index, (source_frame, frame) in enumerate(zip(source.frames, constrained_frames)):
            joints = frame.joints
            if any(
                joint_name not in joints or joint_name not in source_frame.joints
                for joint_name in (parent, hinge, child)
            ):
                continue
            source_body_frame = _body_local_frame(source_frame)
            # One shared torso basis for both poses. Projecting the source and
            # proposed bend into their own torso frames (and then transporting
            # only by the minimal parent rotation) leaks the rotation between
            # the two torso bases into the branch sign: a baseline that differs
            # from its source by a torso-basis rotation while the limb geometry
            # is unchanged could read as a spurious IK branch flip. A single
            # common basis is exactly equivalent to transporting in world space
            # (conjugating the minimal parent rotation preserves its minimality)
            # while keeping the comparison torso-relative.
            if source_body_frame is not None:
                source_parent = _normalize(
                    _subtract(source_frame.joints[parent], source_frame.joints[hinge])
                )
                source_child = _normalize(
                    _subtract(source_frame.joints[child], source_frame.joints[hinge])
                )
                proposed_parent = _normalize(_subtract(joints[parent], joints[hinge]))
                proposed_child = _normalize(_subtract(joints[child], joints[hinge]))
                if all(
                    direction is not None
                    for direction in (
                        source_parent,
                        source_child,
                        proposed_parent,
                        proposed_child,
                    )
                ):
                    source_bend = _normalize(
                        _subtract(
                            source_child,
                            _scale(source_parent, _dot(source_child, source_parent)),
                        )
                    )
                    proposed_bend = _normalize(
                        _subtract(
                            proposed_child,
                            _scale(proposed_parent, _dot(proposed_child, proposed_parent)),
                        )
                    )
                    branch_supported = _source_branch_is_temporally_supported(
                        source_bend_track, frame_index, max(1, round(source.fps * .10)))
                    if not branch_supported:
                        ignored_unstable_source_branches += 1
                    # Near extension, tiny positional errors can reverse the
                    # normalized bend vector. It cannot establish an IK branch.
                    # Angle-envelope checks below still apply in these poses.
                    minimum_branch_bend = math.sin(math.radians(15.0))
                    source_branch_reliable = _length(_cross(source_parent, source_child)) > minimum_branch_bend
                    proposed_branch_reliable = _length(_cross(proposed_parent, proposed_child)) > minimum_branch_bend
                    if (source_bend is not None and proposed_bend is not None and branch_supported
                            and source_branch_reliable and proposed_branch_reliable):
                        source_local_bend = (
                            _dot(source_bend, source_body_frame.right),
                            _dot(source_bend, source_body_frame.up),
                            _dot(source_bend, source_body_frame.forward),
                        )
                        proposed_local_bend = (
                            _dot(proposed_bend, source_body_frame.right),
                            _dot(proposed_bend, source_body_frame.up),
                            _dot(proposed_bend, source_body_frame.forward),
                        )
                        source_local_bend = _transport_hinge_bend(
                            source_local_bend,
                            tuple(_dot(source_parent, axis) for axis in
                                  (source_body_frame.right, source_body_frame.up, source_body_frame.forward)),
                            tuple(_dot(proposed_parent, axis) for axis in
                                  (source_body_frame.right, source_body_frame.up, source_body_frame.forward)),
                        )
                        # Crossing the opposite hemisphere is a discrete IK
                        # branch change, not ordinary articulation. Preserve
                        # the reconstructed branch instead of allowing a
                        # post-process solver to turn a knee or elbow backward.
                        if _dot(source_local_bend, proposed_local_bend) < 0.0:
                            child_length = _length(_subtract(joints[child], joints[hinge]))
                            reference_bend = _normalize(
                                _add(
                                    _add(
                                        _scale(source_body_frame.right, source_local_bend[0]),
                                        _scale(source_body_frame.up, source_local_bend[1]),
                                    ),
                                    _scale(source_body_frame.forward, source_local_bend[2]),
                                )
                            )
                            # Restore the hinge branch about the CURRENT
                            # parent axis. Copying the source's absolute child
                            # direction changes flexion when the parent moved,
                            # and can turn a bent knee into a straight leg.
                            restored_bend = (
                                _normalize(_subtract(reference_bend, _scale(proposed_parent,
                                    _dot(reference_bend, proposed_parent))))
                                if reference_bend is not None else None
                            )
                            cosine = max(-1., min(1., _dot(proposed_parent, proposed_child)))
                            restored_direction = (
                                _add(_scale(proposed_parent, cosine),
                                     _scale(restored_bend, math.sqrt(max(0., 1 - cosine * cosine))))
                                if restored_bend is not None else None
                            )
                            if restored_direction is not None and child_length > 1e-8:
                                restored_child = _add(
                                    joints[hinge],
                                    _scale(restored_direction, child_length),
                                )
                                _rotate_hinge_descendants(joints, parent=parent, hinge=hinge, child=child,
                                                          descendants=descendants, target_child=restored_child)
                                prevented_branch_flips += 1
                                constrained_samples += 1
                                constrained_joints.add(name)
            angle = _point_angle_degrees_3d(
                joints[parent], joints[hinge], joints[child]
            )
            frame_minimum, frame_maximum = minimum, maximum
            if phase_tolerance_degrees is not None:
                source_angle = _point_angle_degrees_3d(
                    source_frame.joints[parent], source_frame.joints[hinge], source_frame.joints[child]
                )
                if source_angle is not None:
                    frame_minimum = max(minimum, source_angle - phase_tolerance_degrees)
                    frame_maximum = min(maximum, source_angle + phase_tolerance_degrees)
            if (
                angle is None
                or frame_minimum - numerical_tolerance_degrees <= angle <= frame_maximum + numerical_tolerance_degrees
            ):
                continue
            target_angle = min(max(angle, frame_minimum), frame_maximum)
            target_child = _child_point_for_target_hinge_angle(
                parent=joints[parent],
                hinge=joints[hinge],
                child=joints[child],
                target_angle_degrees=target_angle,
            )
            if target_child is None:
                continue
            _rotate_hinge_descendants(joints, parent=parent, hinge=hinge, child=child,
                                      descendants=descendants, target_child=target_child)
            constrained_samples += 1
            constrained_joints.add(name)
            maximum_excess_degrees = max(maximum_excess_degrees, abs(angle - target_angle))
    return replace(proposed, frames=constrained_frames), {
        "applied": constrained_samples > 0,
        "strategy": "source_3d_articulation_envelope_constraint",
        "constrainedSampleCount": constrained_samples,
        "preventedHingeBranchFlipCount": prevented_branch_flips,
        "ignoredUnstableSourceBranchCount": ignored_unstable_source_branches,
        "constrainedJoints": sorted(constrained_joints),
        "maximumPreventedExcessDegrees": maximum_excess_degrees,
        "toleranceDegrees": SOURCE_ARTICULATION_ENVELOPE_TOLERANCE_DEGREES,
        "sourceEnvelopes": envelopes,
        "phaseToleranceDegrees": phase_tolerance_degrees,
        "numericalToleranceDegrees": numerical_tolerance_degrees,
    }


def _child_point_for_target_hinge_angle(
    *,
    parent: Point3,
    hinge: Point3,
    child: Point3,
    target_angle_degrees: float,
) -> Point3 | None:
    parent_vector = _subtract(parent, hinge)
    child_vector = _subtract(child, hinge)
    parent_direction = _normalize(parent_vector)
    child_direction = _normalize(child_vector)
    child_length = _length(child_vector)
    if parent_direction is None or child_direction is None or child_length <= 1e-8:
        return None
    current_cosine = max(-1.0, min(1.0, _dot(parent_direction, child_direction)))
    current_angle = math.acos(current_cosine)
    target_angle = math.radians(max(0.0, min(180.0, target_angle_degrees)))
    axis = _normalize(_cross(child_direction, parent_direction))
    if axis is None:
        axis = _normalize(_cross(child_direction, (0.0, 1.0, 0.0)))
    if axis is None:
        axis = _normalize(_cross(child_direction, (1.0, 0.0, 0.0)))
    if axis is None:
        return None
    delta = current_angle - target_angle
    candidates = [
        _rotate_vector_about_axis(child_vector, axis=axis, angle_radians=delta),
        _rotate_vector_about_axis(child_vector, axis=axis, angle_radians=-delta),
    ]
    best = min(
        candidates,
        key=lambda vector: abs(
            math.acos(max(-1.0, min(1.0, _dot(parent_direction, _normalize(vector) or child_direction))))
            - target_angle
        ),
    )
    return _add(hinge, _scale(_normalize(best) or child_direction, child_length))
