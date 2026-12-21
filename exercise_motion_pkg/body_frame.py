"""Body-local frames, hinge transport and endpoint geometry."""
from __future__ import annotations

import math
from exercise_motion_pkg.models import MotionFrame, Point3


def _transport_hinge_bend(bend, source_parent, proposed_parent):
    """Compare bend direction after transporting it with the parent bone."""
    cross = _cross(source_parent, proposed_parent)
    sine = _length(cross)
    cosine = max(-1., min(1., _dot(source_parent, proposed_parent)))
    if sine > 1e-9:
        return _rotate_vector_about_axis(bend, axis=_scale(cross, 1 / sine),
                                         angle_radians=math.atan2(sine, cosine))
    # For an antipodal parent, the known bend is a valid rotation axis and
    # stays unchanged. A parallel parent likewise needs no transport.
    return bend


def _local_hinge_bend(frame, parent, hinge, child, *, body=None):
    """Body-local hinge parent/bend; ``body`` shares one torso frame across poses."""
    body = _body_local_frame(frame) if body is None else body
    if body is None or any(name not in frame.joints for name in (parent, hinge, child)):
        return None
    parent_axis = _normalize(_subtract(frame.joints[parent], frame.joints[hinge]))
    child_axis = _normalize(_subtract(frame.joints[child], frame.joints[hinge]))
    if parent_axis is None or child_axis is None:
        return None
    bend = _normalize(_subtract(child_axis, _scale(parent_axis, _dot(child_axis, parent_axis))))
    if bend is None:
        return None
    axes = (body.right, body.up, body.forward)
    return tuple(_dot(parent_axis, axis) for axis in axes), tuple(_dot(bend, axis) for axis in axes)


def _source_branch_is_temporally_supported(track, index, radius):
    if index < radius or index + radius >= len(track):
        return True
    current, left, right = track[index], track[index - radius], track[index + radius]
    if current is None or left is None or right is None:
        return True
    parent, bend = current
    left_bend = _transport_hinge_bend(left[1], left[0], parent)
    right_bend = _transport_hinge_bend(right[1], right[0], parent)
    # Only discount an isolated source branch when the observations on both
    # sides agree and the current branch is in their opposite hemisphere.
    # Compare after parent transport so a real leg swing is not a branch flip.
    return not (_dot(left_bend, right_bend) > 0 and _dot(bend, _add(left_bend, right_bend)) < 0)


def _fixed_endpoint_bend(
    root: Point3, end: Point3, preferred_mid: Point3, *, upper: float, lower: float,
) -> Point3 | None:
    """Solve a hinge without moving its endpoint or changing either bone."""
    delta = _subtract(end, root)
    distance = _length(delta)
    if distance < 1e-9 or distance > upper + lower + 1e-9 or distance < abs(upper - lower) - 1e-9:
        return None
    axis = _scale(delta, 1.0 / distance)
    along = (upper * upper - lower * lower + distance * distance) / (2.0 * distance)
    center = _add(root, _scale(axis, along))
    height = math.sqrt(max(0., upper * upper - along * along))
    if height < 1e-9:
        return center
    preference = _subtract(preferred_mid, center)
    bend = _normalize(_subtract(preference, _scale(axis, _dot(preference, axis))))
    return _add(center, _scale(bend, height)) if bend is not None else None


def _rotate_vector_about_axis(
    vector: Point3,
    *,
    axis: Point3,
    angle_radians: float,
) -> Point3:
    cosine = math.cos(angle_radians)
    sine = math.sin(angle_radians)
    return _add(
        _add(
            _scale(vector, cosine),
            _scale(_cross(axis, vector), sine),
        ),
        _scale(axis, _dot(axis, vector) * (1.0 - cosine)),
    )


class BodyFrame:
    def __init__(self, *, origin: Point3, right: Point3, up: Point3, forward: Point3) -> None:
        self.origin = origin
        self.right = right
        self.up = up
        self.forward = forward


def _body_local_frame(frame: MotionFrame, *, pelvis_lateral: bool = False) -> BodyFrame | None:
    """Torso frame; ``pelvis_lateral`` takes the lateral axis from the hips so
    lower-limb directions are read relative to the pelvis they hang from."""
    joints = frame.joints
    origin = joints.get("pelvis")
    if origin is None:
        return None
    right_axis = None
    if pelvis_lateral and "left_hip" in joints and "right_hip" in joints:
        right_axis = _normalize(_subtract(joints["right_hip"], joints["left_hip"]))
    if right_axis is None and "left_shoulder" in joints and "right_shoulder" in joints:
        right_axis = _normalize(_subtract(joints["right_shoulder"], joints["left_shoulder"]))
    if right_axis is None and "left_hip" in joints and "right_hip" in joints:
        right_axis = _normalize(_subtract(joints["right_hip"], joints["left_hip"]))
    if right_axis is None:
        return None
    spine_top = joints.get("neck") or joints.get("head") or joints.get("spine3")
    if spine_top is None:
        return None
    spine_axis = _normalize(_subtract(spine_top, origin))
    if spine_axis is None:
        return None
    # Match the SMPL/preview directed anatomical basis. Using right x up here
    # produces the same sagittal plane but reverses the meaning of forward,
    # causing source-guided limb travel to be solved on the opposite branch.
    forward_axis = _normalize(_cross(spine_axis, right_axis))
    if forward_axis is None:
        forward_axis = _normalize(_cross((0.0, 1.0, 0.0), right_axis))
    if forward_axis is None:
        return None
    up_axis = _normalize(_cross(right_axis, forward_axis))
    if up_axis is None:
        return None
    return BodyFrame(origin=origin, right=right_axis, up=up_axis, forward=forward_axis)


def _subtract(left: Point3, right: Point3) -> Point3:
    return (left[0] - right[0], left[1] - right[1], left[2] - right[2])


def _add(left: Point3, right: Point3) -> Point3:
    return (left[0] + right[0], left[1] + right[1], left[2] + right[2])


def _scale(point: Point3, scalar: float) -> Point3:
    return (point[0] * scalar, point[1] * scalar, point[2] * scalar)


def _dot(left: Point3, right: Point3) -> float:
    return left[0] * right[0] + left[1] * right[1] + left[2] * right[2]


def _cross(left: Point3, right: Point3) -> Point3:
    return (
        left[1] * right[2] - left[2] * right[1],
        left[2] * right[0] - left[0] * right[2],
        left[0] * right[1] - left[1] * right[0],
    )


def _length(point: Point3) -> float:
    return math.sqrt(_dot(point, point))


def _normalize(point: Point3) -> Point3 | None:
    length = _length(point)
    if length <= 1e-8:
        return None
    return _scale(point, 1.0 / length)
