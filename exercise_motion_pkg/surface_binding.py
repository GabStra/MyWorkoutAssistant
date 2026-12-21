"""Bind body surface records and native axes to the fitted pose and frame clock."""
from __future__ import annotations

import json
import numpy as np
from .kinematic_policy import SUPPORT_TOLERANCE_METERS as TOLERANCE_METERS


def _required_body_surface_direct_contact_ids(source_evidence):
    if not isinstance(source_evidence, dict):
        return set()
    bundle = source_evidence.get('bodySurfaceContactEvidence') or {}
    if not isinstance(bundle, dict):
        return set()
    required = set()
    for index, review in enumerate(bundle.get('reviews') or []):
        if not isinstance(review, dict):
            continue
        requirement = review.get('requirement') or {}
        record = review.get('record') or {}
        if not isinstance(requirement, dict):
            continue
        if (requirement.get('disposition') == 'required'
                and isinstance(record, dict)):
            contact_id = str(review.get('contactId') or record.get('contactId') or '')
            required.add(contact_id or f'<missing-required-contact-id:{index}>')
    return required


def _is_deferred_body_surface_geometry_error(error):
    return ('required_contact_binding_missing' in error
            or 'geometry_binding_missing' in error)


def _body_surface_verification_input(record):
    """Keep legacy model visibility claims raw but non-authoritative."""
    if record.get('visibilityAdjudication') is not None:
        return record
    verification_record = json.loads(json.dumps(record))
    for row in verification_record['sourceEvidence']['observations']:
        row['visible'] = False
    return verification_record


def _body_surface_contact_records(payload, source_evidence):
    """Bind inferred surface geometry to the exact observed source record."""
    if not isinstance(source_evidence, dict):
        return [], ['body_surface_contact_source_evidence_malformed']
    support = source_evidence.get('bodySupport') or {}
    if not isinstance(support, dict):
        return [], ['body_surface_contact_support_container_malformed']
    raw_records = support.get('bodySurfaceContacts')
    errors = []
    required_review_ids = _required_body_surface_direct_contact_ids(source_evidence)
    frame_positions = source_evidence.get('_fitFrameStateIndices')
    if not (isinstance(frame_positions, list)
            and len(frame_positions) == len(payload.get('frames') or [])):
        frame_positions = None
    if raw_records is None:
        raw_records = []
    if not isinstance(raw_records, list):
        return [], ['body_surface_contact_records_malformed']
    if not raw_records and not required_review_ids:
        return [], []
    reference = payload.get('sourcePoseCameraReference') or {}
    if not isinstance(reference, dict):
        return [], ['body_surface_contact_camera_mapping_unavailable']
    timeline = reference.get('sourceTimelineMapping') or {}
    source_pose = reference.get('sourcePose') or {}
    camera = reference.get('camera') or {}
    if not all(isinstance(value, dict) for value in (timeline, source_pose, camera)):
        return [], ['body_surface_contact_camera_mapping_unavailable']
    assignment = camera.get('bilateralAssignment')
    if assignment not in {'identity', 'swapped'}:
        return [], ['body_surface_contact_camera_mapping_unavailable']
    bundle = source_evidence.get('bodySurfaceContactEvidence') or {}
    if not isinstance(bundle, dict):
        return [], ['body_surface_contact_source_review_malformed']
    digest = str(timeline.get('selectedSegmentSha256') or '').casefold()
    pose_digest = str(timeline.get('sourcePosePayloadSha256') or '').casefold()
    clock_digest = str(timeline.get('selectedFrameClockReceiptSha256') or '').casefold()
    if (not digest or digest != str(source_pose.get('sourceVideoSha256') or '').casefold()
            or str(bundle.get('sourceVideoSha256') or '').casefold() != digest):
        return [], ['body_surface_contact_source_video_mapping_mismatch']
    if bundle.get('status') != 'observed':
        return [], ['body_surface_contact_source_review_unresolved']

    from .body_surface_contacts import normalize_body_surface_contact

    review_rows = bundle.get('reviews') or []
    if not isinstance(review_rows, list):
        return [], ['body_surface_contact_source_review_malformed']
    reviews = {item.get('contactId'): item for item in review_rows
               if isinstance(item, dict) and item.get('contactId')}
    raw_ids = {row.get('contactId') for row in raw_records if isinstance(row, dict)}
    missing_required_ids = required_review_ids - raw_ids
    validation_records = [(row, True) for row in raw_records]
    validation_records.extend((reviews[contact_id].get('record'), False)
                              for contact_id in missing_required_ids
                              if contact_id in reviews)
    normalized = []
    normalized_ids = set()
    for index, (raw, has_geometry_binding_record) in enumerate(validation_records):
        try:
            record = normalize_body_surface_contact(raw)
        except (TypeError, ValueError) as exc:
            errors.append(f'body_surface_contact_record_{index}_invalid:{exc}')
            continue
        source = record['sourceEvidence']
        if (source['sourceVideoSha256'].casefold() != digest
                or source['sourcePosePayloadSha256'].casefold() != pose_digest
                or source['sourceFrameClockReceiptSha256'].casefold() != clock_digest):
            errors.append(f'body_surface_contact_record_{index}_source_mapping_mismatch')
            continue
        review = reviews.get(record['contactId'])
        reviewed = review.get('record') if isinstance(review, dict) else None
        if (not isinstance(reviewed, dict) or review.get('status') != 'observed'
                or any(reviewed.get(key) != record.get(key) for key in
                       ('contactId', 'bodyRegion', 'contactMode', 'sourceEvidence',
                        'visibilityAdjudication'))):
            errors.append(f'body_surface_contact_record_{index}_does_not_match_review')
            continue
        coverage = review.get('coverage') or {}
        source_rows = source['observations']
        if (coverage.get('allCanonicalPoseFramesObserved') is not True
                or coverage.get('canonicalPoseFrameCount') != len(source_rows)
                or sorted(row['sourcePoseFrameIndex'] for row in source_rows)
                != list(range(len(source_rows)))):
            errors.append(f'body_surface_contact_record_{index}_source_coverage_incomplete')
            continue
        receipt_path = review.get('receiptPath')
        receipt_sha = review.get('receiptSha256')
        try:
            selected_video_path = timeline.get('selectedSegmentPath')
            pose_reference_path = timeline.get('sourcePoseReferencePath')
            pose_reference_sha = timeline.get('sourcePoseReferenceSha256')
            if not selected_video_path or not pose_reference_path or not pose_reference_sha:
                raise ValueError('exact selected source pose/video paths are unavailable')
            # Legacy records sometimes persisted a model-inferred visible=True.
            # It is not visibility authority. Normalize only the verifier input;
            # never mutate or persist the original raw observation.
            from .body_surface_evidence import verify_body_surface_contact_evidence
            verified = verify_body_surface_contact_evidence(
                _body_surface_verification_input(record), selected_video_path, source_pose,
                review_receipt_path=receipt_path,
                review_receipt_sha256=receipt_sha,
                source_pose_reference_path=pose_reference_path,
                source_pose_reference_sha256=pose_reference_sha)
            verified_coverage = verified.get('coverage') or {}
            verified_samples = verified.get('samples') or []
            if (verified_coverage.get('allCanonicalPoseFramesObserved') is not True
                    or verified_coverage.get('canonicalPoseFrameCount') != len(source_rows)
                    or len(verified_samples) != len(source_rows)
                    or any(row.get('visible') is not True
                           or row.get('contactState') != 'direct_contact'
                           for row in verified_samples)):
                raise ValueError(
                    'source contact evidence lacks complete visible direct-contact coverage')
            # Geometry consumes a derived, local effective view. The authored
            # record and the immutable raw review receipt remain untouched.
            effective_by_id = {row['sampleId']: row for row in verified_samples}
            record = json.loads(json.dumps(record))
            for row in record['sourceEvidence']['observations']:
                effective = effective_by_id.get(row['sampleId'])
                if effective is None:
                    raise ValueError('verified effective sample inventory differs from source record')
                row['contactState'] = effective['contactState']
                row['visible'] = effective['visible']
        except (OSError, TypeError, KeyError, ValueError, json.JSONDecodeError) as exc:
            errors.append(f'body_surface_contact_record_{index}_receipt_invalid:{exc}')
            continue

        # A caller-observed support surface is resolved onto the fitted native
        # mesh here, where the reconstructed body material actually exists.
        if (record.get('patchBinding') is None
                and isinstance(record.get('surfaceEstimate'), dict)):
            try:
                record = _bind_body_surface_contact_for_payload(
                    payload, record, frame_positions=frame_positions)
                has_geometry_binding_record = True
            except (KeyError, TypeError, ValueError, IndexError) as exc:
                errors.append(
                    f'body_surface_contact_record_{index}_binding_unavailable:{exc}')
                continue

        # Contact geometry is expressed in source anatomical labels. Match the
        # reviewed identity first, then map side-qualified primitive IDs into
        # the fitted rig's bilateral assignment.
        if assignment == 'swapped':
            side = record['bodyRegion']['side']
            if side in {'left', 'right'}:
                record['bodyRegion']['side'] = 'right' if side == 'left' else 'left'
            if record.get('patchBinding') is not None:
                primitive = record['patchBinding']['primitiveId']
                record['patchBinding']['primitiveId'] = primitive.replace(
                    'left_', '__side__').replace('right_', 'left_').replace('__side__', 'right_')
        if not has_geometry_binding_record:
            continue
        if record.get('patchBinding') is None or record.get('surfaceEstimate') is None:
            errors.append(f'body_surface_contact_record_{index}_geometry_binding_missing')
        normalized.append(record)
        normalized_ids.add(record['contactId'])
    if not required_review_ids.issubset(normalized_ids):
        errors.append('body_surface_required_contact_binding_missing')
    return normalized, errors


def observed_foot_patch_stationarity_threshold(body_span: float) -> float:
    """Return the body-relative local-range limit used for observed shoe patches."""
    return TOLERANCE_METERS / max(float(body_span), 1e-9)


def support_evidence(payload, *, materialized=None):
    from .body_support_observation import materialize_stationary_sole_support
    # The fitter uses a temporally materialized motion-space view. Rebuild that
    # same view for downstream geometry checks so cached full-clip foot anchors
    # cannot outlive contradictory or incomplete contact observations.
    if materialized is None:
        materialized = materialize_stationary_sole_support(payload)
    support = dict(materialized.get('bodySupport', {}))
    if 'nativeFootGeometry' in payload:
        from .native_foot_geometry import validated_native_foot_geometry
        native_foot_geometry = validated_native_foot_geometry(
            payload.get('nativeFootGeometry'))
        if native_foot_geometry is None:
            support.setdefault('_bodySurfaceContactErrors', []).append(
                'native_foot_geometry_invalid')
        else:
            support['nativeFootGeometry'] = native_foot_geometry
    body_surface_contacts, body_surface_errors = _body_surface_contact_records(
        payload, payload.get('sourceFootSupportEvidence') or {})
    # Never leave unverified source records in the materialized support view.
    # In particular, an invalid visibility receipt must not survive merely
    # because the verified projection is empty.
    support['bodySurfaceContacts'] = body_surface_contacts
    if body_surface_errors:
        errors = support.setdefault('_bodySurfaceContactErrors', [])
        errors.extend(error for error in body_surface_errors if error not in errors)
    required_surface_ids = _required_body_surface_direct_contact_ids(
        payload.get('sourceFootSupportEvidence') or {})
    if required_surface_ids:
        support['_bodySurfaceGenericRequired'] = True
        support['required'] = True
        source_errors = [error for error in body_surface_errors
                         if not _is_deferred_body_surface_geometry_error(error)]
        support['_bodySurfaceSourceBound'] = not source_errors
        support['_bodySurfaceGeometryPending'] = bool(body_surface_errors)
        support['status'] = 'confirmed' if not source_errors else 'unknown'
        if not any(support.get(key) for key in (
                'stationaryJoints', 'soleContacts', 'coplanarGroups', 'nonPenetrationChains')):
            support['_bodySurfaceOnlyRequired'] = True
    from .shoe_regions import calibrated_region_contacts
    regions = calibrated_region_contacts(payload)
    if regions:
        support.update(required=True, status='confirmed', materialRegionContacts=regions)
        support.setdefault('stationaryJoints', [])
    # Geometry residuals and their downstream validators need the same mapped
    # per-frame contact authority as the fitter. A bodySupport summary alone
    # loses releases and unknown frames at the edges of a source interval.
    for key in ('contacts', 'supportContacts', 'feet', 'footPatchEvidence',
                '_fitFrameStateIndices', '_fitFrameCount'):
        if key in materialized:
            support[key] = materialized[key]
    fixed_rig = payload.get('fixedRig') or {}
    contact_tracks = fixed_rig.get('contactFootTracks') if isinstance(fixed_rig, dict) else None
    if isinstance(contact_tracks, dict) and contact_tracks.get('version') == 2:
        try:
            from .contact_tracks import _validated_native_side_track
            frame_count = len(fixed_rig.get('coordinates') or [])
            if frame_count < 2:
                raise ValueError('native material contact rig has too few frames')
            for side in ('left', 'right'):
                if side in contact_tracks:
                    _validated_native_side_track(contact_tracks[side], frame_count, side)
            support['_nativeFootMaterialTracks'] = contact_tracks
            if support.get('nativeFootGeometry') is None:
                raise ValueError('native material contact lacks validated nativeFootGeometry')
            from .shoe_geometry import foot_scale_from_pose
            first_points = np.asarray([payload['frames'][0]['joints'][name]
                                       for name in payload['jointNames']], dtype=float)
            support['_nativeFootScale'] = float(foot_scale_from_pose(first_points, payload['jointNames']))
            from .contact_tracks import validate_native_contact_track_geometry
            side_axes = {side: np.asarray(contact_tracks[side]['sideAxes'], dtype=float)
                         for side in ('left', 'right') if side in contact_tracks}
            validate_native_contact_track_geometry(
                np.asarray([[frame['joints'][name] for name in payload['jointNames']]
                            for frame in payload['frames']], dtype=float),
                payload['jointNames'], side_axes, contact_tracks,
                support['nativeFootGeometry'], support['_nativeFootScale'])
        except (KeyError, TypeError, ValueError, IndexError) as exc:
            support.pop('_nativeFootMaterialTracks', None)
            support.pop('_nativeFootScale', None)
            support['_nativeFootMaterialErrors'] = [str(exc)]
    pitches = payload.get('footRestPitchRadians')
    if isinstance(pitches, dict):
        support = dict(support)
        support['materialFootRestPitchRadians'] = pitches
    from .support_answers import validated_body_support_answer
    observed = materialized.get('bodySupportObservation') or {}
    observation = (validated_body_support_answer(observed) or {}) if (
        support.get('sourceVideoSha256') and
        support.get('sourceVideoSha256') == observed.get('sourceVideoSha256')) else {}
    floor = payload.get('renderFloorY')
    joints = [name for name in support.get('stationaryJoints', [])
              if name in {'left_knee', 'right_knee'}
              and observation.get(name.split('_')[0]+'Knee') == 'stationary_support'
              and observation.get(name.split('_')[0]+'KneeContactSurface') == 'floor']
    if joints and not (isinstance(floor, (int, float)) and np.isfinite(floor)):
        support['_materialFloorUnresolved'] = True
    if isinstance(floor, (int, float)) and np.isfinite(floor):
        if payload.get('frames'):
            # Preserve native shoe orientation/contact authority, including unknowns.
            support['_materialShoePayload'] = payload
        if joints and payload.get('frames'):
            from .render_geometry import material_leg_sides
            frames = payload['frames']
            support['_floorMaterialContacts'] = joints
            support['_renderFloorY'] = float(floor)
            support['_materialLoopable'] = bool((payload.get('loop') or {}).get('enabled'))
            support['_materialLegSides'] = material_leg_sides(frames, loopable=bool((payload.get('loop') or {}).get('enabled')))
            support['_materialFloorUnresolved'] = any(
                joint.split('_')[0]+'_knee->'+joint.split('_')[0]+'_ankle' not in row
                for joint in joints for row in support['_materialLegSides'])
            from .render_geometry import material_body_axes
            material_points = np.asarray([[frame['joints'][name] for name in payload['jointNames']] for frame in frames])
            support['_materialBodyAxes'] = material_body_axes(material_points, payload['jointNames'])
            support['_materialReferencePoints'] = material_points
            support['_materialSegmentLengths'] = {
                side: [float(np.linalg.norm(np.asarray(frames[0]['joints'][side+'_'+b])-
                                            frames[0]['joints'][side+'_'+a]))
                       for a,b in [('hip','knee'),('knee','ankle')]]
                for side in ('left','right')}
    return support


def evidence_is_complete(evidence, names):
    if evidence.get('_materialFloorUnresolved'):
        return False
    stationary = evidence.get('stationaryJoints') or []
    generic_contacts = evidence.get('bodySurfaceContacts') or []
    generic_complete = bool(generic_contacts) and (
        evidence.get('_bodySurfaceSourceBound') is True
        and not evidence.get('_bodySurfaceGeometryPending')
        and not evidence.get('_bodySurfaceContactErrors')
        and all(isinstance(contact.get('patchBinding'), dict)
                and isinstance(contact.get('surfaceEstimate'), dict)
                for contact in generic_contacts))
    if ((not stationary and not evidence.get('materialRegionContacts') and not generic_complete)
            or not set(stationary).issubset(names)):
        return False
    if evidence.get('_bodySurfaceGenericRequired') and not generic_complete:
        return False
    for group in evidence.get('coplanarGroups', []) + evidence.get('nonPenetrationChains', []) + evidence.get('soleContacts', []):
        try:
            normal = np.asarray(group.get('normal', []), dtype=float)
        except (TypeError, ValueError):
            return False
        joints = group.get('joints', []) + group.get('endpoints', [])
        if (normal.shape != (3,) or not np.isfinite(normal).all() or np.linalg.norm(normal) < 1e-8
                or not joints or not set(joints).issubset(names)):
            return False
    if any(len(group.get('joints', [])) < (1 if 'planeOffsetMeters' in group else 2)
           or group.get('anchorJoint', group['joints'][0]) not in group['joints']
           for group in evidence.get('coplanarGroups', [])):
        return False
    for group in evidence.get('coplanarGroups', []):
        if 'planeOffsetMeters' in group:
            try:
                if not np.isfinite(float(group['planeOffsetMeters'])):
                    return False
            except (TypeError, ValueError):
                return False
    if any(len(chain.get('endpoints', [])) != 2 or not chain.get('joints')
           for chain in evidence.get('nonPenetrationChains', [])):
        return False
    if any(len(contact.get('joints', [])) != 3 for contact in evidence.get('soleContacts', [])):
        return False
    return True


def _body_surface_contact_fit_points(payload):
    """Return fitted world points and names for native body-surface meshes."""
    names = list(payload.get("jointNames") or [])
    frames = payload.get("frames") or []
    if not names or not frames:
        raise ValueError("body_surface_contact_fit_skeleton_unavailable")
    points = []
    for frame in frames:
        joints = frame.get("joints") if isinstance(frame, dict) else None
        if not isinstance(joints, dict) or any(name not in joints for name in names):
            raise ValueError("body_surface_contact_fit_skeleton_unavailable")
        points.append([joints[name] for name in names])
    points = np.asarray(points, dtype=float)
    if (points.ndim != 3 or points.shape[2] != 3 or not np.isfinite(points).all()):
        raise ValueError("body_surface_contact_fit_skeleton_unavailable")
    return points, names


def _body_surface_contact_primitive_id(meshes, body_region):
    """Map a source anatomical region to its native body-material primitive.

    The mapping only uses anatomy, never an exercise name. Center regions that
    share the native torso shell point at that shell so the binder selects the
    actual support-facing material triangle.
    """
    name = str((body_region or {}).get("name") or "")
    side = str((body_region or {}).get("side") or "")
    if not name:
        raise ValueError("body_surface_contact_region_unavailable")
    fixed = {"upper_back": "wearTorsoShell:body", "pelvis": "wearTorsoShell:body",
             "head": "wearHeadMaterial:head"}
    if name in fixed and fixed[name] in meshes:
        return fixed[name]
    if side in {"left", "right"}:
        key = f"wearSphere:{side}_{name}"
        if key in meshes:
            return key
    matches = [key for key in meshes
               if key.startswith("wearSphere:") and key.rsplit(":", 1)[-1].endswith(f"_{name}")]
    if len(matches) == 1:
        return matches[0]
    raise ValueError(f"body_surface_contact_primitive_unavailable:{name}")


def _body_surface_contact_source_to_fit_map(record, count, frame_positions=None):
    """Map each active source pose frame onto the fitted-frame index."""
    positions = (np.arange(count, dtype=float) if frame_positions is None
                 else np.asarray(frame_positions, dtype=float))
    if positions.shape != (count,) or not np.isfinite(positions).all():
        raise ValueError("body_surface_contact_fit_clock_invalid")
    mapping = {}
    for row in (record.get("sourceEvidence") or {}).get("observations") or []:
        if row.get("contactState") != "direct_contact" or row.get("visible") is not True:
            continue
        source_index = row.get("sourcePoseFrameIndex")
        if isinstance(source_index, bool) or not isinstance(source_index, int):
            raise ValueError("body_surface_contact_source_frame_index_invalid")
        matches = np.flatnonzero(np.abs(positions - source_index) <= 1e-6)
        if not matches.size:
            raise ValueError("body_surface_contact_source_frame_unmapped")
        for match in matches:
            mapping[source_index] = int(match)
    return mapping


def _bind_body_surface_contact_for_payload(payload, record, *, frame_positions=None):
    """Production caller: bind an observed support plane to the fitted mesh.

    The record must already carry a caller-observed ``surfaceEstimate`` and
    ``geometryProvenance``. This layer owns the reconstructed body mesh, so it
    is the only place a patch binding can be resolved; it never invents a plane
    or contact.
    """
    from .body_surface_geometry import (
        bind_body_surface_contact_to_plane,
        body_surface_primitive_meshes,
    )

    if record.get("patchBinding") is not None:
        return record
    estimate = record.get("surfaceEstimate")
    if not isinstance(estimate, dict):
        raise ValueError("body_surface_contact_surface_estimate_missing")
    points, names = _body_surface_contact_fit_points(payload)
    binding = {}
    native_foot_geometry = payload.get("nativeFootGeometry")
    if native_foot_geometry is not None:
        binding["nativeFootGeometry"] = native_foot_geometry
    meshes = body_surface_primitive_meshes(points, names, binding=binding)
    frame_map = _body_surface_contact_source_to_fit_map(
        record, len(points), frame_positions)
    primitive_id = _body_surface_contact_primitive_id(meshes, record.get("bodyRegion"))
    return bind_body_surface_contact_to_plane(
        record, meshes, primitive_id, estimate,
        frame_map=frame_map,
        geometry_provenance=record.get("geometryProvenance"),
    )


def _native_side_axes_for_coordinates(rig, coordinates, evidence, frame_indices=None,
                                      *, frame_positions=None, wrap=False, publication=True):
    """Apply current FK rotations to carried axes on the actual sample clock.

    A stationary full-sole episode binds one source-measured local material
    axis for its interval. Per-frame world observations can contain small
    basis jitter; transporting each as a different foot-local axis would make
    one rigid shoe deform during a claimed stationary contact.
    """
    if publication and getattr(rig, 'material_frames', None) is not None:
        from .fit_identity import _sampling_payload
        from .material_axes import material_axes
        values = np.asarray(coordinates, dtype=float).reshape(-1, rig.width)
        positions = (frame_positions if frame_positions is not None else
                     frame_indices if frame_indices is not None else np.arange(len(values)))
        # Reference curves are immutable; sampled current q is local and complete
        # for each query, so no missing remote current state is invented.
        return material_axes(_sampling_payload(rig, rig.initial), positions,
                             wrap=wrap, coordinates=values)
    tracks = evidence.get('_nativeFootMaterialTracks')
    if not isinstance(tracks, dict) or tracks.get('version') != 2:
        return None
    values = np.asarray(coordinates, dtype=float)
    if values.ndim == 1:
        values = values[None, :]
    reference = getattr(rig, 'material_reference_coordinates', rig.initial)
    current_world = rig.global_rotations(values)
    fractional = frame_positions is not None
    if fractional:
        positions = np.asarray(frame_positions, dtype=float).reshape(-1)
        frame_count = len(reference)
        if positions.shape != (len(values),) or not np.isfinite(positions).all() or frame_count <= 0:
            raise ValueError('native material FK frame positions are unavailable')
        positions = (np.mod(positions, frame_count) if wrap
                     else np.clip(positions, 0., frame_count - 1.))
        first = np.floor(positions).astype(int)
        last = (first + 1) % frame_count if wrap else np.minimum(first + 1, frame_count - 1)
        alpha = positions - first
        from .rig_interpolation import INTERPOLATION, hermite_samples
        from .rig_coordinates import sample_rig_coordinates
        reference_rig = {'coordinates': reference, 'interpolation': INTERPOLATION}
        reference_coordinates = sample_rig_coordinates(
            reference_rig, positions, wrap=wrap)
        reference_world = rig.global_rotations(reference_coordinates)
        smooth_limiter = True  # Native v2 axes use the v2 quaternion-Hermite clock.
    else:
        if frame_indices is None:
            frame_indices = np.arange(len(values), dtype=int)
        frame_indices = np.asarray(frame_indices, dtype=int).reshape(-1)
        if frame_indices.shape != (len(values),) or np.any(frame_indices < 0) or np.any(
                frame_indices >= len(reference)):
            raise ValueError('native material FK frame mapping is unavailable')
        initial_world = rig.global_rotations(reference[frame_indices])
    result = {}
    for side in ('left', 'right'):
        track = tracks.get(side)
        if track is None:
            continue
        source = np.asarray(track.get('sideAxes'), dtype=float)
        if (source.ndim != 2 or source.shape[1] != 3
                or len(source) != len(reference)
                or not np.isfinite(source).all()):
            raise ValueError(f'{side} native material source side-axis mapping is invalid')
        foot = rig.names.index(f'{side}_foot')
        reference_world_all = rig.global_rotations(reference)
        local_source_all = np.einsum(
            'fji,fj->fi', reference_world_all[foot], source)
        calibrated_local_all = local_source_all.copy()
        episode_bindings = []
        active = np.asarray(track.get('active', ()), dtype=bool)
        anchor_ids = np.asarray(track.get('anchorIds', ()), dtype=object)
        if (active.shape == (len(reference),)
                and (anchor_ids.shape == (len(reference),)
                     or not track.get('anchorIds'))):
            bound_frames = np.zeros(len(reference), dtype=bool)
            for episode in track.get('episodes') or ():
                if (not isinstance(episode, dict)
                        or episode.get('mode') != 'stationary'
                        or episode.get('regionRole') != 'full_sole'):
                    continue
                try:
                    start = int(episode['startFrame'])
                    end = int(episode['endFrame'])
                except (KeyError, TypeError, ValueError, OverflowError):
                    continue
                if start < 0 or end < start or end >= len(reference):
                    continue
                rows_mask = active & (np.arange(len(reference)) >= start) & (
                    np.arange(len(reference)) <= end)
                anchor_id = episode.get('anchorId')
                if anchor_id is not None:
                    if anchor_ids.shape != (len(reference),):
                        continue
                    rows_mask &= anchor_ids == anchor_id
                rows = np.flatnonzero(rows_mask)
                if len(rows) < 2 or np.any(bound_frames[rows]):
                    continue
                local_rows = local_source_all[rows]
                lengths = np.linalg.norm(local_rows, axis=1)
                valid = np.isfinite(lengths) & (lengths > 1e-8)
                rows, local_rows, lengths = rows[valid], local_rows[valid], lengths[valid]
                if len(rows) < 2:
                    continue
                directions = local_rows / lengths[:, None]
                reference_row = int(np.argmin(
                    np.sum(1. - np.clip(directions @ directions.T, -1., 1.), axis=1)))
                reference_axis = directions[reference_row] * float(np.median(lengths))
                calibrated_local_all[rows] = reference_axis
                bound_frames[rows] = True
                episode_bindings.append({
                    'startFrame': start,
                    'endFrame': end,
                    'anchorId': anchor_id,
                    'frames': rows,
                    'localAxis': reference_axis,
                })
        if fractional:
            source_curve = source
            if episode_bindings:
                source_curve = source.copy()
                for binding in episode_bindings:
                    rows = binding['frames']
                    source_curve[rows] = np.einsum(
                        'fij,j->fi', reference_world_all[foot][rows],
                        binding['localAxis'])
            local = np.einsum(
                'fji,fj->fi', reference_world[foot],
                hermite_samples(source_curve, first, last, alpha, wrap=wrap,
                                smooth_limiter=smooth_limiter))
            for binding in episode_bindings:
                positions_in_episode = ((positions >= binding['startFrame'])
                                        & (positions <= binding['endFrame']))
                if wrap and binding['startFrame'] == 0 and binding['endFrame'] == len(active) - 1:
                    positions_in_episode |= (positions >= binding['endFrame']) & (positions < len(active))
                left_active = active[first]
                right_active = active[last]
                positions_in_episode &= left_active & right_active
                if binding['anchorId'] is not None:
                    positions_in_episode &= (
                        anchor_ids[first] == binding['anchorId']) & (
                            anchor_ids[last] == binding['anchorId'])
                local[positions_in_episode] = binding['localAxis']
        else:
            local = calibrated_local_all[frame_indices]
        result[side] = np.einsum('fij,fj->fi', current_world[foot], local)
    return result


def _head_articulation_residual(points, reference, names):
    from .motion_metrics import body_local_head_direction
    source = body_local_head_direction(reference, names)
    current = body_local_head_direction(points, names)
    if source is None or current is None:
        return np.empty((len(points), 0))
    angle = np.arccos(np.clip(np.sum(source * current, axis=1), -1., 1.))
    return np.maximum(angle - np.deg2rad(14.), 0.)[:, None]


def _head_articulation_dependencies(rig, points):
    from .fit_identity import joint_dependencies
    if not _head_articulation_residual(points, points, rig.names).shape[1]:
        return np.empty((0, rig.width))
    return joint_dependencies(rig, ('pelvis', 'left_hip', 'right_hip', 'neck', 'head'))[None, :]
