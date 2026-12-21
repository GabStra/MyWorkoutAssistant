"""Bilateral reference geometry, bone transport and derived candidate binding."""
from __future__ import annotations

import hashlib
import json
import numpy as np
from copy import deepcopy
from scipy.spatial.transform import Rotation
from .sequence_geometry import pose_digest, unit


def canonical_bilateral_reference(points, names, execution, authoritative_sides=None,
                                  world_fixed_groups=(), *, preserve_source_head=False):
    """Construct a technique target without changing observed source evidence."""
    points = np.asarray(points, dtype=float)
    result = points.copy()
    from .mirror_policy import BILATERAL_EXECUTION_CHAINS
    chains = BILATERAL_EXECUTION_CHAINS
    authoritative_sides = authoritative_sides or {}
    if execution.get('torso') == 'sagittal':
        index = names.index
        hips = (points[:, index('left_hip')] + points[:, index('right_hip')]) * .5
        shoulders = (points[:, index('left_shoulder')] + points[:, index('right_shoulder')]) * .5
        longitudinal = shoulders - hips
        lengths = np.linalg.norm(longitudinal, axis=-1, keepdims=True)
        if not np.isfinite(lengths).all() or np.any(lengths <= 1e-9):
            raise ValueError('Sagittal torso requires a distinct hip and shoulder center')
        longitudinal = longitudinal / lengths
        lateral = points[:, index('right_hip')] - points[:, index('left_hip')]
        lateral -= np.sum(lateral * longitudinal, axis=-1, keepdims=True) * longitudinal
        lengths = np.linalg.norm(lateral, axis=-1, keepdims=True)
        if not np.isfinite(lengths).all() or np.any(lengths <= 1e-9):
            raise ValueError('Sagittal torso requires an observable lateral axis')
        lateral = lateral / lengths
        for part in ('pelvis', 'spine1', 'spine2', 'spine3', 'neck'):
            joint = index(part)
            result[:, joint] -= np.sum((points[:, joint] - hips) * lateral,
                                       axis=-1, keepdims=True) * lateral
        from .canonical_rig_projection import canonical_head_offset
        if preserve_source_head:
            result[:, index('head')] += result[:, index('neck')] - points[:, index('neck')]
        else:
            head_offset = points[:, index('head')] - points[:, index('neck')]
            result[:, index('head')] = result[:, index('neck')] + canonical_head_offset(
                head_offset, lateral, execution)
        for part in ('hip', 'collar', 'shoulder'):
            left, right = (index(side + '_' + part) for side in ('left', 'right'))
            midpoint = (points[:, left] + points[:, right]) * .5
            midpoint -= np.sum((midpoint - hips) * lateral, axis=-1, keepdims=True) * lateral
            half_width = np.linalg.norm(points[:, right] - points[:, left], axis=-1, keepdims=True) * .5
            result[:, left] = midpoint - half_width * lateral
            result[:, right] = midpoint + half_width * lateral
        for side in ('left', 'right'):
            for chain in chains.values():
                anchor = index(side + '_' + chain[0])
                correction = result[:, anchor] - points[:, anchor]
                for part in chain[1:]:
                    result[:, index(side + '_' + part)] += correction
        # Level the observed anatomical lateral with the minimum rigid rotation.
        # Heading must not be inferred from vanishing near-upright torso lean.
        desired = lateral.copy()
        desired[:, 1] = 0.
        display_lengths = np.linalg.norm(desired, axis=-1)
        fallback = display_lengths <= 1e-9
        if np.any(fallback):
            desired[fallback] = np.cross(longitudinal[fallback], [0., 1., 0.])
            display_lengths[fallback] = np.linalg.norm(desired[fallback], axis=-1)
        identifiable = display_lengths > 1e-9
        if np.any(identifiable):
            desired = desired[identifiable] / display_lengths[identifiable, None]
            rotation = Rotation.from_rotvec(align_vectors(lateral[identifiable], desired)).as_matrix()
            result[identifiable] = (np.einsum(
                'fij,fnj->fni', rotation, result[identifiable] - hips[identifiable, None])
                + hips[identifiable, None])
        # Torso correction cannot move distal support points when a leg policy
        # will subsequently derive its own target from these preserved limbs.
        # An unconstrained leg chain has no later policy owner, so it must stay
        # rigidly transported with its hip anchor instead of being partly reset.
        if execution.get('legs') not in (None, 'unconstrained'):
            for side in ('left', 'right'):
                for part in chains['legs'][1:]:
                    joint = index(side + '_' + part)
                    result[:, joint] = points[:, joint]
        # Each limb policy owns its target after torso correction, including its anchors.
        points = result.copy()
    support_axis = None
    if execution.get('torso') == 'support_aligned':
        left_hip, right_hip, left_shoulder, right_shoulder = [
            names.index(name) for name in ('left_hip', 'right_hip', 'left_shoulder', 'right_shoulder')
        ]
        hip_axis = points[:, right_hip] - points[:, left_hip]
        spine = (points[:, left_shoulder] + points[:, right_shoulder]
                 - points[:, left_hip] - points[:, right_hip]) * .5
        support_axis = np.cross(spine, [0., 1., 0.])
        lengths = np.linalg.norm(support_axis, axis=-1, keepdims=True)
        orientation = np.sum(support_axis * hip_axis, axis=-1, keepdims=True)
        if np.any(lengths <= 1e-9) or np.any(np.abs(orientation) <= 1e-9):
            raise ValueError('Supported torso requires an observable lateral axis')
        support_axis *= np.sign(orientation) / lengths
        for part in ('hip', 'collar', 'shoulder'):
            left, right = [names.index(side + '_' + part) for side in ('left', 'right')]
            midpoint = (points[:, left] + points[:, right]) * .5
            half_width = np.linalg.norm(points[:, right] - points[:, left], axis=-1, keepdims=True) * .5
            result[:, left] = midpoint - half_width * support_axis
            result[:, right] = midpoint + half_width * support_axis
    for group, mode in execution.items():
        if group == 'head' and mode == 'unconstrained':
            continue
        if group == 'stance' and mode in {'stationary_bilateral', 'unconstrained'}:
            continue
        if group == 'torso' and mode in {'sagittal', 'support_aligned', 'unconstrained'}:
            continue
        if group not in chains or mode not in {'mirrored', 'unconstrained'}:
            raise ValueError('Invalid bilateral execution target')
        if mode == 'unconstrained':
            continue
        chain = chains[group]
        authority = authoritative_sides.get(group)
        if authority not in (None, 'left', 'right'):
            raise ValueError('Invalid authoritative mirrored side')
        indexes = [(names.index('left_' + part), names.index('right_' + part))
                   for part in chain]
        left_anchor, right_anchor = indexes[0]
        axis = result[:, right_anchor] - result[:, left_anchor]
        lengths = np.linalg.norm(axis, axis=-1, keepdims=True)
        if np.any(lengths <= 1e-9):
            raise ValueError('Bilateral target requires distinct chain anchors')
        axis = axis / lengths
        for (left_parent, right_parent), (left, right) in zip(indexes, indexes[1:]):
            left_bone = points[:, left] - points[:, left_parent]
            right_bone = points[:, right] - points[:, right_parent]
            mirrored_right = right_bone - 2 * np.sum(right_bone * axis, axis=-1, keepdims=True) * axis
            if authority == 'right':
                shared = mirrored_right
                bone_length = np.linalg.norm(right_bone, axis=-1, keepdims=True)
            elif authority == 'left':
                shared = left_bone
                bone_length = np.linalg.norm(left_bone, axis=-1, keepdims=True)
            else:
                shared = (left_bone + mirrored_right) * .5
                bone_length = (np.linalg.norm(left_bone, axis=-1, keepdims=True)
                               + np.linalg.norm(right_bone, axis=-1, keepdims=True)) * .5
            shared_length = np.linalg.norm(shared, axis=-1, keepdims=True)
            if np.any(shared_length <= 1e-9):
                raise ValueError('Bilateral target has contradictory chain directions')
            shared = shared / shared_length * bone_length
            result[:, left] = result[:, left_parent] + shared
            result[:, right] = (result[:, right_parent] + shared
                                - 2 * np.sum(shared * axis, axis=-1, keepdims=True) * axis)
        if group in world_fixed_groups and authority in ('left', 'right'):
            # The authoritative chain is anchored in the world, so its partner
            # is that chain reflected in absolute coordinates across one fixed
            # body plane. Per-frame hip positions and axis only carry source
            # drift and yaw; building the partner from them would move a
            # stationary mirrored limb.
            left_anchor, right_anchor = indexes[0]
            plane_axis = np.median(points[:, right_anchor]-points[:, left_anchor], axis=0)
            plane_axis /= np.linalg.norm(plane_axis)
            plane_offset = float(np.median(
                (points[:, left_anchor]+points[:, right_anchor]) * .5 @ plane_axis))
            source_side, target_side = (0, 1) if authority == 'left' else (1, 0)
            for pair in indexes[1:]:
                source_joint, target_joint = pair[source_side], pair[target_side]
                position = result[:, source_joint]
                distance = position @ plane_axis - plane_offset
                result[:, target_joint] = position - 2 * distance[:, None] * plane_axis
    return result


def align_vectors(first, last):
    first, last = unit(first), unit(last)
    cross = np.cross(first, last)
    sine = np.linalg.norm(cross, axis=-1)
    cosine = np.clip(np.sum(first*last, axis=-1), -1., 1.)
    axis = cross / np.maximum(sine[:, None], 1e-12)
    opposite = (sine < 1e-8) & (cosine < 0.)
    if opposite.any():
        basis = np.eye(3)[np.argmin(abs(first[opposite]), axis=-1)]
        axis[opposite] = unit(np.cross(first[opposite], basis))
    return axis*np.arctan2(sine, cosine)[:, None]


def transported_bone_rotations(directions):
    """Infer a continuous minimum-twist frame for position-only observations.

    Independently aligning body-up on every frame is singular for downward
    bones: minute changes can invent half-turns of unobserved axial rotation.
    Transport the previous frame by the observed change in direction instead.
    """
    directions = unit(directions)
    matrices = np.empty((len(directions), 3, 3))
    matrices[0] = Rotation.from_rotvec(align_vectors(np.array([[0., 1., 0.]]), directions[:1])).as_matrix()[0]
    changes = Rotation.from_rotvec(align_vectors(directions[:-1], directions[1:])).as_matrix()
    for frame in range(1, len(directions)):
        matrices[frame] = changes[frame-1]@matrices[frame-1]
    return Rotation.from_matrix(matrices)


def project_neck_attachment_values(coordinates, offsets, names, active, maximum_lateral_ratio):
    """Clamp neck lateral socket on rig coordinates; keep bone lengths and head direction."""
    values = np.array(coordinates, dtype=float, copy=True)
    required = ('neck', 'head', 'left_collar', 'right_collar')
    if any(name not in names for name in required):
        return values
    slots = {j: 3 + 3 * i for i, j in enumerate(active)}
    neck, head = names.index('neck'), names.index('head')
    if neck not in slots or head not in slots:
        return values
    left, right = offsets[names.index('left_collar')], offsets[names.index('right_collar')]
    span = right - left
    width = np.linalg.norm(span)
    if width < 1e-12:
        return values
    lateral = unit(span)
    center = np.dot((left + right) * .5, lateral)
    neck_slot, head_slot = slots[neck], slots[head]
    old_neck = Rotation.from_rotvec(values[:, neck_slot:neck_slot + 3])
    vectors = old_neck.apply(np.tile(offsets[neck], (len(values), 1)))
    component = vectors @ lateral
    limit = maximum_lateral_ratio * width
    length = np.linalg.norm(offsets[neck])
    corrected = np.clip(center + np.clip(component - center, -limit, limit), -length, length)
    orthogonal = vectors - component[:, None] * lateral
    magnitude = np.linalg.norm(orthogonal, axis=1, keepdims=True)
    fallback = unit(np.cross(lateral, np.eye(3)[np.argmin(abs(lateral))]))
    direction = np.where(magnitude > 1e-12, orthogonal / np.maximum(magnitude, 1e-12), fallback)
    target = direction * np.sqrt(np.maximum(length ** 2 - corrected ** 2, 0.))[:, None] + corrected[:, None] * lateral
    new_neck = Rotation.from_rotvec(align_vectors(vectors, target)) * old_neck
    old_head = Rotation.from_rotvec(values[:, head_slot:head_slot + 3])
    values[:, neck_slot:neck_slot + 3] = new_neck.as_rotvec()
    values[:, head_slot:head_slot + 3] = (new_neck.inv() * old_neck * old_head).as_rotvec()
    return values


def bind_derived_fit_artifact_state(parent, candidate, *,
                                    verified_parent_identity=None, lineage_parent_payload=None):
    """Seal changed fit geometry without inventing source/selection evidence.

    A derived fit is not a new source bake or a new cycle selection. Preserve
    that proof verbatim, replace only the derived endpoint identity, and let the
    existing artifact owner validate the resulting payload. This is not a
    physical-quality approval.
    """
    from .artifact_state import (
        CYCLIC_REBAKE, BOUNDED_MOVEMENT_REBAKE, CYCLE_SELECTION,
        BOUNDED_MOVEMENT_SELECTION, FULL_CLIP_BAKE, baked_payload_identity, build_artifact_state,
        validate_artifact_state)

    state = parent.get('artifactState')
    if state is None:
        return None
    validate_artifact_state(state)
    kind = state['artifactClass']
    endpoint, selection = {
        FULL_CLIP_BAKE: ('fullClipBake', FULL_CLIP_BAKE),
        CYCLIC_REBAKE: ('cyclicRebake', CYCLE_SELECTION),
        BOUNDED_MOVEMENT_REBAKE: ('boundedMovementRebake', BOUNDED_MOVEMENT_SELECTION),
    }.get(kind, (None, None))
    if endpoint is None:
        raise ValueError('derived fit requires a retained movement artifact lineage')
    if kind == FULL_CLIP_BAKE:
        # A full-clip fit is a new serialized bake, not the unchanged parent.
        # Validate that parent before calibration/floor edits can contaminate
        # its identity, then preserve its evidence separately in provenance.
        if verified_parent_identity is None:
            validate_artifact_state(state, movement_payload=parent)
        elif verified_parent_identity != state.get('selectionEvidence', {}).get(
                'fullClipBake'):
            raise ValueError('verified full-clip parent identity differs from its state')
    evidence = deepcopy(state['selectionEvidence'])
    if kind == FULL_CLIP_BAKE and verified_parent_identity is not None:
        evidence['fullClipBakeParent'] = deepcopy(verified_parent_identity)
    rebound_candidate = candidate
    recovered_cycle_selection = False
    if kind == CYCLIC_REBAKE and (candidate.get('loop') or {}).get('enabled') is True:
        from .source_interval import (
            attach_materialized_source_interval, selection_evidence_for_materialized_interval,
        )
        if 'cycleSelection' not in evidence and lineage_parent_payload is not None:
            fit_selection = candidate.get('loopCycleSelection') or {}
            source_choices = [
                choice for choice in parent.get('observedCycleProposals') or []
                if isinstance(choice, dict)
                and all(fit_selection.get(key) == value for key, value in choice.items())
                and _verified_source_owned_cycle_choice(parent, choice)
            ]
            if (source_choices and fit_selection.get('inputPoseDigest') == pose_digest(parent)):
                recovered = selection_evidence_for_materialized_interval(
                    parent_selection_evidence=evidence, movement_payload=candidate,
                    selection_class=FULL_CLIP_BAKE, source_parent_payload=lineage_parent_payload)
                if not recovered or 'sourceInterval' not in recovered.get('cycleSelection', {}):
                    raise ValueError('verified fitted cycle does not match the retained full-clip bake')
                evidence.update(recovered)
                recovered_cycle_selection = True
        if 'cycleSelection' in evidence:
            rebound_candidate = {**candidate, 'loop': dict(candidate['loop'])}
            rebound_candidate.pop('controlledMotionFit', None)
            if not attach_materialized_source_interval(
                    rebound_candidate, evidence, selection_class=CYCLE_SELECTION):
                raise ValueError('cyclic rebake is missing verified source interval bounds')
    evidence[endpoint] = baked_payload_identity(rebound_candidate)
    rebound = build_artifact_state(
        artifact_class=kind, selection_class=selection,
        required_class=state.get('requiredClass'), selection_evidence=evidence)
    validate_artifact_state(rebound, movement_payload=rebound_candidate,
                            source_parent_payload=lineage_parent_payload if kind == CYCLIC_REBAKE else None)
    if rebound_candidate is not candidate:
        candidate['loop'] = rebound_candidate['loop']
    candidate['artifactState'] = rebound
    candidate.pop('controlledMotionFit', None)
    return {'parentState': deepcopy(state),
            'parentActualIdentity': (deepcopy(verified_parent_identity)
                                     if verified_parent_identity is not None
                                     else baked_payload_identity(parent)),
            **({'verifiedParentIdentity': deepcopy(
                state['selectionEvidence']['fullClipBake'])}
               if kind == FULL_CLIP_BAKE else {}),
            'derivedIdentity': evidence[endpoint],
            **({'recoveredVerifiedCycleSelection': True} if recovered_cycle_selection else {}),
            'sourceSelectionEvidencePreserved': all(
                evidence[key] == value for key, value in state['selectionEvidence'].items()
                if key != endpoint),
            'physicalApproval': False}


def _verified_source_owned_cycle_choice(payload, selection):
    """Confirm a source-owned exact interval before deferring its 3D boundary to fit."""
    proof = selection.get('sourceOwnedCycleAuthority') if isinstance(selection, dict) else None
    if isinstance(proof, dict) and 'retainedPhaseSha256' in proof:
        from .source_interval import (
            RETAINED_SOURCE_MAPPING_IDENTITY_KEYS, exact_phase_authority_sha256,
            verified_full_cut_source_phase,
        )

        mapping = (payload.get('sourcePoseCameraReference') or {}).get('sourceTimelineMapping') or {}
        contract = payload.get('exerciseMotionContract')
        if (proof.get('schemaVersion') != 1
                or proof.get('kind') != 'verified_pre_reconstruction_source_cycle'
                or selection.get('startFrame') != 0
                or selection.get('stopFrameExclusive') != len(payload.get('frames') or [])
                or proof.get('selectedFrameCount') != selection['stopFrameExclusive']
                or not all(proof.get(key) == mapping.get(key) for key in RETAINED_SOURCE_MAPPING_IDENTITY_KEYS)
                or proof.get('contractSha256') != hashlib.sha256(json.dumps(
                    contract, sort_keys=True, separators=(',', ':'), ensure_ascii=False,
                ).encode('utf-8')).hexdigest()):
            return False
        phase = verified_full_cut_source_phase(
            payload, payload.get('sourcePoseReference'), contract,
        )
        return phase is not None and exact_phase_authority_sha256(phase) == proof['retainedPhaseSha256']
    authority = payload.get('preReconstructionSourceIntervalAuthority') or {}
    reference = payload.get('sourcePoseReference') or {}
    camera_reference = payload.get('sourcePoseCameraReference') or {}
    mapping = camera_reference.get('sourceTimelineMapping') or {}
    camera = camera_reference.get('camera') or {}
    mapping_identity = camera.get('sourceTimelineMappingIdentity') or {}
    contract = payload.get('exerciseMotionContract')
    count = len(payload.get('frames') or [])
    identity_keys = (
        'selectedSegmentSha256', 'parentSourceSha256',
        'selectedFrameClockReceiptSha256', 'sourcePosePayloadSha256',
    )
    if (
        not isinstance(proof, dict)
        or proof.get('schemaVersion') != 1
        or proof.get('kind') != 'verified_pre_reconstruction_source_cycle'
        or selection.get('startFrame') != 0
        or selection.get('stopFrameExclusive') != count
        or not isinstance(contract, dict)
        or proof.get('contractSha256') != hashlib.sha256(json.dumps(
            contract, sort_keys=True, separators=(',', ':'), ensure_ascii=False,
        ).encode('utf-8')).hexdigest()
        or proof.get('selectedFrameCount') != count
        or authority.get('authoritative') is not True
        or authority.get('reason') != 'exact_pre_reconstruction_return_cycle_validated'
        or authority.get('exactValidationSource') not in {'standalone_file', 'segment_selection_embedded'}
        or not isinstance(authority.get('selectedSegmentPath'), str)
        or not isinstance(authority.get('selectedSegmentSha256'), str)
        or len(authority.get('selectedSegmentSha256') or '') != 64
        or str(authority.get('selectedSegmentSha256') or '').casefold()
        != str(mapping.get('selectedSegmentSha256') or '').casefold()
        or proof.get('authoritySelectedSegmentSha256')
        != authority.get('selectedSegmentSha256')
        or (authority.get('movementInstance') or {}).get('available') is not True
        or (authority.get('movementInstance') or {}).get('trimmed') is not False
        or mapping.get('schemaVersion') != 1
        or mapping.get('verified') is not True
        or mapping.get('mappingKind') != 'selected_segment_to_parent_source'
        or mapping.get('selectedFrameCount') != count
        or not isinstance(mapping.get('selectedFrameLineage'), list)
        or len(mapping.get('selectedFrameLineage') or []) != count
        or camera.get('available') is not True
        or str(mapping.get('selectedSegmentSha256') or '').casefold()
        != str(reference.get('sourceVideoSha256') or '').casefold()
        or not all(
            isinstance(mapping.get(key), str)
            and len(mapping[key]) == 64
            and proof.get(key) == mapping.get(key)
            and mapping_identity.get(key) == mapping.get(key)
            for key in identity_keys
        )
    ):
        return False
    return any(
        isinstance(entry, dict)
        and entry.get('passed') is True
        and entry.get('reason') == 'verified_source_cycle_deferred_to_controlled_fit'
        and entry.get('selection') == selection
        and entry.get('sourceOwnedCycleAuthority') == proof
        and isinstance(entry.get('sourcePhase'), dict)
        and entry['sourcePhase'].get('required') is True
        and entry['sourcePhase'].get('passed') is True
        and entry['sourcePhase'].get('hasSingleMajorCycle') is True
        for entry in payload.get('sourceCyclePreflight', [])
    )
