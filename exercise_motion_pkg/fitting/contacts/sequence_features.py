"""Parent-frame skeletal features and time-based zero-phase denoising."""
from __future__ import annotations

import numpy as np
from scipy.signal import butter, sosfiltfilt

from ...anatomy_constraints import body_scale
from ...sequence_geometry import frame_basis, unit
from ..anatomy.motion_geometry import body_orientation_axes


class SkeletalCoordinates:
    """Parent-frame bone directions, body orientation, and independent root travel."""

    def __init__(self, points, names):
        from ...smpl_joint_names import SMPL_JOINT_NAMES, SMPL_JOINT_PARENTS
        self.names = names
        self.root = names.index('pelvis') if 'pelvis' in names else 0
        self.edges = [(names.index(SMPL_JOINT_NAMES[parent]), names.index(child))
                      for child, parent in zip(SMPL_JOINT_NAMES, SMPL_JOINT_PARENTS)
                      if parent >= 0 and child in names and SMPL_JOINT_NAMES[parent] in names]
        self.parents = {b: a for a, b in self.edges}
        self.lengths = [np.linalg.norm(points[:, b]-points[:, a], axis=1) for a, b in self.edges]
        self.scale = body_scale(points, names)
        axes = body_orientation_axes(points, names)
        self.basis = (frame_basis(axes[:, 1], axes[:, 0]) if axes.shape[1]
                      else np.tile(np.eye(3), (len(points), 1, 1)))
        features = [points[:, self.root] / self.scale, self.basis[:, :, 0], self.basis[:, :, 1]]
        for a, b in self.edges:
            basis = self.parent_basis(points, a, self.basis)
            features.append(np.einsum('fji,fj->fi', basis, unit(points[:, b]-points[:, a])))
        self.features = np.stack(features, axis=1)

    def parent_basis(self, points, joint, body_basis):
        parent = self.parents.get(joint)
        if parent is None:
            return body_basis
        # A frame aligned by rotating body-up onto a downward bone has an
        # antipodal singularity. Follow the incoming bone with a continuous
        # projected side instead, using temporal transport near alignment.
        incoming = unit(points[:, joint]-points[:, parent])
        sides = np.empty_like(incoming)
        for i, up in enumerate(incoming):
            desired = body_basis[i, :, 0]-up*np.dot(body_basis[i, :, 0], up)
            reliability = np.linalg.norm(desired)
            fallback = body_basis[i, :, 2]-up*np.dot(body_basis[i, :, 2], up)
            previous = sides[i-1]-up*np.dot(sides[i-1], up) if i else fallback
            if np.linalg.norm(previous) < 1e-8:
                previous = fallback
            previous = unit(previous)
            desired = unit(desired) if reliability > 1e-8 else previous
            if i and np.dot(desired, previous) < 0:
                desired = -desired
            weight = np.clip((reliability-.1)/.3, 0., 1.)
            weight = weight*weight*(3.-2.*weight)
            sides[i] = unit(desired*weight+previous*(1.-weight))
        return frame_basis(incoming, sides)

    def decode(self, features, original):
        result = original.copy()
        result[:, self.root] = features[:, 0] * self.scale
        basis = frame_basis(features[:, 2], features[:, 1])
        for index, ((a, b), length) in enumerate(zip(self.edges, self.lengths)):
            parent = self.parent_basis(result, a, basis)
            direction = np.einsum('fij,fj->fi', parent, unit(features[:, index+3]))
            result[:, b] = result[:, a] + direction * length[:, None]
        return result


def denoise_features(features, fps):
    """Remove rapid variation, including coherent, periodic and large spikes.

    A zero-phase low-pass defines the desired animation bandwidth in seconds.
    Source extrema are not restored: a one-frame spike is not motion range.
    """
    count = len(features)
    if count < 7:
        return features.copy(), {'changed': False, 'reason': 'insufficient_temporal_context'}
    cutoff = min(3., fps*.2)
    sections = butter(4, cutoff, fs=fps, output='sos')
    result = sosfiltfilt(sections, features, axis=0, padlen=min(count-1, 15))
    correction = features-result
    return result, {'changed': bool(np.max(abs(correction)) > 1e-7),
                    'cutoffHz': cutoff, 'filterOrder': 4, 'zeroPhase': True,
                    'maximumFeatureCorrection': float(np.max(np.linalg.norm(correction, axis=-1))),
                    'policy': 'animation_bandwidth_v3'}
