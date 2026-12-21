"""Independent, conservative checks on completed joint trajectories.

These are repair/acceptance limits, not a clinical range-of-motion database.
Capsules are inner collision proxies, not an exact triangle-mesh collision test.
The support calculation is a reduced COM model without external equipment mass
or angular momentum; it reports review evidence, never a physics certificate.
"""
from __future__ import annotations

from .anatomy_constraints import (
    ARTICULATIONS, CHEST_ATTACHMENT_MAX_ANGLE_RADIANS, SOCKET_ALIGNMENT_MAX_LATERAL_RATIO,
    SOURCE_RELATIVE_REPAIR_REASONS, SPAN_JOINT_PAIRS, SPAN_TOLERANCE_METERS, SPAN_TOLERANCE_RATIO,
    _hinge_body_frame, _joint_array_from_frames, anatomical_structure_residuals, angles,
    articulation_repair_margins, body_bones, body_center_of_mass, body_scale, collision_clearances,
    collision_specs, hinge_direction_events, immutable_articulation_context, segment_distance,
    source_articulation_reference_field, source_hinge_direction_authority, span_rigidity_violations,
    support_balance, torso_bend_floor, validate_physical_motion,
)

import numpy as np

from .contact_exposures import contact_frame_bounds
from .support_contacts import motion_support_contacts
from .motion_metrics import body_local_head_direction


# Leave a little room beneath the hard playback boundary so the fitter does
# not land on a numerically fragile span near-miss.
SPAN_FIT_ACTIVATION_FRACTION = .8
# A reported anatomical repair can leave a millimetre of girdle leftover
# against the 30 mm span cap. That must not void an otherwise legal output.
ANATOMICAL_REFERENCE_SPAN_LEFTOVER_METERS = .002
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
    from .support_contacts import motion_space_support_evidence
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
