"""Fixed-rig anatomy residual rows, coordinate transport and joint ownership."""
import numpy as np
from scipy.spatial.transform import Rotation

from ...anatomy_constraints import (
    SPAN_TOLERANCE_METERS, SPAN_TOLERANCE_RATIO, anatomical_structure_residuals, angles,
    span_rigidity_violations,
)
from ...contracts.smpl_joint_names import SMPL_JOINT_NAMES, SMPL_JOINT_PARENTS
from .fit_rig_sampling import joint_dependencies
from .motion_geometry import body_local_head_direction


# These defects may reach projection; they still must pass final validation.
# Degenerate bones and non-anatomical physical failures are not repair promises.
ANATOMICAL_REPAIR_INPUT_REASONS = frozenset({
    'anatomy_bilateral_proportions', 'anatomy_segment_proportion',
    'anatomy_socket_alignment', 'anatomy_torso_bend',
    'anatomy_chest_attachment', 'anatomy_spine_deviation',
    'anatomy_spine_fold', 'anatomy_neck_fold', 'anatomy_hinge_collapse',
    'anatomy_bone_length_variation', 'anatomy_span_variation',
    'repair_head_articulation_distortion',
})


def _transport_repair_rotation(previous_observed, previous_repaired, current_observed):
    """Apply the previous frame's anatomy correction to the current pose."""
    previous_raw = Rotation.from_rotvec(previous_observed)
    previous_fixed = Rotation.from_rotvec(previous_repaired)
    current_raw = Rotation.from_rotvec(current_observed)
    correction = previous_fixed * previous_raw.inv()
    return (correction * current_raw).as_rotvec()


def enforce_rigid_bone_lengths(points, names):
    """Rescale every SMPL bone to its temporal median length, parents first.

    The SMPL joint regressor is not exactly rigid: joint centers drift with
    pose (measured up to 43mm of spine2 drift during deep sumo flexion), and
    the bone-variation gate rejects exactly that drift. Preserve each bone's
    input direction while using the corrected parent position to place the
    child. Recomputing a child's direction from an already moved parent can
    rotate downstream joints and undo earlier anatomical corrections.
    """
    source_points = np.asarray(points, dtype=float)
    corrected = source_points.copy()
    parent_of = {
        name: SMPL_JOINT_NAMES[parent]
        for name, parent in zip(SMPL_JOINT_NAMES, SMPL_JOINT_PARENTS)
        if 0 <= parent < len(SMPL_JOINT_NAMES)
    }
    usable_names = [n for n in names]
    index = {n: i for i, n in enumerate(usable_names)}
    bones = [
        (child, parent_of[child])
        for child in SMPL_JOINT_NAMES
        if child in index and parent_of.get(child) in index
    ]
    median_lengths = {}
    for child, parent in bones:
        lengths = np.linalg.norm(
            source_points[:, index[child]] - source_points[:, index[parent]], axis=-1)
        median_lengths[(child, parent)] = float(np.median(lengths))
    # Left/right bone pairs share one length so bilateral proportions hold.
    for child, parent in list(median_lengths):
        other = child.replace('left_', 'right_', 1)
        if child.startswith('left_') and (other, parent) in median_lengths:
            shared = 0.5 * (median_lengths[(child, parent)]
                            + median_lengths[(other, parent)])
            median_lengths[(child, parent)] = shared
            median_lengths[(other, parent)] = shared
    for child, parent in bones:
        target = median_lengths[(child, parent)]
        delta = source_points[:, index[child]] - source_points[:, index[parent]]
        norm = np.linalg.norm(delta, axis=1, keepdims=True)
        usable = norm > 1e-9
        corrected[:, index[child]] = np.where(
            usable,
            corrected[:, index[parent]] + delta / np.maximum(norm, 1e-12) * target,
            corrected[:, index[child]])
    return corrected


def _head_articulation_residual(points, reference, names):
    source = body_local_head_direction(reference, names)
    current = body_local_head_direction(points, names)
    if source is None or current is None:
        return np.empty((len(points), 0))
    angle = np.arccos(np.clip(np.sum(source * current, axis=1), -1., 1.))
    return np.maximum(angle - np.deg2rad(14.), 0.)[:, None]


def _head_articulation_dependencies(rig, points):
    if not _head_articulation_residual(points, points, rig.names).shape[1]:
        return np.empty((0, rig.width))
    return joint_dependencies(rig, ('pelvis', 'left_hip', 'right_hip', 'neck', 'head'))[None, :]


def repair_residuals(points, names, span_targets=None, *, reference=None, head_reference=None,
                     margin=0., signed=False):
    """Compose the anatomy repair rows, optionally softening the fit hinges.

    ``margin`` is forwarded only to :func:`anatomical_structure_residuals` and
    defaults to ``0.`` so validation and repair acceptance keep the exact
    original sharp threshold. Fitting passes ``ANATOMY_FIT_MARGIN`` so the
    active-set hinge boundary has a continuous derivative.

    ``signed=True`` retains negative safety clearance for hard-constraint
    linearization. Positive violations and the feasible set are unchanged.
    """
    structure, labels = anatomical_structure_residuals(
        points, names, reference=reference, margin=margin, signed=signed)
    rows = [structure]

    def append_constraint(value):
        rows.append((value if signed else np.maximum(value, 0.))[:, None])

    head_source = reference if head_reference is None else head_reference
    if head_source is not None:
        source_direction = body_local_head_direction(head_source, names)
        current_direction = body_local_head_direction(points, names)
        if source_direction is not None and current_direction is not None:
            change = np.arccos(np.clip(np.sum(source_direction * current_direction, axis=1), -1., 1.))
            append_constraint(change - np.deg2rad(14.))
            labels.append('repair_head_articulation_distortion:head')
    for side in ('left', 'right'):
        joints = [side+'_'+n for n in ('knee', 'ankle', 'foot')]
        value = angles(*(points[:, names.index(n)] for n in joints))
        append_constraint(np.maximum(np.deg2rad(35.1)-value, value-np.deg2rad(164.9)))
        labels.append('anatomy_ankle_collapse:'+side+'_ankle')
    for label, (deviation, target) in span_rigidity_violations(points, names, span_targets).items():
        append_constraint(deviation-max(SPAN_TOLERANCE_METERS, target*SPAN_TOLERANCE_RATIO))
        labels.append('anatomy_span_variation:'+label)
    return np.concatenate(rows, axis=1), labels


def transport_equivalent_anatomical_repair(observed, corrected, reference, names):
    """Reuse a repair only across a verified rigid coordinate-frame change."""
    root = names.index('pelvis')
    origin = observed[:, root:root+1]
    reference_origin = reference[:, root:root+1]
    local, reference_local = observed-origin, reference-reference_origin
    u, _, vt = np.linalg.svd(local.reshape(-1, 3).T @ reference_local.reshape(-1, 3))
    proper = np.diag([1., 1., np.linalg.det(u @ vt)])
    rotation = u @ proper @ vt
    if not np.allclose(local @ rotation, reference_local, atol=1e-10, rtol=0.):
        return None
    transported = (corrected-origin) @ rotation+reference_origin
    if (not np.isfinite(transported).all()
            or np.max(repair_residuals(transported, names, reference=reference)[0], initial=0.) > 1e-6):
        return None
    return transported


def _joints_for_repair_label(label, names, parents):
    reason, joint = label.split(':', 1)
    if reason == 'anatomy_ankle_collapse':
        side = joint.split('_')[0]
        return [side + '_' + part for part in ('knee', 'ankle', 'foot')]
    if reason == 'anatomy_span_variation':
        if joint == 'shoulders':
            return ['left_shoulder', 'right_shoulder', 'left_collar', 'right_collar', 'spine3', 'neck']
        if joint == 'hips':
            return ['left_hip', 'right_hip', 'pelvis', 'spine1']
        return [joint]
    if reason == 'anatomy_degenerate_bone':
        parent = names[parents[names.index(joint)]] if joint in names and parents[names.index(joint)] >= 0 else joint
        return [joint, parent]
    if reason == 'anatomy_bilateral_proportions':
        other = joint.replace('left_', 'right_', 1)
        affected = [joint, other]
        for name in list(affected):
            if name in names and parents[names.index(name)] >= 0:
                affected.append(names[parents[names.index(name)]])
        return affected
    if reason == 'anatomy_segment_proportion':
        return [joint, names[parents[names.index(joint)]]] if joint in names and parents[names.index(joint)] >= 0 else [joint]
    if reason == 'anatomy_socket_alignment':
        suffix = 'hip' if joint == 'pelvis' else 'collar'
        return [joint, 'left_' + suffix, 'right_' + suffix]
    if reason == 'anatomy_hinge_collapse':
        side, hinge = joint.split('_', 1)
        parts = ('hip', 'knee', 'ankle') if hinge == 'knee' else ('shoulder', 'elbow', 'wrist')
        return [side + '_' + part for part in parts]
    if reason == 'anatomy_spine_deviation':
        return ['pelvis', 'neck', joint]
    if reason == 'anatomy_spine_fold':
        parent = names[parents[names.index(joint)]] if joint in names else joint
        return ['pelvis', 'neck', joint, parent]
    if reason == 'anatomy_neck_fold':
        return ['spine3', 'neck', 'head']
    if reason == 'anatomy_torso_bend':
        affected = ['left_hip', 'right_hip', 'spine1']
        affected += ['left_shoulder', 'right_shoulder'] if joint == 'shoulders' else ['neck']
        return affected
    if reason == 'anatomy_chest_attachment':
        affected = ['spine3', 'neck']
        affected += (['left_shoulder', 'right_shoulder'] if joint == 'shoulders'
                     else ['left_collar', 'right_collar'])
        return affected
    if reason == 'anatomy_bone_length_variation':
        return [joint]
    return [joint] if joint in names else []


def repair_residual_dependencies(rig, points, *, span_targets=None, reference=None, head_reference=None):
    """Match every anatomy gate row to its existing affected-joint ownership."""
    labels = repair_residuals(points, rig.names, span_targets, reference=reference,
                              head_reference=head_reference)[1]
    return np.stack([
        _head_articulation_dependencies(rig, points)[0]
        if label.startswith('repair_head_articulation_distortion:') else
        joint_dependencies(rig, _joints_for_repair_label(label, rig.names, rig.parents))
        for label in labels])
