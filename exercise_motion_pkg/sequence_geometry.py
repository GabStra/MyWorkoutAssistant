"""Sequence geometry for exercise motion."""
from __future__ import annotations

import hashlib
import json
import numpy as np
from .contact_constraints import (
    contact_frame_bounds, is_stationary_contact, motion_space_support_evidence, motion_support_contacts,
)


def unit(values):
    return values / np.maximum(np.linalg.norm(values, axis=-1, keepdims=True), 1e-12)


def frame_basis(up, lateral):
    up = unit(up)
    side = lateral - up * np.sum(lateral * up, axis=-1, keepdims=True)
    degenerate = np.linalg.norm(side, axis=-1) < 1e-6
    if degenerate.any():
        fallback = np.eye(3)[np.argmin(np.abs(up[degenerate]), axis=-1)]
        side[degenerate] = fallback - up[degenerate] * np.sum(fallback * up[degenerate], axis=-1, keepdims=True)
    side = unit(side)
    return np.stack([side, up, unit(np.cross(side, up))], axis=-1)


def contact_mask(payload, names, count, *, support_evidence=None):
    pinned = np.zeros((count, len(names)), dtype=bool)
    if support_evidence is None:
        from .body_support_observation import materialize_stationary_sole_support
        support_evidence = materialize_stationary_sole_support(payload)
    for contact in motion_support_contacts(support_evidence):
        if contact.get('contactState') == 'heel_only':
            # Heel-only is not a pin in this shoe model. Skip it so other
            # observed plants can still constrain the retained interval.
            continue
        if (contact.get('verticalOnly') is True
                or (contact.get('contactState') == 'toe_only'
                    and contact.get('verticalOnly') is not False)):
            # Height-only contacts constrain the surface normal. They must not
            # become full XYZ pins in the sequence-wide tangential projector.
            continue
        if not is_stationary_contact(contact):
            continue
        name = str(contact.get('jointName', ''))
        if name not in names:
            continue
        start, end = contact_frame_bounds(contact, count)
        pinned[start:end+1, names.index(name)] = True
        # Preserve the legacy paired endpoint mask for full-sole contacts.
        # Native material fitting later removes the implicit ankle sibling
        # together with the raw foot pin, unless an independent ankle row owns it.
        if (contact.get('contactState') == 'full_sole'
                and name.endswith(('_ankle', '_foot'))):
            for part in ('ankle', 'foot'):
                sibling = name.split('_')[0]+'_'+part
                if sibling in names:
                    pinned[start:end+1, names.index(sibling)] = True
    return pinned


def _stance_intent(payload):
    """Read the explicit model stance intent without inferring it from source motion."""
    containers = [payload]
    for key in ('exerciseDefinition', 'exerciseMotionContract', 'motionContract',
                'sourceExerciseDefinition', 'actionDefinition'):
        value = payload.get(key)
        if isinstance(value, dict):
            containers.append(value)
    for container in containers:
        execution = container.get('canonicalExecution') or container.get('bilateralExecution')
        if isinstance(execution, dict) and execution.get('stance') is not None:
            return str(execution['stance']).casefold()
    return None


def _fit_scope_state_indices(evidence, count):
    """Map fit frames to native source states; invalid mappings stay unknown."""
    mapping = (evidence or {}).get('_fitFrameStateIndices')
    if not isinstance(mapping, (list, tuple)) or len(mapping) != count:
        return None
    result = []
    for value in mapping:
        try:
            value = int(value)
        except (TypeError, ValueError):
            value = -1
        result.append(value)
    return result


def canonical_stance_compatibility(payload, names=None, count=None, support_evidence=None):
    """Check whether a declared bilateral stationary stance fits the observed scope.

    The intent is a model target, not an observation. Only validated evidence
    that contradicts it inside the chosen native fit frames rejects execution.
    """
    intent = _stance_intent(payload)
    if intent != 'stationary_bilateral':
        return {'required': False, 'passed': True,
                'reason': 'inactive_no_stationary_bilateral_intent', 'stance': intent}
    if payload.get('groundContactMode') != 'continuous':
        return {'required': True, 'passed': False,
                'reason': 'stationary_stance_requires_continuous_ground_contact', 'stance': intent}
    names = list(payload.get('jointNames') or []) if names is None else list(names)
    if not {'left_foot', 'right_foot'}.issubset(names):
        return {'required': True, 'passed': False,
                'reason': 'stationary_stance_requires_both_foot_joints', 'stance': intent}
    count = len(payload.get('frames') or []) if count is None else int(count)
    evidence = (support_evidence if isinstance(support_evidence, dict)
                else motion_space_support_evidence(payload))
    from .body_support_observation import validated_body_support_answer
    observed = validated_body_support_answer(evidence.get('bodySupportObservation') or {})
    if observed is not None:
        for side in ('left', 'right'):
            surface = str(observed.get(f'{side}FootSurface') or '').casefold()
            if surface in {'raised_surface', 'none'}:
                return {'required': True, 'passed': False,
                        'reason': f'observed_{side}_foot_surface_{surface}',
                        'stance': intent}
    state_indices = _fit_scope_state_indices(evidence, count)
    patch_feet = (evidence.get('footPatchEvidence') or {}).get('feet') or {}
    for side in ('left', 'right'):
        states = (patch_feet.get(side) or {}).get('states')
        if not isinstance(states, (list, tuple)) or not states:
            continue
        indexes = state_indices if state_indices is not None else (
            list(range(count)) if len(states) == count else None)
        if indexes is None:
            continue
        if any(0 <= index < len(states)
               and str(states[index]).casefold() == 'airborne' for index in indexes):
            return {'required': True, 'passed': False,
                    'reason': f'known_{side}_airborne_in_fit_scope', 'stance': intent}
    # Material tracking retains its existing clock-bound source-readiness owner.
    return {'required': True, 'passed': True, 'reason': 'compatible', 'stance': intent}


def model_intent_contact_mask(payload, names, count, *, support_evidence=None):
    """Return model-declared stance pins, separate from observed contact facts.

    These pins have model-owned identity for the whole declared stance. Keep
    them out of ``stationary_contact_anchor_ids`` so source anchor evidence is
    never synthesized or rewritten.
    """
    pinned = np.zeros((count, len(names)), dtype=bool)
    compatibility = canonical_stance_compatibility(
        payload, names, count, support_evidence=support_evidence)
    if not (compatibility['required'] and compatibility['passed']):
        return pinned
    for name in ('left_foot', 'right_foot'):
        if name in names:
            pinned[:, names.index(name)] = True
    return pinned


def fit_contact_mask(payload, names, count, *, support_evidence=None,
                     include_model_intent=True):
    """Add model-intent forefoot pins only when the declared stance is compatible.

    The observed-only contact mask remains the source authority. This mask is for
    physics conditioning and never mutates source evidence or raw contacts.
    """
    baseline = contact_mask(payload, names, count, support_evidence=support_evidence)
    pinned = (np.zeros((count, len(names)), dtype=bool) if baseline is None
              else np.array(baseline, dtype=bool, copy=True))
    if pinned.any():
        from .contact_constraints import (contact_frame_bounds,
                                          contact_is_inferred_source_pose_anchor,
                                          is_stationary_contact,
                                          motion_support_contacts)
        for contact in motion_support_contacts(support_evidence):
            name = str(contact.get('jointName') or '')
            if (name not in names
                    or not contact_is_inferred_source_pose_anchor(contact)
                    or not is_stationary_contact(contact)):
                continue
            start, end = contact_frame_bounds(contact, count)
            if end >= start:
                # The reconstructed source-pose world point is a positional
                # prior, not an observed world pin. The source mask keeps it for
                # coverage/identity; the fit pin mask must leave the frame free
                # so the calibrated shoe mesh and observed support plane can own
                # its height.
                pinned[start:end + 1, names.index(name)] = False
    if not include_model_intent:
        return pinned
    return pinned | model_intent_contact_mask(
        payload, names, count, support_evidence=support_evidence)


def model_intent_planar_mask(payload, names, count, tracks, *, support_evidence=None):
    """Keep model stance tangential on the whole side, including height gaps."""
    intent = model_intent_contact_mask(
        payload, names, count, support_evidence=support_evidence)
    for side in ('left', 'right'):
        name = f'{side}_foot'
        if name not in names:
            continue
        episodes = ((tracks or {}).get(side) or {}).get('episodes') or []
        if not any(ep.get('mode') == 'verticalOnly'
                   and str(ep.get('anchorId', '')).startswith('inferred-floor:')
                   for ep in episodes):
            intent[:, names.index(name)] = False
    return intent


def stance_contact_residuals(samples, targets, xyz_mask, planar_mask, planar_targets):
    """Evaluate separate Cartesian and model-tangential ownership."""
    error = (samples - targets) * xyz_mask[:, :, None]
    for axis in (0, 2):
        error[:, :, axis] += ((samples[:, :, axis] - planar_targets[:, axis])
                              * (planar_mask & ~xyz_mask))
    return error


def pose_digest(payload):
    # Temporary fit constraints must not change the stored artifact's identity.
    from .contact_constraints import _without_fit_local_timing_metadata
    support = _without_fit_local_timing_metadata(motion_space_support_evidence(
        payload, evidence_override=payload.get('sourceFootSupportEvidence') or {}))
    contents = {'fps': payload.get('fps'), 'jointNames': payload.get('jointNames'),
                'frames': [{k: f.get(k) for k in ('timeSec', 'joints', 'sourceJoints', 'cameraPlacementReferenceJoints', 'controlledSourceJoints', 'controlledArticulationReferenceJoints', 'correctedAnatomicalReferenceJoints', 'supportCorrectedReferenceJoints', 'supportContactReferenceJoints', 'supportAlignmentReferenceJoints', 'shoeOrientation')} for f in payload.get('frames', [])],
                'supports': support, 'floor': payload.get('renderFloorY'),
                'fixedRig': payload.get('fixedRig'), 'loop': payload.get('loop'),
                'footRestPitchRadians': payload.get('footRestPitchRadians')}
    if 'anatomicalSourceRepair' in payload:
        contents['anatomicalSourceRepair'] = payload['anatomicalSourceRepair']
    if 'equipmentConstraints' in payload:
        contents['equipmentConstraints'] = payload['equipmentConstraints']
    if 'scenePlacement' in payload:
        contents['scenePlacement'] = payload['scenePlacement']
    return hashlib.sha256(json.dumps(contents, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
