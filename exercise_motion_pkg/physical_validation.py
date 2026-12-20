"""Independent, conservative checks on completed joint trajectories.

These are repair/acceptance limits, not a clinical range-of-motion database.
Capsules are inner collision proxies, not an exact triangle-mesh collision test.
The support calculation is a reduced COM model without external equipment mass
or angular momentum; it reports review evidence, never a physics certificate.
"""
from __future__ import annotations

import numpy as np

from .contact_constraints import contact_frame_bounds, motion_support_contacts
from .temporal_quality import body_local_head_direction


SOCKET_ALIGNMENT_MAX_LATERAL_RATIO = .06
CHEST_ATTACHMENT_MAX_ANGLE_RADIANS = np.deg2rad(30.)

# Girdle spans (shoulders/hips) are not single bones: rotating the collar or
# pelvis joints swings the width while every parent-child bone stays rigid.
# Tolerance covers genuine clavicle protraction/elevation plus solver slack
# (~10% on an accepted dynamic jump); wider swings collapse or splay the
# girdle visibly (an accepted-with-complaints thruster reached ~19%).
SPAN_TOLERANCE_RATIO = .12
SPAN_TOLERANCE_METERS = .03
# Leave a little room beneath the hard playback boundary so the fitter does
# not land on a numerically fragile span near-miss.
SPAN_FIT_ACTIVATION_FRACTION = .8
# A reported anatomical repair can leave a millimetre of girdle leftover
# against the 30 mm span cap. That must not void an otherwise legal output.
ANATOMICAL_REFERENCE_SPAN_LEFTOVER_METERS = .002
SPAN_JOINT_PAIRS = (('shoulders', 'left_shoulder', 'right_shoulder'),
                    ('hips', 'left_hip', 'right_hip'))


def span_rigidity_violations(points, names, span_targets=None):
    """Per-frame girdle-width deviations from constant clip targets.

    Without explicit targets the clip median of the passed points is used, so
    a single-frame batch compares only against itself (no residual). The
    anatomical repair solver passes targets captured once from its observed
    input so per-frame Jacobian rows stay independent observations.
    """
    violations = {}
    for label, a, b in SPAN_JOINT_PAIRS:
        if a not in names or b not in names:
            continue
        span = np.linalg.norm(points[:, names.index(a)]-points[:, names.index(b)], axis=-1)
        target = (float(span_targets[label])
                  if isinstance(span_targets, dict) and label in span_targets
                  else float(np.median(span)))
        violations[label] = (np.abs(span-target), target)
    return violations


def span_rigidity_fit_residuals(points, names, span_targets, *, body_scale_m):
    """Softly constrain girdle spans to source-derived targets during fitting.

    Physical validation uses the same tolerance after fitting. Activating the
    residual before that hard boundary gives the optimizer room to correct a
    span without replacing the observed shoulder or hip width with a template.
    """
    if not span_targets:
        return np.empty((len(points), 0)), []
    violations = span_rigidity_violations(points, names, span_targets)
    rows = []
    labels = []
    scale = max(float(body_scale_m), 1e-9)
    for label, (deviation, target) in violations.items():
        tolerance = max(SPAN_TOLERANCE_METERS, target * SPAN_TOLERANCE_RATIO)
        safe_deviation = SPAN_FIT_ACTIVATION_FRACTION * tolerance
        rows.append(np.maximum(deviation - safe_deviation, 0.) / scale)
        labels.append(label)
    return (np.stack(rows, axis=1) if rows else np.empty((len(points), 0))), labels

ARTICULATIONS = tuple(
    (f"{side}_{joint}", parent.format(s=side), f"{side}_{joint}", child.format(s=side), tolerance)
    for side in ("left", "right")
    for joint, parent, child, tolerance in (
        ("hip", "neck", "{s}_knee", 20.),
        ("knee", "{s}_hip", "{s}_ankle", 10.),
        ("ankle", "{s}_knee", "{s}_foot", 15.),
        ("shoulder", "{s}_hip", "{s}_elbow", 20.),
        ("elbow", "{s}_shoulder", "{s}_wrist", 15.),
    )
)

# These are source-fidelity diagnostics, not physical-admission failures.
# Keep their events/reasons and signed margins visible to callers while making
# the shared physical pass/fail decision depend on anatomy/physics only.
SOURCE_RELATIVE_REPAIR_REASONS = frozenset({
    'repair_articulation_distortion',
    'repair_head_articulation_distortion',
})


def body_bones(names):
    edges = [('pelvis','spine1'), ('spine1','spine2'), ('spine2','spine3'),
             ('spine3','neck'), ('neck','head'), ('left_hip','right_hip'),
             ('left_shoulder','right_shoulder'), ('pelvis','neck')]
    for side in ('left','right'):
        edges.extend([('pelvis',side+'_hip'), ('neck',side+'_collar'),
                      (side+'_collar',side+'_shoulder')])
        for start, end in [('hip','knee'), ('knee','ankle'), ('ankle','foot'),
                           ('shoulder','elbow'), ('elbow','wrist'), ('wrist','hand')]:
            edges.append((side+'_'+start,side+'_'+end))
    return [(names.index(a),names.index(b)) for a,b in edges if a in names and b in names]


def angles(a, b, c):
    u, v = a - b, c - b
    denominator = np.linalg.norm(u, axis=-1) * np.linalg.norm(v, axis=-1)
    return np.arccos(np.clip(np.sum(u * v, axis=-1) / np.maximum(denominator, 1e-12), -1., 1.))


def source_hinge_angle_bounds(clip, *, phase_tolerance_degrees=10., envelope_tolerance_degrees=1.):
    """One authoritative knee/elbow envelope for solving and final validation."""
    bounds = {}
    for label,a,h,b,_ in ARTICULATIONS:
        if not label.endswith(('_knee','_elbow')) or any(
            any(n not in f.joints for n in (a,h,b)) for f in clip.frames
        ):
            continue
        values=angles(*(np.asarray([f.joints[n] for f in clip.frames]) for n in (a,h,b)))
        phase=np.deg2rad(phase_tolerance_degrees)
        envelope=np.deg2rad(envelope_tolerance_degrees)
        bounds[label]=np.column_stack([np.maximum(values-phase,values.min()-envelope),
                                       np.minimum(values+phase,values.max()+envelope)]).tolist()
    return bounds


def segment_distance(a, b, c, d):
    """Closest points of finite segments, including parallel/degenerate cases."""
    u, v, w = b - a, d - c, a - c
    aa, bb, cc = np.sum(u*u, -1), np.sum(u*v, -1), np.sum(v*v, -1)
    dd, ee = np.sum(u*w, -1), np.sum(v*w, -1)
    determinant = aa * cc - bb * bb
    s = np.where(determinant > 1e-12, (bb*ee - cc*dd) / np.maximum(determinant, 1e-12), 0.)
    s = np.clip(s, 0., 1.)
    t = np.clip((bb*s + ee) / np.maximum(cc, 1e-12), 0., 1.)
    s = np.clip((bb*t - dd) / np.maximum(aa, 1e-12), 0., 1.)
    return np.linalg.norm(w + s[..., None]*u - t[..., None]*v, axis=-1)


def collision_specs(names):
    """Inner limb capsules; skip connected endpoints and expected joint overlap."""
    pairs = []
    for part, start, end in (("thigh", "hip", "knee"), ("shin", "knee", "ankle"),
                             ("forearm", "elbow", "wrist")):
        pairs.append((part, (f"left_{start}", f"left_{end}"),
                      (f"right_{start}", f"right_{end}"), .018, False))
    for side in ("left", "right"):
        pairs.append((side + "_shin_foot", (side+"_ankle", side+"_knee"),
                      (side+"_ankle", side+"_foot"), .050, True))
        pairs.append((side + "_forearm_torso", (side+"_elbow", side+"_wrist"),
                      ("pelvis", "neck"), .045, False))
    return [item for item in pairs if all(n in names for n in (*item[1], *item[2]))]


def collision_clearances(points, names, scale):
    index = {name: i for i, name in enumerate(names)}
    values, labels = [], []
    for label, first, second, radius_ratio, adjacent in collision_specs(names):
        a, b, c, d = [points[:, index[n]] for n in (*first, *second)]
        if adjacent:
            # Remove the intentional ankle junction, keep distal shoe/shin overlap.
            a = a + (b-a)*.25
            c = c + (d-c)*.35
        else:
            a, b = a + (b-a)*.12, b - (b-a)*.12
            c, d = c + (d-c)*.12, d - (d-c)*.12
        values.append(segment_distance(a, b, c, d) - scale * radius_ratio)
        labels.append(label)
    return np.stack(values, axis=1) if values else np.zeros((len(points), 0)), labels


def body_scale(points, names):
    index = {name: i for i, name in enumerate(names)}
    for side in ("left", "right"):
        chain = [side+"_"+n for n in ("hip", "knee", "ankle")]
        if all(n in index for n in chain):
            h, k, a = [points[:, index[n]] for n in chain]
            return max(.01, float(np.median(np.linalg.norm(k-h, axis=1) + np.linalg.norm(a-k, axis=1))))
    return max(.01, float(np.max(np.ptp(points, axis=1))))


def body_center_of_mass(points, names):
    """Segment-weighted estimate shared by stance fitting and support screening."""
    index = {name: i for i, name in enumerate(names)}
    pelvis = (points[:, index['left_hip']] + points[:, index['right_hip']])*.5
    torso = (pelvis + points[:, index['neck']])*.5
    # Segment masses are approximate fractions, normalized over available joints.
    weighted, total = torso*.50, .50
    for side in ('left', 'right'):
        for start, end, mass in (('hip','knee',.10), ('knee','ankle',.047),
                                 ('ankle','foot',.015), ('shoulder','elbow',.028),
                                 ('elbow','wrist',.016), ('wrist','hand',.006)):
            if side+'_'+start in index and side+'_'+end in index:
                weighted += (points[:, index[side+'_'+start]] + points[:, index[side+'_'+end]]) * (.5*mass)
                total += mass
    if 'head' in index:
        weighted += points[:, index['head']]*.082
        total += .082
    return weighted/total


def support_balance(points, names, fps, support_mask=None):
    """Reduced dynamic support screen; includes acceleration, excludes flight.

    Returns distances outside the foot support rectangle. This deliberately
    conservative outer envelope avoids mistaking a rough COM for exact ZMP.
    Other contacts require a different support model and are reported separately.
    """
    index = {name: i for i, name in enumerate(names)}
    required = [s+"_"+j for s in ("left", "right") for j in ("hip", "knee", "ankle", "foot")]
    if len(points) < 5 or not all(n in index for n in (*required, "neck")):
        return {"available": False, "reason": "insufficient_body_or_time_data"}, np.zeros(len(points))
    com = body_center_of_mass(points, names)
    acceleration = np.zeros_like(com)
    acceleration[1:-1] = np.diff(com, n=2, axis=0)*fps**2
    feet = np.stack([points[:, index[n]] for n in required if n.endswith(('_ankle','_foot'))], axis=1)
    floor = np.min(feet[..., 1], axis=1)
    effective_gravity = 9.81 + acceleration[:, 1]
    support_point = com[:, [0, 2]] - (com[:, 1]-floor)[:, None] * acceleration[:, [0, 2]] / np.maximum(effective_gravity[:, None], 1.)
    margin = body_scale(points, names)*.06
    low = np.min(feet[..., [0, 2]], axis=1)-margin
    high = np.max(feet[..., [0, 2]], axis=1)+margin
    outside = np.linalg.norm(np.maximum(low-support_point, 0.) + np.maximum(support_point-high, 0.), axis=1)
    valid = np.zeros(len(points), dtype=bool) if support_mask is None else support_mask.copy()
    valid[[0,-1]] = False
    valid &= effective_gravity > 2.
    outside[~valid] = 0.
    return {"available": bool(valid.any()), "model": "approximate_com_acceleration_support_screen",
            "evaluatedFrames": np.flatnonzero(valid).tolist(),
            "maximumOutsideSupportMeters": float(outside.max()),
            "maximumOutsideSupportFrameIndex": int(np.argmax(outside)) if valid.any() else None,
            "outsideSupportFrames": np.flatnonzero(outside > .12*body_scale(points,names)).tolist(),
            "limitations": "No equipment mass, contact forces, or angular momentum; not full dynamics validation."}, outside


def torso_bend_floor(proximal, hinge, distal, *, source_conditioned=True):
    """The shared physical torso floor, including observed intentional flexion."""
    absolute = np.deg2rad(145.)
    if not source_conditioned:
        return absolute
    return np.minimum(absolute, angles(proximal, hinge, distal) - np.deg2rad(1.))


def anatomical_structure_residuals(points, names, *, pose_only=False, margin=0., reference=None,
                                   signed=False):
    """Source-independent limits for our simplified exercise rig.

    These dimensionless model limits are not clinical ROM claims. They allow
    torso flexion and independent limbs, but reject folded spine chains,
    displaced sockets, collapsed bones and mismatched bilateral proportions.
    Positive residuals are violations; fitting and acceptance share this policy.

    When ``reference`` is provided, torso-bend floors follow the observed
    (or support-corrected) pose instead of demanding an upright 145° angle that
    prone/supported exercises cannot and should not satisfy.
    """
    if signed and margin != 0.:
        raise ValueError("signed anatomy constraints require the exact unsoftened boundary")
    index = {name: i for i, name in enumerate(names)}
    rows, labels = [], []
    reference_points = None
    if reference is not None:
        reference_points = np.asarray(reference, dtype=float)
        if reference_points.shape != np.asarray(points, dtype=float).shape:
            reference_points = None

    def add(label, value):
        labels.append(label)
        if signed:
            # Positive means violated; negative retains genuine clearance.
            # Clipping here destroys boundary normals for hard restoration.
            rows.append(value)
            return
        bounded = value + margin
        if margin > 0.:
            # Fitting needs a continuous derivative at its safety boundary.
            # A sharp hinge there gives incompatible one-sided derivatives
            # when several rotations jointly change an attachment. Validation
            # (margin=0) keeps the exact original violation threshold.
            rows.append(np.where(bounded <= -margin, 0.,
                                 np.where(bounded >= margin, bounded,
                                          (bounded + margin)**2/(4.*margin))))
        else:
            rows.append(np.maximum(bounded, 0.))

    def point(name):
        return points[:, index[name]]

    def reference_point(name):
        return reference_points[:, index[name]]

    from .smpl_joint_names import SMPL_JOINT_NAMES, SMPL_JOINT_PARENTS
    lengths = {}
    for name, parent in ([] if pose_only else zip(SMPL_JOINT_NAMES, SMPL_JOINT_PARENTS)):
        if parent < 0 or name not in index or SMPL_JOINT_NAMES[parent] not in index:
            continue
        lengths[name] = np.linalg.norm(point(name)-point(SMPL_JOINT_NAMES[parent]), axis=-1)
        add('anatomy_degenerate_bone:'+name, .001-lengths[name])
    for name in lengths:
        other = name.replace('left_', 'right_', 1)
        if not name.startswith('left_') or other not in lengths:
            continue
        mean = (lengths[name]+lengths[other])*.5
        add('anatomy_bilateral_proportions:'+name,
            abs(lengths[name]-lengths[other])/np.maximum(mean, 1e-9)-.05)
    # Broad proportions for this generic display rig. Bilateral agreement
    # alone would also accept two equally stretched forearms or shins.
    for side in ('left', 'right'):
        for child, base, low, high in [('elbow', 'knee', .4, 1.2),
                                        ('wrist', 'elbow', .55, 1.25),
                                        ('ankle', 'knee', .65, 1.4),
                                        ('foot', 'ankle', .15, .65)]:
            a, b = side+'_'+child, side+'_'+base
            if a in lengths and b in lengths:
                ratio = lengths[a]/np.maximum(lengths[b], 1e-9)
                add('anatomy_segment_proportion:'+a, np.maximum(low-ratio, ratio-high))
    for a, b, center in [('left_hip', 'right_hip', 'pelvis'),
                          ('left_collar', 'right_collar', 'spine3'),
                          ('left_collar', 'right_collar', 'neck')]:
        if pose_only and center != 'neck':
            continue
        if not all(n in index for n in (a, b, center)):
            continue
        span = point(b)-point(a)
        width = np.linalg.norm(span, axis=-1)
        displacement = point(center)-(point(a)+point(b))*.5
        add('anatomy_socket_alignment:'+center,
            abs(np.sum(displacement*span, axis=-1))/np.maximum(width**2, 1e-9)-SOCKET_ALIGNMENT_MAX_LATERAL_RATIO)
    chain = ['pelvis', 'spine1', 'spine2', 'spine3', 'neck']
    if all(n in index for n in chain):
        if all(n in index for n in ('left_hip', 'right_hip')):
            hips = (point('left_hip')+point('right_hip'))*.5
            if reference_points is not None:
                ref_hips = (reference_point('left_hip')+reference_point('right_hip'))*.5
                spine_floor = torso_bend_floor(ref_hips, reference_point('spine1'), reference_point('neck'))
            else:
                spine_floor = torso_bend_floor(hips, point('spine1'), point('neck'), source_conditioned=False)
            add('anatomy_torso_bend:spine1', spine_floor - angles(hips, point('spine1'), point('neck')))
        if all(n in index for n in ('left_collar', 'right_collar', 'left_shoulder', 'right_shoulder')):
            collars = (point('left_collar')+point('right_collar'))*.5
            shoulders = (point('left_shoulder')+point('right_shoulder'))*.5
            neck_axis = point('neck')-point('spine3')
            collar_axis = collars-point('spine3')
            cosine = np.sum(neck_axis*collar_axis, axis=-1)/np.maximum(
                np.linalg.norm(neck_axis, axis=-1)*np.linalg.norm(collar_axis, axis=-1), 1e-9)
            add('anatomy_chest_attachment:neck', np.cos(CHEST_ATTACHMENT_MAX_ANGLE_RADIANS)-cosine)
            progress = np.sum((shoulders-point('spine3'))*neck_axis, axis=-1)/np.maximum(np.sum(neck_axis**2, axis=-1), 1e-9)
            add('anatomy_chest_attachment:shoulders', np.maximum(.35-progress, progress-1.25))
            if all(n in index for n in ('left_hip', 'right_hip')):
                if reference_points is not None:
                    ref_hips = (reference_point('left_hip')+reference_point('right_hip'))*.5
                    ref_shoulders = (reference_point('left_shoulder')+reference_point('right_shoulder'))*.5
                    shoulder_floor = torso_bend_floor(ref_hips, reference_point('spine1'), ref_shoulders)
                else:
                    shoulder_floor = torso_bend_floor(hips, point('spine1'), shoulders, source_conditioned=False)
                add('anatomy_torso_bend:shoulders',
                    shoulder_floor - angles(hips, point('spine1'), shoulders))
        axis = point('neck')-point('pelvis')
        height = np.linalg.norm(axis, axis=-1)
        direction = axis/np.maximum(height[:, None], 1e-9)
        for name in chain[1:-1]:
            delta = point(name)-point('pelvis')
            progress = np.sum(delta*direction, axis=-1)
            deviation = np.linalg.norm(delta-progress[:, None]*direction, axis=-1)
            add('anatomy_spine_deviation:'+name, deviation/np.maximum(height, 1e-9)-.15)
        for a, b in zip(chain, chain[1:]):
            segment = point(b)-point(a)
            cosine = np.sum(segment*direction, axis=-1)/np.maximum(np.linalg.norm(segment, axis=-1), 1e-9)
            add('anatomy_spine_fold:'+b, np.cos(np.deg2rad(60.))-cosine)
        if 'head' in index:
            # Neck direction is relative to the upper chest, never world-up.
            value = angles(point('spine3'), point('neck'), point('head'))
            add('anatomy_neck_fold:head', np.deg2rad(95.)-value)
    for side in ('left', 'right'):
        for a, b, c in [('hip', 'knee', 'ankle'), ('shoulder', 'elbow', 'wrist')]:
            joints = [side+'_'+n for n in (a, b, c)]
            if all(n in index for n in joints):
                add('anatomy_hinge_collapse:'+joints[1],
                    np.deg2rad(15.)-angles(*(point(n) for n in joints)))
    return (np.stack(rows, axis=1) if rows else np.empty((len(points), 0))), labels


def source_hinge_direction_authority(payload, names):
    """Only explicit, identity-bound observation vetoes qualify 3D direction.

    Scalar joint angles, lengths and physical anatomy remain independent.
    Rejected exposure joins qualify both adjacent reference samples; dense
    consumers combine the same endpoint authority without inventing contacts.
    """
    frames = payload.get('frames') or []
    authority = np.ones((len(frames), len(names)), dtype=bool)
    retained = payload.get('sourcePoseCameraReference') or {}
    source = retained.get('sourcePose') or {}
    vetoes = (source.get('sourcePoseEvidenceAudit') or {}).get('observationVetoes') or []
    if not vetoes:
        return authority
    from .contact_constraints import _foot_patch_times_in_parent_clock, _source_timeline_mapping_for_payload
    from .pose_fidelity import _bilateral_name, source_pose_reference_for_motion
    mapping = _source_timeline_mapping_for_payload(payload)
    times = np.asarray([frame.get('sourceTimeSec', np.nan) for frame in frames], dtype=float)
    if mapping is None or not np.isfinite(times).all() or np.any(np.diff(times) < 0):
        raise ValueError('Rejected source direction requires verified exposure joins')
    assignment = (retained.get('camera') or {}).get('bilateralAssignment')
    if assignment not in {'identity', 'swapped'}:
        raise ValueError('Rejected source direction requires verified bilateral identity')
    window = source_pose_reference_for_motion(source, payload, include_adjacent_boundary_evidence=True)
    if window.get('sourcePoseTimelineError'):
        raise ValueError('Rejected source direction timeline unavailable')
    selected_exposures = {float(frame['sourceTimeSec']) for frame in window.get('frames', [])}
    for veto in vetoes:
        sample = veto.get('sourcePoseSampleIndex')
        joint = veto.get('jointName')
        if (veto.get('sourceVideoSha256') != source.get('sourceVideoSha256')
                or not veto.get('reviewAuthority') or not isinstance(sample, int)
                or not 0 <= sample < len(source.get('frames', []))):
            raise ValueError('Rejected source direction identity mismatch')
        observed = source['frames'][sample]
        if (observed.get('sourceTimeSec') != veto.get('sourceTimeSec')
                or observed.get('jointConfidence', {}).get(joint) != 0.):
            raise ValueError('Rejected source direction observation mismatch')
        joined = _foot_patch_times_in_parent_clock(
            payload.get('sourceFootSupportEvidence') or {}, mapping, [veto['sourceTimeSec']])
        if joined is None:
            raise ValueError('Rejected source direction exposure unavailable')
        if float(joined[0]) not in selected_exposures:
            continue
        name = _bilateral_name(joint, swap=assignment == 'swapped')
        if name not in names or not len(times):
            continue
        right = min(int(np.searchsorted(times, joined[0], side='left')), len(times)-1)
        left = max(0, right-1) if times[right] > joined[0] else right
        authority[[left, right], names.index(name)] = False
    return authority


def foot_direction_mask(authority, names):
    """An ankle-to-foot direction needs both constituent observations."""
    return np.column_stack([np.all(np.asarray(authority)[:, [names.index(side+'_ankle'),
                                                            names.index(side+'_foot')]], axis=1)
                            for side in ('left', 'right')])


def hinge_direction_mask(authority, names):
    """Constituent-joint authority for existing hinge specifications."""
    specs = [spec for spec in ARTICULATIONS if spec[0].endswith(('_knee', '_elbow'))]
    return np.stack([np.all(authority[:, [names.index(n) for n in (a, b, c)]], axis=1)
                     for _, a, b, c, _ in specs], axis=1)


class PreparedHingeContext:
    """One bounded grid cache, invalidated by exact immutable-context content."""

    def __init__(self):
        self.identity = None
        self.blocks = {}

    def bind(self, names, reference, fps, authority):
        names = tuple(names)
        old = self.identity
        if old is None or not (
                old[0] == names and old[2] == fps
                and np.array_equal(old[1], reference)
                and ((old[3] is None and authority is None) or
                     (old[3] is not None and authority is not None
                      and np.array_equal(old[3], authority)))):
            self.identity = (names, np.asarray(reference).copy(), fps,
                             None if authority is None else np.asarray(authority).copy())
            self.blocks.clear()
            self.source_frames = None


def _hinge_body_frame(frame, label):
    """Knees are read in the pelvis frame; the chest twisting relative to the
    pelvis (which a symmetric torso removes) is not a knee bend-plane change."""
    from .structural_refinement import _body_local_frame
    return _body_local_frame(frame, pelvis_lateral=label.endswith('_knee'))


def hinge_direction_events(points, names, reference, *, fps=30., direction_authority=None,
                           constraint_out=None, prepared=None, sample_indices=None):
    """Preserve reliable observed knee bend planes as well as hinge branches."""
    index = {name: i for i, name in enumerate(names)}
    events = []
    from .models import MotionFrame
    from .structural_refinement import (
        _body_local_frame, _local_hinge_bend, _source_branch_is_temporally_supported,
        _transport_hinge_bend,
    )
    if prepared is not None:
        prepared.bind(names, reference, fps, direction_authority)
    if prepared is not None and prepared.source_frames is not None:
        source_frames, source_body = prepared.source_frames, prepared.source_body
    else:
        source_frames=[MotionFrame(i/fps,dict(zip(names,map(tuple,f)))) for i,f in enumerate(reference)]
        source_body = [_body_local_frame(frame) for frame in source_frames]
        if prepared is not None:
            prepared.source_frames, prepared.source_body = source_frames, source_body
    # Missing source bases permit candidate-torso fallback: do not claim
    # triple-local reuse for that branch.
    if any(body is None for body in source_body):
        prepared = None
    if sample_indices is not None:
        sample_indices = np.asarray(sample_indices, dtype=int)
        hinge_specs = [
            spec for spec in ARTICULATIONS
            if spec[0].endswith(('_knee', '_elbow')) and all(n in index for n in spec[1:4])
        ]
        if (prepared is None or prepared.source_frames is None
                or not all(spec[0] in prepared.blocks for spec in hinge_specs)):
            raise ValueError("sample_indices requires a bound, populated PreparedHingeContext")
        target_frames = {}
        sub_ref = reference[sample_indices]
        sub_auth = None if direction_authority is None else np.asarray(direction_authority)[sample_indices]
        for label, a, h, b, tolerance in hinge_specs:
            block = prepared.blocks[label]
            source_track = block["source"]
            reliable = (np.sin(angles(*(sub_ref[:, index[n]] for n in (a, h, b)))) > np.sin(np.deg2rad(15.))) & (
                np.sin(angles(*(points[:, index[n]] for n in (a, h, b)))) > np.sin(np.deg2rad(15.)))
            if sub_auth is not None:
                reliable &= np.all(sub_auth[:, [index[n] for n in (a, h, b)]], axis=1)
            out_margins = np.full(len(sample_indices), np.pi)
            for pos, frame in enumerate(sample_indices):
                frame = int(frame)
                if not reliable[pos] or source_track[frame] is None or not block["support"][frame]:
                    continue
                if frame not in target_frames:
                    target_frames[frame] = MotionFrame(
                        frame / fps, dict(zip(names, map(tuple, points[pos]))))
                proposed_bend = _local_hinge_bend(
                    target_frames[frame], a, h, b,
                    body=_hinge_body_frame(target_frames[frame], label))
                source_bend = source_track[frame]
                if proposed_bend is None:
                    continue
                transported = _transport_hinge_bend(source_bend[1], source_bend[0], proposed_bend[0])
                cosine = float(np.clip(np.dot(transported, proposed_bend[1]), -1., 1.))
                out_margins[pos] = (np.deg2rad(tolerance) if label.endswith('_knee')
                                    else np.pi / 2.) - np.arccos(cosine)
            if constraint_out is not None:
                constraint_out['repair_hinge_direction:' + label] = out_margins
        return events
    # Construct only frames whose candidate bend is actually consumed. A color
    # probe often changes few triples; unreliable/source-unsupported rows use
    # the sentinel and need no candidate geometry. Keep the complete frame for
    # the missing-source-basis fallback (which may read the candidate torso).
    target_frames = {}
    # One shared torso frame per row: the candidate may legitimately differ in
    # torso/arm placement from the source (e.g. an initializer baseline), which
    # must not be reported as a knee-plane change. Limb directions still come
    # from each pose, so genuine torso-relative bend motion remains detectable.
    for label,a,h,b,tolerance in ARTICULATIONS:
        if not label.endswith(('_knee','_elbow')) or not all(n in index for n in (a,h,b)):
            continue
        block = None if prepared is None else prepared.blocks.get(label)
        if block is None:
            source_track=[_local_hinge_bend(f,a,h,b,body=_hinge_body_frame(f,label))
                          for f in source_frames]
            support = np.array([
                value is not None and _source_branch_is_temporally_supported(
                    source_track, i, max(1, round(fps*.1)))
                for i, value in enumerate(source_track)])
            block = dict(source=source_track, support=support, previous=None,
                         proposed=[None]*len(points), margins=np.full(len(points), np.pi),
                         events=[[] for _ in points])
            if prepared is not None:
                prepared.blocks[label] = block
        source_track = block["source"]
        selected = points[:, [index[n] for n in (a, h, b)]]
        changed = (np.ones(len(points), bool) if block["previous"] is None else
                   np.any(selected != block["previous"], axis=(1, 2)))
        proposed_track = block["proposed"]
        block["previous"] = selected.copy()
        reliable=(np.sin(angles(*(reference[:,index[n]] for n in (a,h,b))))>np.sin(np.deg2rad(15.))) & (
            np.sin(angles(*(points[:,index[n]] for n in (a,h,b))))>np.sin(np.deg2rad(15.)))
        if direction_authority is not None:
            reliable &= np.all(np.asarray(direction_authority)[:, [index[n] for n in (a, h, b)]], axis=1)
        margins = block["margins"]
        for frame in np.flatnonzero(changed):
            margins[frame] = np.pi
            row_events = block["events"][frame] = []
            if not reliable[frame]:
                continue
            if source_track[frame] is None or not block["support"][frame]:
                continue
            if frame not in target_frames:
                target_frames[frame] = MotionFrame(
                    frame/fps, dict(zip(names, map(tuple, points[frame]))))
            # Each pose is read in its own frame: a legitimate torso
            # re-alignment (e.g. the world-axis canonicalization) rotates the
            # legs with it and must not register as a knee bend-plane change.
            proposed_track[frame] = _local_hinge_bend(
                target_frames[frame], a, h, b, body=_hinge_body_frame(target_frames[frame], label))
            source_bend,proposed_bend=source_track[frame],proposed_track[frame]
            if source_bend is None or proposed_bend is None or not block["support"][frame]:
                continue
            transported=_transport_hinge_bend(source_bend[1],source_bend[0],proposed_bend[0])
            cosine = float(np.clip(np.dot(transported, proposed_bend[1]), -1., 1.))
            margins[frame] = (np.deg2rad(tolerance) if label.endswith('_knee')
                              else np.pi/2.) - np.arccos(cosine)
            if label.endswith('_knee') and cosine < np.cos(np.deg2rad(tolerance)):
                row_events.append({'reason': 'repair_hinge_direction_distortion',
                               'joint': label, 'frameIndex': int(frame),
                               'changeDegrees': float(np.rad2deg(np.arccos(cosine))),
                               'toleranceDegrees': float(tolerance)})
            if cosine < 0.:
                row_events.append({'reason':'repair_hinge_branch_flip','joint':label,'frameIndex':int(frame)})
        events.extend(dict(event) for row in block["events"] for event in row)
        if constraint_out is not None:
            constraint_out['repair_hinge_direction:' + label] = margins.copy()
    return events


def articulation_repair_margins(points, names, reference):
    """Signed margins of the immutable repair budget, in degrees.

    These are the final validator's bounds, not the tighter initializer search
    envelope and not a reconstructed 3-D target to be made exact.
    """
    index = {name: i for i, name in enumerate(names)}
    result = {}
    for label, parent, joint, child, tolerance in ARTICULATIONS:
        if not all(name in index for name in (parent, joint, child)):
            continue
        columns = [index[name] for name in (parent, joint, child)]
        values = np.rad2deg(angles(*(points[:, i] for i in columns)))
        baseline = np.rad2deg(angles(*(reference[:, i] for i in columns)))
        result[label] = tolerance + .25 - np.abs(values-baseline)
    return result


def validate_physical_motion(
    points,
    names,
    *,
    reference=None,
    anatomy_reference=None,
    fps=30.,
    support_mask=None,
    direction_authority=None,
    signed_margins_out=None,
    _prepared_hinge=None,
):
    """Evaluate final coordinates, independently of optimizer success/cost."""
    if not np.isfinite(points).all():
        return {"passed": False, "reasons": ['nonfinite_pose'], "events": [{'reason': 'nonfinite_pose'}]}
    index = {name: i for i, name in enumerate(names)}
    scale = body_scale(reference if reference is not None else points, names)
    events = []
    structure, labels = anatomical_structure_residuals(
        points, names,
        reference=reference if anatomy_reference is None else anatomy_reference,
        signed=signed_margins_out is not None,
    )
    if signed_margins_out is not None:
        for column, label in enumerate(labels):
            signed_margins_out[label] = 1e-6 - structure[:, column]
    for frame, column in np.argwhere(structure > 1e-6):
        reason, joint = labels[column].split(':', 1)
        events.append({'reason': reason, 'joint': joint, 'frameIndex': int(frame)})
    # A malformed source must not authorize changing proportions over time.
    from .smpl_joint_names import SMPL_JOINT_NAMES, SMPL_JOINT_PARENTS
    for name, parent in zip(SMPL_JOINT_NAMES, SMPL_JOINT_PARENTS):
        if parent < 0 or name not in index or SMPL_JOINT_NAMES[parent] not in index:
            continue
        lengths = np.linalg.norm(points[:, index[name]]-points[:, index[SMPL_JOINT_NAMES[parent]]], axis=-1)
        median = float(np.median(lengths))
        margin = max(.005, median*.015) - abs(lengths-median)
        if signed_margins_out is not None:
            signed_margins_out[f'anatomy_bone_length_variation:{name}'] = margin
        for frame in np.flatnonzero(margin < 0.):
            events.append({'reason': 'anatomy_bone_length_variation', 'joint': name, 'frameIndex': int(frame)})
    # Girdle span rigidity: see SPAN_TOLERANCE_RATIO for the tolerance basis.
    for label, (deviation, median) in span_rigidity_violations(points, names).items():
        margin = max(SPAN_TOLERANCE_METERS, median*SPAN_TOLERANCE_RATIO) - deviation
        if signed_margins_out is not None:
            signed_margins_out[f'anatomy_span_variation:{label}'] = margin
        for frame in np.flatnonzero(margin < 0.):
            events.append({'reason': 'anatomy_span_variation', 'span': label,
                           'frameIndex': int(frame), 'deviationMeters': float(deviation[frame])})
    if reference is not None:
        events.extend(hinge_direction_events(
            points, names, reference, fps=fps, direction_authority=direction_authority,
            constraint_out=signed_margins_out, prepared=_prepared_hinge))
        for a,b in body_bones(names):
            lengths=np.linalg.norm(reference[:,a]-reference[:,b],axis=1)
            changes=np.abs(np.linalg.norm(points[:,a]-points[:,b],axis=1)-lengths)
            for frame in np.flatnonzero(changes>np.maximum(.005,lengths*.015)):
                events.append({'reason':'repair_bone_length_distortion','bone':names[a]+':'+names[b],
                               'frameIndex':int(frame),'changeMeters':float(changes[frame])})
        source_head = body_local_head_direction(reference, names)
        output_head = body_local_head_direction(points, names)
        if source_head is not None and output_head is not None:
            changes = np.rad2deg(np.arccos(np.clip(np.sum(source_head * output_head, axis=1), -1., 1.)))
            if signed_margins_out is not None:
                signed_margins_out['repair_head_articulation_distortion:head'] = 15.25 - changes
            # Source-relative repair budget, not an absolute human neck limit.
            for frame in np.flatnonzero(changes > 15.25):
                events.append({'reason': 'repair_head_articulation_distortion', 'joint': 'head',
                               'frameIndex': int(frame), 'changeDegrees': float(changes[frame])})
    repair_margins = (articulation_repair_margins(points, names, reference)
                      if reference is not None else {})
    for label, parent, joint, child, tolerance in ARTICULATIONS:
        if not all(n in index for n in (parent, joint, child)):
            continue
        cols = [index[n] for n in (parent, joint, child)]
        values = np.rad2deg(angles(*(points[:, i] for i in cols)))
        if label.endswith('_ankle'):
            # Conservative repair policy: extreme collapse is never auto-approved.
            if signed_margins_out is not None:
                signed_margins_out[f'ankle_collapse:{label}'] = np.minimum(
                    values - 35., 165. - values)
            bad = (values < 35.) | (values > 165.)
            for frame in np.flatnonzero(bad):
                events.append({'reason': 'ankle_collapse', 'joint': label, 'frameIndex': int(frame), 'degrees': float(values[frame])})
        if reference is not None:
            baseline = np.rad2deg(angles(*(reference[:, i] for i in cols)))
            if signed_margins_out is not None:
                signed_margins_out[f'repair_articulation_distortion:{label}'] = repair_margins[label]
            for frame in np.flatnonzero(repair_margins[label] < 0.):
                events.append({'reason': 'repair_articulation_distortion', 'joint': label, 'frameIndex': int(frame), 'changeDegrees': float(values[frame]-baseline[frame])})
    clearances, labels = collision_clearances(points, names, scale)
    if signed_margins_out is not None:
        for column, label in enumerate(labels):
            signed_margins_out[f'body_self_intersection:{label}'] = clearances[:, column] + .003
    for frame, pair in np.argwhere(clearances < -.003):
        events.append({'reason': 'body_self_intersection', 'pair': labels[pair], 'frameIndex': int(frame), 'penetrationMeters': float(-clearances[frame, pair])})
    balance, outside = support_balance(points, names, fps, support_mask)
    # Dynamic support uncertainty must not block or drive motion repair.
    balance['advisoryWarning'] = bool(np.any(outside > .12*scale))
    balance['advisoryOnly'] = True
    physical_events = [event for event in events
                       if event['reason'] not in SOURCE_RELATIVE_REPAIR_REASONS]
    return {'passed': not physical_events,
            'reasons': sorted({e['reason'] for e in physical_events}),
            'sourceDeviationReasons': sorted({
                e['reason'] for e in events
                if e['reason'] in SOURCE_RELATIVE_REPAIR_REASONS}),
            'events': events, 'balance': balance, 'collisionModel': 'inner_capsules',
            'sourceDeviationEvents': [
                event for event in events
                if event['reason'] in SOURCE_RELATIVE_REPAIR_REASONS],
            'policy': 'whole_body_repair_v5_anatomical_structure'}


def _joint_array_from_frames(frames, key, names):
    if not all(isinstance(frame.get(key), dict) and all(n in frame[key] for n in names)
               for frame in frames):
        return None
    try:
        points = np.asarray([[frame[key][n] for n in names] for frame in frames], dtype=float)
    except (TypeError, ValueError):
        return None
    return points if points.shape == (len(frames), len(names), 3) and np.isfinite(points).all() else None


def anatomical_reference_is_usable(points, names, *, reference=None):
    """True when a stored source-repair pose may still authorise output checks."""
    from .anatomical_repair import repair_residuals

    if points is None or not np.isfinite(points).all():
        return False
    residuals, labels = (repair_residuals(points, names) if reference is None else
                         repair_residuals(points, names, reference=reference))
    if residuals.size == 0 or not np.any(residuals > 1e-6):
        return True
    leftover = residuals.max(axis=0)
    for value, label in zip(leftover, labels):
        if value <= 1e-6:
            continue
        if not str(label).startswith('anatomy_span_variation:'):
            return False
        if float(value) > ANATOMICAL_REFERENCE_SPAN_LEFTOVER_METERS:
            return False
    return True



def source_articulation_reference_field(frames):
    """Select immutable/contact-conditioned angular authority, never support output."""
    for field in ('controlledArticulationReferenceJoints', 'controlledSourceJoints', 'sourceJoints'):
        if any(field in frame for frame in frames):
            return field
    return 'joints'


def immutable_articulation_context(payload, names):
    """Carry final-playback reference identity into a numerical owner unchanged."""
    frames = payload.get('frames') or []
    field = source_articulation_reference_field(frames)
    reference = _joint_array_from_frames(frames, field, names)
    if reference is None or not np.isfinite(reference).all():
        raise ValueError('immutable articulation reference unavailable')
    anatomy = reference.copy()
    if payload.get('anatomicalSourceRepair'):
        anatomy = np.asarray([
            [frame.get('correctedAnatomicalReferenceJoints', frame[field])[name]
             for name in names] for frame in frames], dtype=float)
    return dict(reference=reference, anatomyReference=anatomy,
                directionAuthority=source_hinge_direction_authority(payload, names),
                sourceField=field)


def physical_metrics_from_payload(payload):
    frames = payload.get('frames') or []
    names = payload.get('jointNames') or []
    names = [n for n in names if all(n in f.get('joints', {}) for f in frames)]
    if not frames or not names:
        return {'passed': False, 'reasons': ['physical_pose_unavailable'], 'events': []}
    points = np.asarray([[f['joints'][n] for n in names] for f in frames], dtype=float)
    reference = None
    if all(all(n in f.get('sourceJoints', {}) for n in names) for f in frames):
        reference = np.asarray([[f['sourceJoints'][n] for n in names] for f in frames], dtype=float)
    anatomy_reference = reference
    fixed_rig = payload.get('fixedRig')
    if fixed_rig:
        if _joint_array_from_frames(frames, 'controlledSourceJoints', names) is None:
            return {'passed':False,'reasons':['fixed_rig_reference_unavailable'],'events':[]}
        field = source_articulation_reference_field(frames)
        reference = _joint_array_from_frames(frames, field, names)
        if reference is None:
            return {'passed': False, 'reasons': ['fixed_rig_reference_unavailable'], 'events': []}
        anatomy_reference = reference
        if payload.get('anatomicalSourceRepair'):
            corrected = _joint_array_from_frames(frames, 'correctedAnatomicalReferenceJoints', names)
            if corrected is None:
                return {'passed': False, 'reasons': ['anatomical_reference_unavailable'], 'events': []}
            if not anatomical_reference_is_usable(corrected, names):
                return {'passed': False, 'reasons': ['anatomical_reference_invalid'],
                        'events': [{'reason': 'anatomical_reference_invalid'}]}
            anatomy_reference = corrected
    # Support geometry is validated on the actual stored/dense candidate by
    # playback. Its placement target must not replace source anatomy bounds.
    supported={side:np.zeros(len(frames),dtype=bool) for side in ('left','right')}
    other_support=False
    from .contact_constraints import motion_space_support_evidence
    for contact in motion_support_contacts(motion_space_support_evidence(payload)):
        name=str(contact.get('jointName',''))
        side=name.split('_')[0]
        if side in supported and name.endswith(('_foot','_ankle')):
            if contact.get('contactState')=='full_sole':
                start,end=contact_frame_bounds(contact,len(frames))
                supported[side][start:end+1]=True
        elif name:
            other_support=True
    support_mask=supported['left'] & supported['right']
    if other_support:
        support_mask[:]=False
    report=validate_physical_motion(points, names, reference=reference, anatomy_reference=anatomy_reference,
                                   fps=float(payload.get('fps') or 30.),support_mask=support_mask,
                                   direction_authority=source_hinge_direction_authority(payload, names))
    if not fixed_rig:
        # Raw SMPL spans jitter with occlusion; only the calibrated fixed rig
        # owns a girdle width it must keep stable across frames.
        report['events']=[e for e in report['events'] if e['reason']!='anatomy_span_variation']
        report['reasons']=sorted({e['reason'] for e in report['events']})
        report['passed']=not report['events']
    if fixed_rig:
        # Calibrated rig lengths replace noisy source lengths, but every other
        # anatomical constraint and the actual interpolated playback still apply.
        report['events']=[e for e in report['events'] if e['reason']!='repair_bone_length_distortion']
        report['sourceDeviationEvents'] = [
            event for event in report['events']
            if event['reason'] in SOURCE_RELATIVE_REPAIR_REASONS]
        from .controlled_motion import intentional_open_loop_seam
        from .rig_playback import validate_rig_playback
        open_seam = intentional_open_loop_seam(payload)
        # Intentional open seams already labeled requires_cycle_repair. Evaluate
        # playback without cyclic wrap so the known seam gap does not invent
        # mid-wrap physics failures, and do not re-reject as unsafe_loop_transition.
        playback_payload = payload
        if open_seam:
            loop = dict(payload.get('loop') or {})
            loop['enabled'] = False
            playback_payload = {**payload, 'loop': loop}
        playback = validate_rig_playback(playback_payload)
        if open_seam:
            playback = {**playback, 'openLoopSeam': True}
        report['rigPlayback']=playback
        if not playback['passed']:
            report['events'].append({'reason':'fixed_rig_playback_invalid'})
        if ((payload.get('loop') or {}).get('enabled') and not playback['seamContinuous']
                and not open_seam):
            report['events'].append({'reason':'unsafe_loop_transition'})
        admission_events = [
            event for event in report['events']
            if event['reason'] not in SOURCE_RELATIVE_REPAIR_REASONS]
        report['reasons']=sorted({e['reason'] for e in admission_events})
        report['passed']=not admission_events
    return report


def source_articulation_fit_bounds(reference_angles, specs, *, global_reference_angles=None):
    """Fit within both phase allowance and the existing final knee envelope."""
    from .structural_refinement import SOURCE_ARTICULATION_FIT_ALLOWANCE_DEGREES

    reference_angles = np.asarray(reference_angles, dtype=float)
    global_angles = (reference_angles if global_reference_angles is None
                     else np.asarray(global_reference_angles, dtype=float))
    tolerance = np.deg2rad([min(tolerance, 10.) - .5 for _, _, tolerance in specs])
    low, high = reference_angles - tolerance, reference_angles + tolerance
    for column, (label, _, _) in enumerate(specs):
        if label.endswith('_knee'):
            allowance = np.deg2rad(SOURCE_ARTICULATION_FIT_ALLOWANCE_DEGREES)
            low[:, column] = np.maximum(low[:, column], global_angles[:, column].min() - allowance)
            high[:, column] = np.minimum(high[:, column], global_angles[:, column].max() + allowance)
    return low, high
