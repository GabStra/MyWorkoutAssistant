"""Map approved support requirements and timed contacts to joint masks."""
from __future__ import annotations

import numpy as np


def _validated_structured_definition_support(contract):
    """Return approved, definition-owned typed support intent or None.

    Callers without a current approved definition keep the legacy coarse-side
    requirement behavior. Inferred discovery hints are intentionally ignored.
    """
    if not isinstance(contract, dict) or contract.get('contractScope') != 'definition_only':
        return None
    if contract.get('actionDefinitionAuthority') != 'structured_definition':
        return None
    context = contract.get('motionContext')
    definition = context.get('exerciseDefinition') if isinstance(context, dict) else None
    if (not isinstance(definition, dict)
            or (definition.get('review') or {}).get('status') != 'approved'):
        return None
    from exercise_motion_pkg.contracts.exercise_definition import (
        EXERCISE_MOTION_CONTRACT_POLICY_VERSION, exercise_motion_context_action_definition,
        normalize_bilateral_execution, normalize_body_support_requirements,
    )
    if contract.get('contractPolicyVersion') != EXERCISE_MOTION_CONTRACT_POLICY_VERSION:
        return None
    if exercise_motion_context_action_definition(context) is None:
        return None
    if contract.get('bilateralExecutionAuthority') != 'structured_definition':
        return None
    try:
        definition_bilateral = normalize_bilateral_execution(definition.get('bilateralExecution'))
        contract_bilateral = normalize_bilateral_execution(contract.get('bilateralExecution'))
    except (TypeError, ValueError):
        return None
    if contract_bilateral != definition_bilateral:
        return None
    actual = normalize_body_support_requirements(contract.get('bodySupportRequirements'))
    if actual is None:
        return None
    source_value = definition.get('bodySupportRequirements')
    expected = (normalize_body_support_requirements(source_value)
                if source_value is not None else {'required': [], 'prohibited': []})
    if expected is None or actual != expected:
        return None
    return {**actual, 'bilateralExecution': contract_bilateral}


def _support_source_frame_count(support, fallback, positions=None):
    count = support.get('_fitFrameCount')
    if isinstance(count, int) and count > 0:
        return count
    indexes = support.get('_fitFrameStateIndices')
    if isinstance(indexes, (list, tuple)) and indexes:
        maximum_index = max(indexes)
        # A fully unresolved source clock is commonly represented by all -1
        # rows. It conveys no native frame count; returning zero later makes
        # otherwise empty anchor tracks unindexable. Fall through to retained
        # source-state/position metadata while preserving the unresolved mask.
        if maximum_index >= 0:
            return maximum_index + 1
    contacts = list(support.get('contacts') or []) + list(support.get('supportContacts') or [])
    for contact in contacts:
        count = contact.get('_fitFrameCount')
        if isinstance(count, int) and count > 0:
            return count
    states = (support.get('footPatchEvidence') or {}).get('feet') or {}
    state_counts = [len(foot.get('states') or []) for foot in states.values()
                    if isinstance(foot, dict)]
    if state_counts and max(state_counts) > 0:
        return max(state_counts)
    if positions is not None and len(positions):
        inferred = int(np.ceil(np.max(positions))) + 1
        if inferred > 0:
            return inferred
    return fallback


def _timed_support_joint_names(support):
    """Return joints whose support interval is owned by explicit timing evidence."""
    support = support if isinstance(support, dict) else {}
    timed_names = set()
    raw_contacts = [(contact, None) for contact in
                    list(support.get('contacts') or [])
                    + list(support.get('supportContacts') or [])]
    raw_contacts += [(record, f'{side}_ankle') for side, record in
                     (support.get('feet') or {}).items() if isinstance(record, dict)]
    timing_keys = ('_fitFrameBounds', '_fitFrameRuns', 'startRatio', 'endRatio',
                   'startFrame', 'endFrame')
    for contact, default_name in raw_contacts:
        if not isinstance(contact, dict):
            continue
        if not any(key in contact and (key.startswith('_fit') or contact.get(key) is not None)
                   for key in timing_keys):
            continue
        name = str(contact.get('jointName') or default_name or '')
        if name:
            timed_names.add(name)
            if name.endswith(('_ankle', '_foot')):
                side = name.split('_', 1)[0]
                timed_names.update(f'{side}_{part}' for part in ('ankle', 'foot'))
    patch = support.get('footPatchEvidence') or {}
    patch_feet = patch.get('feet') or {}
    state_indices = support.get('_fitFrameStateIndices')
    for side, foot in patch_feet.items():
        if (patch.get('available') is True and isinstance(foot, dict)
                and isinstance(foot.get('states'), (list, tuple))):
            timed_names.update(f'{side}_{part}' for part in ('ankle', 'foot'))
    if state_indices is not None:
        for side in ('left', 'right'):
            timed_names.update(f'{side}_{part}' for part in ('ankle', 'foot'))
    return timed_names


def _mapped_contact_mask(contact, positions, source_count):
    from exercise_motion_pkg.contact_exposures import contact_frame_bounds
    start, end = contact_frame_bounds(contact, source_count)
    return (positions >= start) & (positions <= end) if start <= end else np.zeros(len(positions), dtype=bool)


def support_contact_masks(evidence, names, count, *, frame_positions=None):
    """Return exact active pins and anchor identities for this frame clock.

    Explicit patch or mapped contact timing is authoritative, including unknown
    frames. Legacy confirmed support without timed contact records retains its
    direct whole-clip scope. Single-pose initializer probes have no frame clock
    and evaluate the supplied representative supported pose directly.
    """
    from exercise_motion_pkg.fitting.contacts.observed_pins import observed_contact_pins
    from exercise_motion_pkg.support_contacts import motion_support_contacts, stationary_contact_anchor_ids

    support = evidence if isinstance(evidence, dict) else {}
    if frame_positions is None:
        masks = observed_contact_pins(names, count, support)
        positions = None
        source_count = count
        seam_bridges = []
    else:
        from exercise_motion_pkg.contact_exposures import contact_frame_bounds, is_stationary_contact
        positions = np.asarray(frame_positions, dtype=float)
        if positions.shape != (count,) or not np.isfinite(positions).all():
            raise ValueError('Support frame positions must match sampled points')
        source_count = _support_source_frame_count(support, count, positions)
        masks = np.zeros((count, len(names)), dtype=bool)
        boundary_hits = {}
        seam_bridges = []
        for contact in motion_support_contacts(support):
            state = contact.get('contactState')
            if (state == 'heel_only' or contact.get('verticalOnly') is True
                    or (state == 'toe_only' and contact.get('verticalOnly') is not False)
                    or not is_stationary_contact(contact)):
                continue
            name = str(contact.get('jointName') or '')
            if name not in names:
                continue
            active = _mapped_contact_mask(contact, positions, source_count)
            start, end = contact_frame_bounds(contact, source_count)
            anchor_id = str(contact.get('anchorGroupId') or '')
            target_joints = [name]
            if state == 'full_sole' and name.endswith(('_ankle', '_foot')):
                side = name.split('_', 1)[0]
                target_joints = [f'{side}_{part}' for part in ('ankle', 'foot') if f'{side}_{part}' in names]
            for target_name in target_joints:
                j_idx = names.index(target_name)
                masks[active, j_idx] = True
                if anchor_id and start <= end:
                    hits = boundary_hits.setdefault((j_idx, anchor_id), [False, False])
                    if start <= 0 <= end:
                        hits[0] = True
                    if start <= source_count - 1 <= end:
                        hits[1] = True
        cyclic_seam_queries = (
            source_count > 1
            and (
                support.get('_materialLoopable') is True
                or (
                    support.get('_materialLoopable') is not False
                    and np.any((positions > source_count - 1) & (positions < source_count))
                )
            )
        )
        if cyclic_seam_queries:
            seam = (positions >= source_count - 1) & (positions < source_count)
            if np.any(seam):
                for (j_idx, anchor_id), (at_start, at_end) in boundary_hits.items():
                    if at_start and at_end:
                        masks[seam, j_idx] = True
                        seam_bridges.append((j_idx, anchor_id, seam))
    if count == 1 and support.get('_fitFrameCount') not in (None, 1):
        # Support calibration evaluates one selected stance pose, not an
        # exported one-frame sequence; the caller owns choosing that pose.
        masks[:, :] = False
        for name in support.get('stationaryJoints') or []:
            if name in names:
                masks[:, names.index(name)] = True
    else:
        timed_names = _timed_support_joint_names(support)
        for name in support.get('stationaryJoints') or []:
            if name not in names:
                continue
            if name not in timed_names:
                # A direct stationary-joint assertion has whole-clip scope only
                # for that joint. Other joints keep their own timed evidence.
                masks[:, names.index(name)] = True
    anchor_ids = stationary_contact_anchor_ids(support, names, source_count)
    if positions is not None:
        nearest = np.clip(np.rint(positions).astype(int), 0, source_count - 1)
        anchor_ids = anchor_ids[nearest]
        for j_idx, anchor_id, seam in seam_bridges:
            anchor_ids[seam, j_idx] = anchor_id
    return masks, anchor_ids
