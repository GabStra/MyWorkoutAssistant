"""Generate a rigid initial trajectory from measured supports and source-relative holds."""
from __future__ import annotations

import numpy as np
from scipy.ndimage import gaussian_filter1d

from ..contracts import PoseTrack
from . import rig
from .arm_wrap import arm_wrap_seed
from .canonical import bilateral_reference
from .body import body_basis, body_relative, hold_weights


def settle_holds(points, pose, skeleton, fps):
    """Suppress high-frequency drift only where source intervals show a hold."""
    names = pose.joint_names
    weights = hold_weights(pose.joints, names, fps)
    influence = np.zeros((*points.shape[:2], 1))
    influence[1:] = weights
    influence[:-1] = np.maximum(influence[:-1], weights)
    basis = body_basis(points, names)
    relative = body_relative(points, names, basis)
    smooth = gaussian_filter1d(relative, sigma=fps / 30., axis=0, mode="nearest")
    trial = points[:, :1] + (relative + influence * (smooth - relative)) @ basis.transpose(0, 2, 1)
    trial = bilateral_reference(trial, names, pose.execution)
    return rig.forward(rig.observed_params(trial, skeleton), skeleton)


def initialize_joints(pose: PoseTrack, place, ground, *, fps: float, cyclic: bool):
    """Apply the supplied support projections first, then re-close legs after hold correction."""
    names = pose.joint_names
    skeleton = rig.build_rig(pose.joints, names)
    points = rig.forward(rig.observed_params(pose.joints, skeleton), skeleton)
    grounded = ground(place(points))
    wrapped = arm_wrap_seed(grounded, names, pose.joints, fps=fps, cyclic=cyclic, observed=pose.observed_joints)
    if wrapped is None:
        return grounded
    return ground(settle_holds(wrapped, pose, skeleton, fps))
