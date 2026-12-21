"""Assess contact authority from verified source and trajectory evidence."""


def source_support_authority(payload, support_evidence, trajectory_evidence):
    """Separate verified support, unresolved required support, and N/A.

    An unknown contact state never creates a plant. Floor-contact mode alone
    does not imply stationary support (walking, rolling and gliding all use
    intermittent ground contact). Only timed observed stationary ground
    contacts or independently confirmed stationary body support authorize a
    planted-support claim.
    """
    from ...support_contacts import (
        is_observed_ground_contact, is_observed_support_contact, is_observed_nonfoot_support_contact,
        motion_support_contacts, nonfoot_support_source_bound,
    )
    from ...contact_exposures import is_stationary_contact
    from .support_claims import observed_body_support_contacts

    support_evidence = support_evidence if isinstance(support_evidence, dict) else {}
    body_support = support_evidence.get('bodySupport') or {}
    mode = str(payload.get('groundContactMode') or 'unknown').casefold()
    contacts = motion_support_contacts(support_evidence)
    def _is_xyz_anchor_contact(contact):
        if contact.get('verticalOnly') is True:
            return False
        if (contact.get('contactState') == 'toe_only'
                and contact.get('verticalOnly') is not False):
            return False
        return True
    observed_stationary_contacts = [
        contact for contact in contacts
        if is_stationary_contact(contact)
        and _is_xyz_anchor_contact(contact)
        and is_observed_ground_contact(contact, support_evidence)
    ]
    observed_stationary_support_contacts = [
        contact for contact in contacts
        if is_stationary_contact(contact)
        and _is_xyz_anchor_contact(contact)
        and is_observed_support_contact(contact, support_evidence)
    ]
    observed_non_ground_support_contacts = [
        contact for contact in observed_stationary_support_contacts
        if not is_observed_ground_contact(contact, support_evidence)
    ]
    # Body roles count only when the observation rows themselves verify the
    # exact source identity; a model-owned persistent anchor is not an extra
    # unobserved source fact.
    body_observation = support_evidence.get('bodySupportObservation') or {}
    verified_body_roles = (
        observed_body_support_contacts(body_observation)
        if nonfoot_support_source_bound(support_evidence) else set())
    # Ankle roles also require the canonical-pose-backed per-sample receipt;
    # a stale body-role summary plus old timeline rows cannot restore authority.
    verified_ankle_roles = {
        str(contact.get('jointName') or '')
        for contact in observed_stationary_support_contacts
        if str(contact.get('jointName') or '').endswith('_ankle')
        and is_observed_nonfoot_support_contact(contact, support_evidence)
    }
    verified_body_roles = {
        joint for joint in verified_body_roles if not joint.endswith('_ankle')
    } | verified_ankle_roles
    def source_verifies_body_anchor(joint):
        if joint in verified_body_roles:
            return True
        # Hand materialization uses the physical hand landmark when available,
        # while source contact rows are intentionally tracked at the wrist.
        if joint.endswith('_hand'):
            side = joint.rsplit('_', 1)[0]
            return f'{side}_wrist' in verified_body_roles
        return False

    nonfoot_limb_suffixes = ('_ankle', '_knee', '_wrist', '_hand')
    observed_nonfoot_body_roles = {
        joint for joint in (body_support.get('stationaryJoints') or [])
        if source_verifies_body_anchor(joint) and joint.endswith(nonfoot_limb_suffixes)
    }
    source_verified_body_joints = [
        joint for joint in (body_support.get('stationaryJoints') or [])
        if not joint.endswith(nonfoot_limb_suffixes) or source_verifies_body_anchor(joint)
    ]
    body_required = body_support.get('required') is True
    body_confirmed = (
        body_required and body_support.get('status') == 'confirmed'
        and bool(source_verified_body_joints)
    )
    required = bool(body_required or observed_stationary_support_contacts)
    if not required:
        observed_dynamic_ground_contacts = [
            contact for contact in contacts
            if (str(contact.get('contactMotion') or '').casefold()
                in {'sliding', 'rolling', 'moving'}
                or contact.get('allowSliding') is True)
            and is_observed_ground_contact(contact, support_evidence)
        ]
        unregistered_toe_only_contacts = [
            contact for contact in contacts
            if is_stationary_contact(contact)
            and contact.get('contactState') == 'toe_only'
            and contact.get('verticalOnly') is True
            and contact.get('_fitStationarityAuthority')
            == 'toe_only_height_without_scene_registered_material_anchor'
            and is_observed_ground_contact(contact, support_evidence)
        ]
        status = (
            'unresolved' if mode in {'continuous', 'intermittent'}
            and not observed_dynamic_ground_contacts
            else 'not_applicable'
        )
        reason = (
            'toe_only_without_scene_registration'
            if status == 'unresolved' and unregistered_toe_only_contacts
            else (
                'stationary_contact_evidence_unavailable'
                if status == 'unresolved'
                else 'no_stationary_support_claim_from_source_evidence'
            )
        )
        return {
            'required': False, 'status': status, 'passed': None,
            'reason': reason,
            'groundContactMode': mode,
            'observedContactCount': len(observed_stationary_contacts),
            'observedSupportContactCount': len(
                observed_stationary_support_contacts),
            'observedNonGroundSupportContactCount': len(
                observed_non_ground_support_contacts),
            'observedDynamicGroundContactCount': len(observed_dynamic_ground_contacts),
            'unregisteredStationaryToeContactCount': len(unregistered_toe_only_contacts),
        }

    reasons = []
    trajectory_evidence = trajectory_evidence if isinstance(
        trajectory_evidence, dict) else {}
    # Generic support anchors are preferred; retain the ground field fallback so
    # cached trajectory evidence from the ground-only policy still works.
    observed_anchors = int(trajectory_evidence.get('observedSupportAnchorSampleCount')
                           if trajectory_evidence.get('observedSupportAnchorSampleCount')
                           is not None else
                           (trajectory_evidence.get('observedGroundAnchorSampleCount') or 0))
    body_support_anchors = int(
        trajectory_evidence.get('observedBodySupportAnchorSampleCount') or 0)
    anchors = observed_anchors + body_support_anchors
    ground_anchors = int(
        trajectory_evidence.get('observedGroundAnchorSampleCount') or 0)
    support_anchor_confirmed = anchors > 0
    if not body_confirmed and not support_anchor_confirmed:
        reasons.append('observed_stationary_support_anchor_unavailable')
    camera_authority = trajectory_evidence.get('sourceCameraAuthority')
    # Camera and anchored-fit authority gate every observed non-foot support
    # role, not only the foot path; a confirmed body/ankle role must not
    # short-circuit trajectory proof.
    requires_source_proof = (
        support_anchor_confirmed
        or bool(observed_non_ground_support_contacts)
        or bool(observed_nonfoot_body_roles)
    )
    if requires_source_proof and camera_authority != 'retained_source_correction_camera':
        reasons.append('retained_source_camera_authority_unavailable')
    if requires_source_proof and trajectory_evidence.get('eligible') is not True:
        reasons.extend(trajectory_evidence.get('eligibilityReasons') or [
            'anchored_source_fit_validation_unavailable'])
    reasons = list(dict.fromkeys(reasons))
    passed = not reasons
    return {
        'required': True,
        'status': 'verified' if passed else 'unresolved',
        'passed': bool(passed),
        'reason': None if passed else 'required_support_validation_unresolved',
        'unresolvedReasons': reasons,
        'groundContactMode': mode,
        'observedContactCount': len(observed_stationary_contacts),
        'observedSupportContactCount': len(observed_stationary_support_contacts),
        'observedNonGroundSupportContactCount': len(
            observed_non_ground_support_contacts),
        'observedNonFootBodyRoleCount': len(observed_nonfoot_body_roles),
        'observedGroundAnchorSampleCount': ground_anchors,
        'observedSupportAnchorSampleCount': observed_anchors,
        'observedBodySupportAnchorSampleCount': body_support_anchors,
        'bodySupportConfirmed': bool(body_confirmed),
        'sourceCameraAuthority': camera_authority,
        'sourceToMotionSideMapping': trajectory_evidence.get(
            'sourceToMotionSideMapping') or {},
    }
