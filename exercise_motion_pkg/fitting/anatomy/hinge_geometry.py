"""Body-relative coordinates and source-conditioned hinge and stance calculations."""
from __future__ import annotations

import numpy as np
from scipy.spatial.transform import Rotation

from ...anatomy_constraints import ARTICULATIONS
from .fit_geometry import align_vectors
from .frame_basis import frame_basis, unit
from .motion_geometry import body_orientation_axes


def body_relative_points(points, names):
    axes = body_orientation_axes(points,names)
    basis = frame_basis(axes[:,1],axes[:,0])
    relative = points-points[:,names.index('pelvis'):names.index('pelvis')+1]
    return np.einsum('fji,fkj->fki',basis,relative)


def root_relative_acceleration(points, names):
    root = names.index('pelvis')
    relative = points-points[:, root:root+1]
    return np.sqrt(np.mean(np.diff(relative, n=2, axis=0)**2, axis=(0, 2)))


def hinge_coordinates(points, names, *, basis_points=None):
    """Vectorized version of the final validator's body-local hinge frame.

    ``basis_points`` optionally supplies the torso pose defining the shared body
    frame. When two poses carry the same limb geometry but different torso/arm
    placement (e.g. an initializer baseline versus its source reference), each
    pose must be expressed in one common frame before comparing hinge planes;
    otherwise the per-parent transport mistakes the frame rotation for a limb
    bend change. Limb directions always come from ``points``.
    """
    frame = points if basis_points is None else np.asarray(basis_points, dtype=float)
    if frame.shape != np.shape(points):
        raise ValueError('hinge basis must match the candidate pose shape')
    right = unit(frame[:,names.index('right_shoulder')]-frame[:,names.index('left_shoulder')])
    forward = unit(np.cross(frame[:,names.index('neck')]-frame[:,names.index('pelvis')],right))
    up = unit(np.cross(right,forward))
    basis = np.stack([right,up,forward],axis=1)
    specs = [spec for spec in ARTICULATIONS if spec[0].endswith(('_knee','_elbow'))]
    parent = np.stack([unit(points[:,names.index(a)]-points[:,names.index(h)]) for _,a,h,_,_ in specs],axis=1)
    child = np.stack([unit(points[:,names.index(b)]-points[:,names.index(h)]) for _,_,h,b,_ in specs],axis=1)
    perpendicular = child-parent*np.sum(child*parent,axis=-1,keepdims=True)
    bend = unit(perpendicular)
    return (np.einsum('fai,fhi->fha',basis,parent),
            np.einsum('fai,fhi->fha',basis,bend),np.linalg.norm(perpendicular,axis=-1))


def transported_hinge_dots(source_parent, source_bend, current_parent, current_bend):
    shape = source_parent.shape
    rotation = Rotation.from_rotvec(align_vectors(source_parent.reshape(-1,3),current_parent.reshape(-1,3)))
    transported = rotation.apply(source_bend.reshape(-1,3)).reshape(shape)
    opposite = np.sum(source_parent*current_parent,axis=-1) < -1.+1e-9
    transported[opposite] = source_bend[opposite]
    return np.sum(transported*current_bend,axis=-1)


def canonical_stance_heading_target(points, names, execution, contact_targets):
    """Align the model hip plane with the declared symmetric stationary stance."""
    required = {'stance': 'stationary_bilateral', 'legs': 'mirrored', 'torso': 'sagittal'}
    if any((execution or {}).get(key) != mode for key, mode in required.items()):
        return points, {'required': False, 'applied': False}
    lateral = points[:, names.index('right_hip')] - points[:, names.index('left_hip')]
    lateral = lateral.copy()
    lateral[:, 1] = 0.
    toe_axis = np.median(contact_targets[:, names.index('right_foot')]
                         - contact_targets[:, names.index('left_foot')], axis=0)
    toe_axis[1] = 0.
    if (not np.isfinite(lateral).all() or not np.isfinite(toe_axis).all()
            or np.any(np.linalg.norm(lateral, axis=1) <= 1e-8)
            or np.linalg.norm(toe_axis) <= 1e-8):
        return points, {'required': True, 'applied': False,
                        'reason': 'stationary_toe_heading_unavailable'}
    up = np.broadcast_to([0., 1., 0.], lateral.shape)
    basis = frame_basis(up, lateral)
    fixed_basis = frame_basis(np.array([0., 1., 0.]), toe_axis)
    root = points[:, names.index('pelvis')]
    local = np.einsum('fji,fnj->fni', basis, points - root[:, None, :])
    corrected = np.einsum('ji,fni->fnj', fixed_basis, local) + root[:, None, :]
    toe_midpoint = np.median((contact_targets[:, names.index('left_foot')]
                              + contact_targets[:, names.index('right_foot')]) / 2., axis=0)
    hip_midpoint = (corrected[:, names.index('left_hip')]
                    + corrected[:, names.index('right_hip')]) / 2.
    direction = toe_axis / np.linalg.norm(toe_axis)
    lateral_shift = np.einsum('fi,i->f', toe_midpoint - hip_midpoint, direction)[:, None] * direction
    corrected += lateral_shift[:, None, :]
    return corrected, {'required': True, 'applied': True,
                       'authority': 'canonical_model_stationary_toe_pair',
                       'maximumLateralShiftMeters': float(np.max(np.linalg.norm(lateral_shift, axis=1))),
                       'preserves': 'pelvis_world_y_and_local_articulation'}


def source_hinge_reliability(parent, bend, sine, fps):
    from .body_frame import _source_branch_is_temporally_supported
    reliable = np.empty(sine.shape, dtype=bool)
    radius = max(1, round(fps * .1))
    for column in range(parent.shape[1]):
        track = list(zip(parent[:, column], bend[:, column]))
        reliable[:, column] = [_source_branch_is_temporally_supported(track, frame, radius)
                               for frame in range(len(parent))]
    return reliable & (sine > np.sin(np.deg2rad(15.)))


def reliable_knee_hinge_residuals(candidate, names, source_parent, source_bend, source_reliable,
                                  *, scaled_candidate=True, basis_points=None):
    """The existing source-conditioned keyframe/subframe knee-plane objective."""
    parent, bend, sine = hinge_coordinates(candidate, names, basis_points=basis_points)
    dots = transported_hinge_dots(source_parent, source_bend, parent, bend)
    specs = [spec for spec in ARTICULATIONS if spec[0].endswith(('_knee', '_elbow'))]
    columns = [index for index, spec in enumerate(specs) if spec[0].endswith('_knee')]
    reliability = (np.clip(sine[:, columns] / np.sin(np.deg2rad(15.)), 0., 1.)
                   if scaled_candidate else sine[:, columns] > np.sin(np.deg2rad(15.)))
    tolerances = np.deg2rad([specs[index][-1] - .5 for index in columns])
    return (500. * np.maximum(np.arccos(np.clip(dots[:, columns], -1., 1.)) - tolerances, 0.)
            * source_reliable[:, columns] * reliability)
