"""Bind inferred support geometry to source authority and sampled playback."""
from __future__ import annotations

import hashlib
import json
import numpy as np
from copy import deepcopy
from pathlib import Path
from ...fitting.contacts.inferred_support import _SOURCE_AUDIT_SEAL, _VerifiedInferredSupportAudit, inferred_support_candidate_identity, inferred_support_coverage_margin, inferred_support_fit_contract, inferred_support_source_identity
from ...kinematic_policy import SUPPORT_TOLERANCE_METERS as TOLERANCE_METERS
from ...surface_binding import _body_surface_verification_input


_INFERRED_PLAYBACK_PROOF_SEAL = object()


class _InferredPlaybackProof:
    def __init__(self, identity, payload_digest, verification, seal):
        if seal is not _INFERRED_PLAYBACK_PROOF_SEAL:
            raise ValueError('inferred playback proof cannot be constructed externally')
        self.identity = identity
        self.payload_digest = payload_digest
        self.verification = verification
        self._seal = seal


def _inferred_payload_digest(payload):
    # Bind the proof to the rig, source review, contract and timing as well as
    # the visible pose and inferred geometry; none may change after sampling.
    data = json.dumps(payload, sort_keys=True,
                      separators=(',', ':'), allow_nan=False).encode('utf-8')
    return hashlib.sha256(data).hexdigest()


def _inferred_proof_matches(payload, proof):
    if not isinstance(proof, _InferredPlaybackProof) or proof._seal is not _INFERRED_PLAYBACK_PROOF_SEAL:
        return False
    try:
        names = payload['jointNames']
        points = np.asarray([[frame['joints'][name] for name in names]
                             for frame in payload['frames']], dtype=float)
        bundle = (payload.get('sourceFootSupportEvidence') or {}).get('bodySurfaceContactEvidence') or {}
        required = [row for row in bundle.get('reviews', [])
                    if isinstance(row, dict)
                    and (row.get('requirement') or {}).get('disposition') == 'required']
        surfaces = (payload.get('inferredBodySupportGeometry') or {}).get('surfaces') or []
        inferred = {(surface.get('bodyRegion', {}).get('name'),
                     surface.get('bodyRegion', {}).get('side'), surface.get('sourceSurface'))
                    for surface in surfaces if isinstance(surface, dict)}
        pending = {(row['requirement'].get('region'), row['requirement'].get('side'),
                    row['requirement'].get('surface')) for row in required}
        return (proof.identity == inferred_support_candidate_identity(payload, points, names)
                and proof.payload_digest == _inferred_payload_digest(payload)
                and proof.verification.get('passed') is True
                and proof.verification.get('sourceApproval') is False
                and bool(required) and all(row.get('status') == 'unresolved' for row in required)
                and pending == inferred)
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
        return False


def _inferred_playback_proof(payload, originals, points, names, cursors):
    from ...rig_sampling import _native_sampling_rig, sample_rig
    rig = _native_sampling_rig(payload)
    cyclic = bool((payload.get('loop') or {}).get('enabled'))
    cursors = np.asarray(cursors, dtype=float)
    count = len(payload.get('frames') or [])
    if (cursors.ndim != 1 or len(cursors) < 2 or not np.isfinite(cursors).all()
            or np.any(np.diff(cursors) <= 0.) or np.max(np.diff(cursors)) > .250000001
            or cursors[0] > .250000001
            or cursors[-1] < (count if cyclic else count - 1) - .250000001):
        return None, {'applicable': True, 'passed': False, 'sourceApproval': False,
                      'reason': 'inferred_playback_grid_incomplete'}
    actual = sample_rig(rig, cursors, wrap=cyclic)
    stored = sample_rig(rig, np.arange(count, dtype=float), wrap=cyclic)
    if (not np.allclose(actual, np.asarray(points, dtype=float), rtol=0., atol=1e-7)
            or not np.allclose(stored, np.asarray(originals, dtype=float), rtol=0., atol=1e-7)):
        return None, {'applicable': True, 'passed': False,
                      'sourceApproval': False, 'reason': 'inferred_playback_sampler_mismatch'}
    verification = validate_inferred_body_support_playback(payload, originals, points, names, cursors)
    if verification.get('applicable') is not True or verification.get('passed') is not True:
        return None, verification
    proof = _InferredPlaybackProof(
        inferred_support_candidate_identity(payload, originals, names),
        _inferred_payload_digest(payload), verification, _INFERRED_PLAYBACK_PROOF_SEAL)
    return proof, verification


def inferred_finite_body_support_residuals(
        points, names, *, surface, activation_logits=None, activation_weights=None, torso_binding=None,
        frame_positions=None, body_axes=None):
    """Fixed-layout joint residuals for an inferred finite torso support.

    The unknown bench plane/rectangle and per-frame activations are
    caller-owned optimization variables. Explicit weights permit an optimizer
    to use bounded [0, 1] variables without a saturated logit transform;
    the caller remains responsible for requiring appropriate support coverage.
    Contact is measured on the native
    posterior torso quads, never on a caller-selected joint proxy. Rows are
    returned for every candidate frame regardless of activation; inactive
    frames still enforce whole-mesh non-penetration. `surface` contains
    `center`, unit `normal`, in-plane unit `axisU`, and positive `halfExtents`.
    Finite clipped triangles provide one whole-shell non-penetration row and
    one upper-back gap row per frame. When the patch misses the footprint,
    two additional rows guide it towards the finite rectangle.
    Subset callers must supply axes computed on the full trajectory so native
    seven-frame axis smoothing is not silently replaced by single-frame axes.
    """
    from ...render_geometry import native_torso_shell_geometry

    points = np.asarray(points, dtype=float)
    names = list(names)
    if (points.ndim != 3 or points.shape[1:] != (len(names), 3) or not len(points)
            or not np.isfinite(points).all()):
        raise ValueError('candidate torso points are malformed')
    required = {'pelvis', 'neck', 'left_hip', 'right_hip',
                'left_shoulder', 'right_shoulder'}
    if not required <= set(names):
        raise ValueError('native upper-back support joints are unavailable')
    if (activation_logits is None) == (activation_weights is None):
        raise ValueError('provide exactly one support activation representation')
    if activation_weights is not None:
        activation = np.asarray(activation_weights, dtype=float)
        if (activation.shape != (len(points),) or not np.isfinite(activation).all()
                or np.any(activation < 0.) or np.any(activation > 1.)):
            raise ValueError('support activation weights must be finite values in [0, 1]')
    else:
        logits = np.asarray(activation_logits, dtype=float)
        if logits.shape != (len(points),) or not np.isfinite(logits).all():
            raise ValueError('support activation logits must have one finite value per frame')
        activation = 1. / (1. + np.exp(-np.clip(logits, -40., 40.)))
    center = np.asarray(surface.get('center'), dtype=float)
    normal = np.asarray(surface.get('normal'), dtype=float)
    axis_u = np.asarray(surface.get('axisU'), dtype=float)
    extents = np.asarray(surface.get('halfExtents'), dtype=float)
    if (center.shape != (3,) or normal.shape != (3,) or axis_u.shape != (3,)
            or extents.shape != (2,) or not np.isfinite(
                np.r_[center, normal, axis_u, extents]).all()
            or abs(np.linalg.norm(normal)-1.) > 1e-5
            or abs(np.linalg.norm(axis_u)-1.) > 1e-5
            or abs(float(np.dot(normal, axis_u))) > 1e-5
            or np.any(extents <= .01) or np.any(extents > 2.)):
        raise ValueError('finite support surface parameters are malformed')
    if frame_positions is not None:
        positions = np.asarray(frame_positions, dtype=float)
        if positions.shape != (len(points),) or not np.isfinite(positions).all():
            raise ValueError('candidate source-frame positions are malformed')
    if body_axes is not None:
        body_axes = np.asarray(body_axes, dtype=float)
        if body_axes.shape != (len(points), 3, 3) or not np.isfinite(body_axes).all():
            raise ValueError('native body-axis context is malformed')
    # A material contact must follow the same torso surface as the trajectory
    # moves; rebuilding its binding on each probe changes the contact point.
    if torso_binding is None:
        raise ValueError('fixed source torso material binding is required')
    binding = torso_binding
    shell = native_torso_shell_geometry(points, names, binding=binding, body_axes=body_axes)
    quads = shell['upperBackQuads']
    contact_vertices = quads.reshape(len(points), -1, 3)
    axis_v = np.cross(normal, axis_u)
    polygon = np.asarray([
        center-axis_u*extents[0]-axis_v*extents[1],
        center+axis_u*extents[0]-axis_v*extents[1],
        center+axis_u*extents[0]+axis_v*extents[1],
        center-axis_u*extents[0]+axis_v*extents[1],
    ])
    from ...body_surface_geometry import native_min_signed_distance, _relaxed_torso_support_rows
    starts = np.arange(quads.shape[1], dtype=np.int64) * 4
    triangles = np.vstack((
        np.column_stack((starts, starts + 1, starts + 2)),
        np.column_stack((starts, starts + 2, starts + 3))))
    offset = float(center @ normal)
    minimum = native_min_signed_distance(contact_vertices, triangles, normal, offset, polygon)
    clearance = native_min_signed_distance(
        shell['vertices'], shell['triangles'], normal, offset, polygon)
    return _relaxed_torso_support_rows(
        contact_vertices, minimum, clearance, center, normal, axis_u,
        extents[0], extents[1], activation)


def _verified_phase_fit_clock(payload, selected_phase, source_pose, clock):
    """Map source movement-phase samples to fit frames; do not infer contact."""
    if not isinstance(selected_phase, dict) or selected_phase.get('passed') is not True:
        return None
    runs = selected_phase.get('majorPhaseRuns')
    if not runs:
        return None
    coverage = selected_phase.get('phaseEvidenceCoverage') or {}
    sample_times = coverage.get('sourceSampleTimesSec')
    sample_indices = selected_phase.get('sampleFrameIndices')
    pose_frames = source_pose.get('frames') or []
    clock_frames = clock.get('frames') or []
    output_pts = (clock.get('outputPtsVerification') or {}).get('timestampsSec') or []
    tick = (clock.get('outputPtsVerification') or {}).get('timeBaseSec')
    fit_frames = payload.get('frames') or []
    if (not isinstance(runs, list) or not runs or not isinstance(sample_times, list)
            or not isinstance(sample_indices, list) or len(sample_times) != len(sample_indices)
            or len(clock_frames) != len(output_pts) or not clock_frames
            or not isinstance(tick, (int, float)) or not np.isfinite(tick) or tick <= 0):
        raise ValueError('verified phase or exposure clock is incomplete')
    pts = np.asarray(output_pts, dtype=float)
    if not np.isfinite(pts).all() or np.any(np.diff(pts) <= 0.):
        raise ValueError('verified exposure timestamps are invalid')
    pts -= pts[0]
    fit_by_source = {}
    for index, frame in enumerate(fit_frames):
        key = frame.get('sourceFrameIndex')
        if type(key) is not int or key in fit_by_source:
            raise ValueError('fit source frame identity is invalid or ambiguous')
        fit_by_source[key] = (index, frame.get('sourceTimeSec'))
    resolved = []
    for time, pose_index in zip(sample_times, sample_indices):
        if (not isinstance(time, (int, float)) or not np.isfinite(time)
                or type(pose_index) is not int or not 0 <= pose_index < len(pose_frames)
                or not isinstance(pose_frames[pose_index].get('sourceTimeSec'), (int, float))
                or abs(pose_frames[pose_index]['sourceTimeSec'] - time) > 1e-6):
            raise ValueError('phase sample does not match verified source pose')
        distance = np.abs(pts - time)
        matches = np.flatnonzero(distance <= tick + 1e-6)
        if len(matches) != 1:
            raise ValueError('phase sample is not a unique verified output exposure')
        output_index = int(matches[0])
        exposure = clock_frames[output_index]
        if exposure.get('outputFrameIndex') != output_index:
            raise ValueError('verified output exposure identity is invalid')
        fit = fit_by_source.get(exposure.get('sourceFrameIndex'))
        source_time = exposure.get('sourceTimeSec')
        if (fit is None or not isinstance(fit[1], (int, float))
                or not np.isfinite(fit[1])
                or not isinstance(source_time, (int, float)) or not np.isfinite(source_time)
                or abs(fit[1] - source_time) > 1e-6):
            raise ValueError('phase exposure is not bound to the fit source clock')
        resolved.append(fit[0])
    if any(right <= left for left, right in zip(resolved, resolved[1:])):
        raise ValueError('phase samples do not map to distinct ordered fit frames')
    mapped = []
    for run in runs:
        if not isinstance(run, dict) or run.get('phase') not in ('high', 'low'):
            raise ValueError('source movement phase is malformed')
        indices = [run.get(key) for key in ('startFrameIndex', 'extremumFrameIndex', 'endFrameIndex')]
        if (any(type(i) is not int or not 0 <= i < len(resolved) for i in indices)
                or not indices[0] <= indices[1] <= indices[2]):
            raise ValueError('source movement phase indices are invalid')
        mapped.append((run['phase'], *(resolved[i] for i in indices)))
    return tuple(mapped)


def audit_inferred_support_source(
        payload, points, names, *, exercise_motion_contract,
        source_foot_support_evidence, source_pose, selected_video_path,
        frame_positions=None):
    """Verify source provenance and return an in-process-only audit authority.

    This deliberately permits *unknown* source contact when the approved
    contract permits inference, but rejects a visible no-contact review.
    """
    from .contract_support import body_support_contract_evidence_status
    from ...contracts.exercise_definition import exercise_motion_contract_prompt_sha256
    from ..anatomy.pose_reference import load_verified_source_pose_reference
    from .surface_evidence import verify_body_surface_contact_evidence
    from ...infrastructure.verified_frame_clock import load_verified_source_frame_clock

    # Candidate coordinates are accepted only to validate the input shape and
    # caller's frame mapping. They do not authenticate source-review receipts:
    # optimizers must be free to move the candidate while this token remains
    # tied to the immutable selected source and clock.
    inferred_support_candidate_identity(payload, points, names, frame_positions=frame_positions)
    identity = inferred_support_source_identity(payload)
    reference = payload['sourcePoseCameraReference']
    mapping = reference['sourceTimelineMapping']
    video_path = Path(selected_video_path).expanduser().resolve()
    if not video_path.is_file():
        raise ValueError('selected source video is unavailable')
    if hashlib.sha256(video_path.read_bytes()).hexdigest() != identity['selectedSegmentSha256']:
        raise ValueError('selected source video digest mismatch')
    receipt_path = Path(mapping['selectedFrameClockReceiptPath']).expanduser().resolve()
    if hashlib.sha256(receipt_path.read_bytes()).hexdigest() != identity['sourceFrameClockReceiptSha256']:
        raise ValueError('source frame clock receipt digest mismatch')
    receipt = json.loads(receipt_path.read_text(encoding='utf-8'))
    # Clock receipts bind to their original outputVideoPath. The selected
    # segment may be a relocated byte-identical copy; verify its digest above.
    clock = load_verified_source_frame_clock(
        receipt_path, expected_video_path=Path(receipt['outputVideoPath']))
    if str(clock.get('outputVideoSha256') or '').casefold() != identity['selectedSegmentSha256']:
        raise ValueError('source frame clock video digest mismatch')
    pose_path = Path(mapping['sourcePoseReferencePath']).expanduser().resolve()
    pose_digest = hashlib.sha256(pose_path.read_bytes()).hexdigest()
    if mapping.get('sourcePoseReferenceSha256') != pose_digest:
        raise ValueError('source pose mapping digest mismatch')
    verified_pose = load_verified_source_pose_reference(pose_path, video_path)
    if (not isinstance(verified_pose, dict)
            or source_pose != payload.get('sourcePoseReference')
            or source_pose != verified_pose):
        raise ValueError('source pose reference is unavailable or mismatched')
    selection_path = Path(mapping['selectionReceiptPath']).expanduser().resolve()
    if hashlib.sha256(selection_path.read_bytes()).hexdigest() != mapping.get('selectionReceiptSha256'):
        raise ValueError('source selection receipt digest mismatch')
    selection = json.loads(selection_path.read_text(encoding='utf-8'))
    selected_contract = selection.get('exerciseMotionContract')
    if not isinstance(exercise_motion_contract, dict) or not (
            exercise_motion_contract.get('bodySupportRequirements') or {}).get('required'):
        raise ValueError('approved required body-support contract is unavailable')
    if (not isinstance(selected_contract, dict)
            or exercise_motion_contract != payload.get('exerciseMotionContract')
            or exercise_motion_contract_prompt_sha256(exercise_motion_contract)
            != exercise_motion_contract_prompt_sha256(selected_contract)):
        raise ValueError('exercise body-support contract binding mismatch')
    definition = ((selected_contract.get('motionContext') or {}).get('exerciseDefinition') or {})
    if (definition.get('review') or {}).get('status') != 'approved':
        raise ValueError('exercise body-support contract is not approved')
    selected_evidence = ((selection.get('exactSourcePhaseValidation') or {})
                         .get('sourceFootSupportEvidence') or {})
    if (not isinstance(source_foot_support_evidence, dict)
            or source_foot_support_evidence != payload.get('sourceFootSupportEvidence')
            or any(source_foot_support_evidence.get(key) != selected_evidence.get(key)
                   for key in ('sourceVideoSha256', 'contacts', 'supportContacts',
                               'footPatchEvidence', 'sourceMaterialStationarityEvidence',
                               'sourceRegionMaterialStationarityEvidence',
                               'stationarySoleIntervalReview',
                               'bodySurfaceContactEvidence', 'bodySupportObservation'))):
        raise ValueError('source support evidence binding mismatch')
    status = body_support_contract_evidence_status(
        selected_contract, selected_evidence,
        source_pose=verified_pose, selected_video_path=video_path)
    if status.get('status') != 'insufficient_evidence':
        raise ValueError('source support status is not the expected unresolved inference case')
    required = exercise_motion_contract['bodySupportRequirements']['required']
    surfaces = {(item.get('region'), item.get('surface'))
                for item in required if isinstance(item, dict)}
    if not surfaces:
        raise ValueError('required body-support region/surface is missing')
    pending = status.get('pendingInferenceRequirements') or []
    if not pending or any(item.get('observedStates') != ['unknown'] for item in pending):
        raise ValueError('unresolved support lacks source-bound unknown evidence')
    pending_ids = {contact_id for item in pending for contact_id in item.get('reviewContactIds', [])}
    reviews = ((selected_evidence.get('bodySurfaceContactEvidence') or {})
               .get('reviews') or [])
    contradictions = []
    verified_ids = set()
    for review in reviews:
        record = review.get('record') if isinstance(review, dict) else None
        if not isinstance(record, dict) or review.get('contactId') not in pending_ids:
            continue
        verified = verify_body_surface_contact_evidence(
            _body_surface_verification_input(record), video_path, verified_pose,
            review_receipt_path=review.get('receiptPath'),
            review_receipt_sha256=review.get('receiptSha256'),
            source_pose_reference_path=pose_path,
            source_pose_reference_sha256=pose_digest)
        verified_ids.add(review['contactId'])
        for observation in verified.get('samples') or []:
            state = observation.get('contactState')
            if observation.get('visible') is True and state in {'no_contact', 'no-contact'}:
                region = (record.get('bodyRegion') or {}).get('name')
                surface = observation.get('surfaceId')
                if (region, surface) in surfaces:
                    contradictions.append({'surfaceId': surface, 'activeFrameIndices':
                                           [observation.get('outputFrameIndex')]})
    if contradictions:
        raise ValueError('visible source review contradicts required inferred contact')
    if not pending_ids or verified_ids != pending_ids:
        raise ValueError('required source review receipt is unavailable')
    allowed = {(item['requirement'].get('region'), item['requirement'].get('side'),
                item['requirement'].get('surface')) for item in pending}
    if not allowed or any(not all(isinstance(part, str) and part for part in row)
                          for row in allowed):
        raise ValueError('inferred support requirement binding is malformed')
    selected_phase = selection.get('exactSourcePhaseValidation')
    if (isinstance(selected_phase, dict) and selected_phase.get('passed') is True
            and selected_phase.get('majorPhaseRuns')
            and (selected_phase.get('sourceVideoSha256') != identity['selectedSegmentSha256']
                 or selected_phase.get('sourcePoseReferenceSha256') != pose_digest)):
        raise ValueError('movement phase source or pose identity mismatch')
    phase_clock = _verified_phase_fit_clock(payload, selected_phase, verified_pose, clock)
    return _VerifiedInferredSupportAudit(
        identity, contradictions, _SOURCE_AUDIT_SEAL, allowed_requirements=allowed,
        phase_clock=phase_clock)


def _inferred_surface_sample_indices(indices, payload, sample_count, frame_positions):
    """Map inferred keyframe activity onto the caller's playback clock."""
    source_count = len(payload.get('frames') or []) or sample_count
    if (not isinstance(indices, list) or not indices
            or any(type(index) is not int or index < 0 or index >= source_count
                   for index in indices)
            or len(set(indices)) != len(indices)):
        raise ValueError('inferred contact frame binding is invalid')
    positions = (np.arange(sample_count, dtype=float) if frame_positions is None
                 else np.asarray(frame_positions, dtype=float))
    if positions.shape != (sample_count,) or not np.isfinite(positions).all():
        raise ValueError('inferred contact playback clock is invalid')
    cyclic = bool((payload.get('loop') or {}).get('enabled'))
    upper = source_count if cyclic else source_count - 1
    if np.any(positions < 0.) or np.any(positions >= upper if cyclic else positions > upper):
        raise ValueError('inferred contact playback clock is outside the fit')
    first = np.floor(positions).astype(int)
    nearest = np.rint(positions).astype(int)
    exact = np.isclose(positions, nearest, atol=1e-9, rtol=0.)
    first[exact] = nearest[exact] % source_count if cyclic else nearest[exact]
    last = (first + 1) % source_count if cyclic else np.minimum(first + 1, source_count - 1)
    active = np.zeros(source_count, dtype=bool)
    active[indices] = True
    rows = np.flatnonzero(active[first] & (exact | active[last]))
    if not len(rows):
        raise ValueError('inferred contact has no playback samples')
    return rows.tolist()


def verify_inferred_support_geometry(
        payload, points, names, hypothesis, *, candidate_identity,
        source_audit, frame_positions=None, tolerance_meters=TOLERANCE_METERS):
    """Numerically test an authorized inferred finite support surface.

    Schema v1 ``hypothesis`` fields:
      ``kind='inferred_support_geometry_hypothesis'``,
      ``schemaVersion=1``, ``status='authorized_inference'``,
      ``identity`` (the mapping returned by
      :func:`inferred_support_candidate_identity`),
      ``surfaces=[{surfaceId, bodyRegion:{name, side}, sourceSurface,
      normal, planeOffsetMeters, polygonMeters,
      contactPoints:[{jointName, activeFrameIndices}]}]``.

    ``source_audit`` must be the independently verified audit for the selected
    source and candidate, with matching ``identity`` and a ``contradictions``
    list. Each contradiction names ``surfaceId`` and ``activeFrameIndices``.
    This function only returns a geometry result; it never changes source
    evidence, contact labels, or approval flags.
    """
    result = {
        'schemaVersion': 1,
        'kind': 'inferred_support_geometry_verification',
        'sourceApproval': False,
        'geometryApproval': False,
        'passed': False,
        'rejectionReasons': [],
    }

    def reject(reason):
        result['rejectionReasons'].append(reason)

    try:
        points = np.asarray(points, dtype=float)
        names = list(names)
        if (points.ndim != 3 or points.shape[1:] != (len(names), 3)
                or not len(points) or not np.isfinite(points).all()):
            raise ValueError('candidate geometry is malformed')
        if not isinstance(candidate_identity, dict):
            raise ValueError('candidate identity is missing')
        actual_identity = inferred_support_candidate_identity(
            payload, points, names, frame_positions=frame_positions)
        if candidate_identity != actual_identity:
            raise ValueError('candidate/source/clock identity mismatch')
        if (not isinstance(hypothesis, dict)
                or hypothesis.get('schemaVersion') != 1
                or hypothesis.get('kind') != 'inferred_support_geometry_hypothesis'
                or hypothesis.get('status') != 'authorized_inference'):
            raise ValueError('inferred geometry hypothesis is missing or unauthorized')
        if hypothesis.get('identity') != actual_identity:
            raise ValueError('inferred geometry hypothesis identity mismatch')
        if (not isinstance(source_audit, _VerifiedInferredSupportAudit)
                or source_audit._seal is not _SOURCE_AUDIT_SEAL
                or source_audit.status != 'verified'
                or source_audit.identity != inferred_support_source_identity(payload)):
            raise ValueError('source contradiction audit is missing or mismatched')
        if not isinstance(source_audit.contradictions, list):
            raise ValueError('source contradiction inventory is malformed')
        tolerance = float(tolerance_meters)
        if not np.isfinite(tolerance) or tolerance <= 0 or tolerance > .02:
            raise ValueError('support geometry tolerance is invalid')
        surfaces = hypothesis.get('surfaces')
        if not isinstance(surfaces, list) or not surfaces:
            raise ValueError('inferred support surfaces are missing')
        if len({surface.get('surfaceId') for surface in surfaces
                if isinstance(surface, dict)}) != len(surfaces):
            raise ValueError('inferred support surface identity is missing or duplicated')

        measured = []
        matched_requirements = set()
        for surface in surfaces:
            if not isinstance(surface, dict):
                raise ValueError('inferred support surface is malformed')
            surface_id = surface.get('surfaceId')
            region = surface.get('bodyRegion') or {}
            requirement = (region.get('name'), region.get('side'), surface.get('sourceSurface'))
            if requirement not in source_audit.allowed_requirements:
                raise ValueError('inferred surface is not bound to a pending support requirement')
            matched_requirements.add(requirement)
            normal = np.asarray(surface.get('normal'), dtype=float)
            offset = float(surface.get('planeOffsetMeters'))
            polygon = np.asarray(surface.get('polygonMeters'), dtype=float)
            contacts = surface.get('contactPoints')
            if (not isinstance(surface_id, str) or not surface_id
                    or normal.shape != (3,) or not np.isfinite(normal).all()
                    or abs(float(np.linalg.norm(normal)) - 1.) > 1e-4
                    or not np.isfinite(offset)
                    or polygon.ndim != 2 or polygon.shape[0] < 3 or polygon.shape[1] != 3
                    or not np.isfinite(polygon).all()
                    or not isinstance(contacts, list) or not contacts):
                raise ValueError('inferred support surface geometry is malformed')
            if np.max(np.abs(polygon @ normal - offset)) > tolerance:
                raise ValueError('support polygon is not on its declared plane')
            origin = polygon[0]
            basis_u = polygon[1] - origin
            basis_length = float(np.linalg.norm(basis_u))
            if basis_length <= 1e-8:
                raise ValueError('support polygon is degenerate')
            basis_u /= basis_length
            basis_v = np.cross(normal, basis_u)
            basis_v_length = float(np.linalg.norm(basis_v))
            if basis_v_length <= 1e-8:
                raise ValueError('support polygon is degenerate')
            basis_v /= basis_v_length
            polygon_2d = np.column_stack(((polygon-origin) @ basis_u,
                                          (polygon-origin) @ basis_v))
            if abs(_polygon_signed_area(polygon_2d)) <= 1e-8:
                raise ValueError('support polygon has no finite area')

            def inside_polygon(point_2d):
                x, y = point_2d
                inside = False
                j = len(polygon_2d) - 1
                for i in range(len(polygon_2d)):
                    xi, yi = polygon_2d[i]
                    xj, yj = polygon_2d[j]
                    if ((yi > y) != (yj > y)
                            and x < (xj-xi) * (y-yi) / (yj-yi) + xi):
                        inside = not inside
                    j = i
                return inside

            active_by_surface = set()
            max_gap, max_penetration = 0., 0.
            if 'activationWeights' in surface:
                # Fitted weights must serialize the exact discrete timing the
                # geometry checker will inspect; a diffuse relaxed solution
                # must not silently become an observed contact episode.
                weights = np.asarray(surface['activationWeights'], dtype=float)
                if (weights.shape != (len(payload.get('frames') or []),)
                        or not np.isfinite(weights).all()
                        or np.any((weights != 0.) & (weights != 1.))):
                    raise ValueError('serialized inferred support timing must be binary')
                declared = set()
                for contact in contacts:
                    if not isinstance(contact, dict) or not isinstance(
                            contact.get('activeFrameIndices'), list):
                        raise ValueError('inferred contact binding is malformed')
                    declared.update(contact['activeFrameIndices'])
                if declared != set(np.flatnonzero(weights).tolist()):
                    raise ValueError('serialized support timing and contact frames differ')
                fit_contract = inferred_support_fit_contract(
                    payload, source_audit=source_audit, requirement=requirement)
                coverage, _ = inferred_support_coverage_margin(
                    payload, weights, source_audit=source_audit, fit_contract=fit_contract)
                if coverage < 0.:
                    raise ValueError('serialized inferred support coverage is insufficient')
            for contact in contacts:
                if (not isinstance(contact, dict)
                        or contact.get('jointName') not in names
                        or not isinstance(contact.get('activeFrameIndices'), list)
                        or not contact['activeFrameIndices']):
                    raise ValueError('inferred contact binding is malformed')
                joint_index = names.index(contact['jointName'])
                indices = _inferred_surface_sample_indices(
                    contact['activeFrameIndices'], payload, len(points), frame_positions)
                active_by_surface.update(indices)
                for frame_index in indices:
                    # Torso support is a native material-surface claim.  A
                    # caller-selected joint is only a timing carrier here; its
                    # position cannot prove that the rendered back touches.
                    if region.get('name') == 'upper_back':
                        continue
                    point = points[frame_index, joint_index]
                    signed_distance = float(point @ normal - offset)
                    max_gap = max(max_gap, max(signed_distance, 0.))
                    max_penetration = max(max_penetration, max(-signed_distance, 0.))
                    projection = point - signed_distance * normal
                    projected_2d = np.array([(projection-origin) @ basis_u,
                                             (projection-origin) @ basis_v])
                    if abs(signed_distance) > tolerance:
                        reject(f'contact_plane_residual:{surface_id}:{frame_index}')
                    if not inside_polygon(projected_2d):
                        reject(f'contact_outside_finite_surface:{surface_id}:{frame_index}')
            native_torso = None
            if region.get('name') == 'upper_back':
                # The exact native checker owns finite-surface contact and
                # whole-torso clearance; its timing is still inferred and is
                # not an observed-contact or movement-acceptance receipt.
                from ...body_surface_geometry import check_native_torso_surface_contact_clearance
                from ...render_geometry import native_torso_material_binding

                if len(polygon) != 4:
                    raise ValueError('native inferred support requires a rectangular surface')
                low, high = polygon_2d.min(axis=0), polygon_2d.max(axis=0)
                corners = np.asarray([[low[0], low[1]], [low[0], high[1]],
                                      [high[0], low[1]], [high[0], high[1]]])
                if (np.any(high - low <= 1e-8)
                        or any(np.min(np.linalg.norm(polygon_2d - corner, axis=1)) > 1e-6
                               for corner in corners)):
                    raise ValueError('native inferred support polygon is not a rectangle')
                source_frames = payload.get('frames') or []
                try:
                    source_points = np.asarray([
                        [frame['sourceJoints'][name] for name in names]
                        for frame in source_frames], dtype=float)
                except (KeyError, TypeError, ValueError) as error:
                    raise ValueError('source torso material binding is unavailable') from error
                if (source_points.ndim != 3 or source_points.shape[1:] != (len(names), 3)
                        or not len(source_points) or not np.isfinite(source_points).all()):
                    raise ValueError('source torso material binding is unavailable')
                center_2d = (low + high) / 2.
                native_surface = {
                    'center': (origin + center_2d[0] * basis_u
                               + center_2d[1] * basis_v).tolist(),
                    'normal': normal.tolist(), 'axisU': basis_u.tolist(),
                    'halfExtents': ((high - low) / 2.).tolist(),
                }
                native_torso = check_native_torso_surface_contact_clearance(
                    points, names, native_surface, sorted(active_by_surface),
                    torso_binding=native_torso_material_binding(source_points, names),
                    tolerance_meters=min(tolerance, .002))
                result['timingApproval'] = False
                if not native_torso['passed']:
                    reject(f'native_torso_surface_failed:{surface_id}')
            for contradiction in source_audit.contradictions:
                if (not isinstance(contradiction, dict)
                        or not isinstance(contradiction.get('activeFrameIndices'), list)):
                    raise ValueError('source contradiction record is malformed')
                positions = (np.arange(len(points), dtype=float) if frame_positions is None
                             else np.asarray(frame_positions, dtype=float))
                active_source_positions = {positions[index] for index in active_by_surface}
                if (contradiction.get('surfaceId') == surface_id
                        and active_source_positions.intersection(
                            contradiction['activeFrameIndices'])):
                    reject(f'source_contradicts_inferred_contact:{surface_id}')
            if native_torso is not None:
                clearances = [row['minimumTorsoClearance'] for row in native_torso['frames']
                              if row['minimumTorsoClearance'] is not None]
                minimum_clearance = min(clearances) if clearances else None
            else:
                clearance_names = surface.get('clearanceJointNames')
                if (not isinstance(clearance_names, list) or not clearance_names
                        or any(name not in names for name in clearance_names)):
                    raise ValueError('support non-penetration bindings are missing or invalid')
                clearance = points[:, [names.index(name) for name in clearance_names]]
                signed_clearance = np.einsum('fji,i->fj', clearance, normal) - offset
                minimum_clearance = float(np.min(signed_clearance))
                if minimum_clearance < -tolerance:
                    reject(f'non_contact_geometry_penetrates_surface:{surface_id}')
            measured.append({
                'surfaceId': surface_id,
                'contactFrameCount': len(active_by_surface),
                'maximumGapMeters': max_gap,
                'maximumPenetrationMeters': max_penetration,
                'minimumClearanceMeters': minimum_clearance,
                **({'nativeTorsoSurface': native_torso,
                    'timingProvenance': 'inferred_not_source_approved'}
                   if native_torso is not None else {}),
            })
        if matched_requirements != source_audit.allowed_requirements:
            raise ValueError('inferred support requirements are incomplete')
        if not hypothesis.get('surfaces'):
            reject('inferred_support_surfaces_missing')
        result['surfaces'] = measured
        result['candidateIdentity'] = actual_identity
        result['toleranceMeters'] = tolerance
        result['passed'] = not result['rejectionReasons']
        # A geometric pass is deliberately not a source or overall acceptance.
        result['geometryApproval'] = result['passed']
        return result
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError) as error:
        reject(str(error))
        return result


def validate_inferred_body_support_playback(payload, originals, points, names, cursors):
    """Verify a candidate-bound inferred surface on stored and playback poses.

    The source audit is reconstructed from the retained receipts, never from a
    serialized approval flag. Dense identity is derived only after the stored
    candidate identity and geometry have independently passed.
    """
    hypothesis = payload.get('inferredBodySupportGeometry')
    if hypothesis is None:
        return {'applicable': False, 'passed': True}
    result = {'applicable': True, 'passed': False, 'sourceApproval': False}
    try:
        surfaces = hypothesis.get('surfaces') if isinstance(hypothesis, dict) else None
        if (not isinstance(surfaces, list) or not surfaces
                or any(not isinstance(surface, dict) or 'activationWeights' not in surface
                       for surface in surfaces)):
            raise ValueError('serialized inferred support timing is required')
        mapping = (payload.get('sourcePoseCameraReference') or {}).get('sourceTimelineMapping') or {}
        audit = audit_inferred_support_source(
            payload, originals, names,
            exercise_motion_contract=payload.get('exerciseMotionContract'),
            source_foot_support_evidence=payload.get('sourceFootSupportEvidence'),
            source_pose=payload.get('sourcePoseReference'),
            selected_video_path=mapping.get('selectedSegmentPath'))
        identity = inferred_support_candidate_identity(payload, originals, names)
        stored = verify_inferred_support_geometry(
            payload, originals, names, hypothesis, candidate_identity=identity,
            source_audit=audit)
        result['stored'] = stored
        if not stored['passed']:
            return result
        dense_identity = inferred_support_candidate_identity(
            payload, points, names, frame_positions=cursors)
        dense_hypothesis = deepcopy(hypothesis)
        dense_hypothesis['identity'] = dense_identity
        dense = verify_inferred_support_geometry(
            payload, points, names, dense_hypothesis, candidate_identity=dense_identity,
            source_audit=audit, frame_positions=cursors)
        result['densePlayback'] = dense
        result['passed'] = dense['passed'] is True
    except (AttributeError, KeyError, TypeError, ValueError, OSError, OverflowError) as error:
        result['error'] = str(error)
    return result


def _polygon_signed_area(points_2d):
    x, y = points_2d[:, 0], points_2d[:, 1]
    return .5 * float(np.sum(x * np.roll(y, -1) - y * np.roll(x, -1)))
