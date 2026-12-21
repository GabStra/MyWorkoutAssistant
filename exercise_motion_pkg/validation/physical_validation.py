"""Independent, conservative checks on completed joint trajectories.

These are repair/acceptance limits, not a clinical range-of-motion database.
Capsules are inner collision proxies, not an exact triangle-mesh collision test.
The support calculation is a reduced COM model without external equipment mass
or angular momentum; it reports review evidence, never a physics certificate.
"""
from __future__ import annotations

from exercise_motion_pkg.anatomy_constraints import (
    ARTICULATIONS, CHEST_ATTACHMENT_MAX_ANGLE_RADIANS, SOCKET_ALIGNMENT_MAX_LATERAL_RATIO,
    SOURCE_RELATIVE_REPAIR_REASONS, SPAN_JOINT_PAIRS, SPAN_TOLERANCE_METERS, SPAN_TOLERANCE_RATIO,
    _hinge_body_frame, _joint_array_from_frames, anatomical_structure_residuals, angles,
    articulation_repair_margins, body_bones, body_center_of_mass, body_scale, collision_clearances,
    collision_specs, hinge_direction_events, immutable_articulation_context, segment_distance,
    source_articulation_reference_field, source_hinge_direction_authority, span_rigidity_violations,
    support_balance, torso_bend_floor, validate_physical_motion,
)

import numpy as np

from exercise_motion_pkg.fitting.anatomy.articulation_bounds import (
    SPAN_FIT_ACTIVATION_FRACTION, ANATOMICAL_REFERENCE_SPAN_LEFTOVER_METERS,
    span_rigidity_fit_residuals, source_hinge_angle_bounds, foot_direction_mask,
    hinge_direction_mask, PreparedHingeContext, anatomical_reference_is_usable,
    source_articulation_fit_bounds,
)
from exercise_motion_pkg.contact_exposures import contact_frame_bounds
from exercise_motion_pkg.support_contacts import motion_support_contacts
from exercise_motion_pkg.motion_metrics import body_local_head_direction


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
    from exercise_motion_pkg.support_contacts import motion_space_support_evidence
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
        from exercise_motion_pkg.contracts.articulation_limits import intentional_open_loop_seam
        from exercise_motion_pkg.rig_playback import validate_rig_playback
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
