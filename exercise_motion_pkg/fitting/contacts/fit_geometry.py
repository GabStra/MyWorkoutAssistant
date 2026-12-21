"""Derived candidate binding and historical geometry exports."""
from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from exercise_motion_pkg.fitting.contacts.pose_identity import pose_digest
from exercise_motion_pkg.fitting.anatomy.frame_basis import unit
from exercise_motion_pkg.fitting.anatomy.fit_geometry import (
    canonical_bilateral_reference,
    align_vectors,
    transported_bone_rotations,
    project_neck_attachment_values,
)


def bind_derived_fit_artifact_state(parent, candidate, *,
                                    verified_parent_identity=None, lineage_parent_payload=None):
    """Seal changed fit geometry without inventing source/selection evidence.

    A derived fit is not a new source bake or a new cycle selection. Preserve
    that proof verbatim, replace only the derived endpoint identity, and let the
    existing artifact owner validate the resulting payload. This is not a
    physical-quality approval.
    """
    from exercise_motion_pkg.contracts.artifact_lineage import (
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
        from exercise_motion_pkg.contracts.materialized_interval import selection_evidence_for_materialized_interval
        from exercise_motion_pkg.fitting.contacts.fit_interval import attach_materialized_source_interval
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
        from exercise_motion_pkg.contracts.phase_receipt import (
            RETAINED_SOURCE_MAPPING_IDENTITY_KEYS, exact_phase_authority_sha256,
        )
        from exercise_motion_pkg.fitting.anatomy.retained_phase import verified_full_cut_source_phase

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
