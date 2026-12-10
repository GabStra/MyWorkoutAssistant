import hashlib
import json
import sys
import tempfile
from copy import deepcopy
from types import SimpleNamespace
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from test_body_surface_geometry import _poses

from exercise_motion_pkg.support_geometry import (
    evidence_is_complete, geometry_dependencies, geometry_errors,
    support_contact_readiness, support_evidence,
    validate_support_geometry,
)


def test_required_surface_does_not_disappear_when_contact_is_unobserved():
    from exercise_motion_pkg.support_geometry import (
        _body_surface_source_review_errors, _required_body_surface_direct_contact_ids,
    )

    evidence = {'bodySurfaceContactEvidence': {
        'status': 'insufficient_evidence', 'reviews': [{
            'contactId': 'back', 'requirement': {'disposition': 'required'},
            'record': {'contactId': 'back', 'sourceEvidence': {'observations': [
                {'contactState': 'no_contact', 'visible': False},
            ]}},
        }],
    }}
    assert _required_body_surface_direct_contact_ids(evidence) == {'back'}
    assert _body_surface_source_review_errors({}, evidence, None, None) == [
        'body_surface_contact_source_review_unresolved']
    materialized = support_evidence(
        {'sourceFootSupportEvidence': evidence, 'frames': [], 'jointNames': []},
        materialized={'bodySupport': {}})
    assert materialized['required'] is True
    assert materialized['status'] == 'unknown'
    assert materialized['_bodySurfaceGenericRequired'] is True
    assert not evidence_is_complete(materialized, [])
    malformed = deepcopy(evidence)
    malformed_review = malformed['bodySurfaceContactEvidence']['reviews'][0]
    malformed_review.pop('contactId')
    malformed_review['record'].pop('contactId')
    assert _required_body_surface_direct_contact_ids(malformed)
    evidence['bodySurfaceContactEvidence']['reviews'][0]['requirement']['disposition'] = 'optional'
    assert _required_body_surface_direct_contact_ids(evidence) == set()


def _atlas_refs_for_review(video, receipt_path, output_dir):
    from exercise_motion_pkg import body_surface_evidence

    receipt = json.loads(Path(receipt_path).read_text(encoding='utf-8'))
    samples = receipt['requestBinding']['samples']
    output_dir.mkdir(parents=True, exist_ok=True)
    refs = []
    with tempfile.TemporaryDirectory(prefix='test-support-geometry-atlas-') as temp_dir:
        root = Path(temp_dir)
        for batch_index, start in enumerate(range(0, len(samples), 4)):
            batch = samples[start:start + 4]
            paths, mapped = [], []
            for panel_index, bound in enumerate(batch):
                frame_path = root / f'frame-{batch_index}-{panel_index}.png'
                assert body_surface_evidence._source_frame_png(
                    Path(video), bound['sourceFrameIndex'], frame_path) == bound['imageSha256']
                paths.append(frame_path)
                mapped.append({
                    'alias': chr(ord('A') + panel_index),
                    'sampleId': bound['sampleId'],
                    'sourcePoseFrameIndex': bound['sourcePoseFrameIndex'],
                    'sourceFrameIndex': bound['sourceFrameIndex'],
                    'sourceTimeSec': bound['sourceTimeSec'],
                })
            atlas_path = output_dir / f'atlas-{batch_index:03d}.png'
            refs.append({
                'batchIndex': batch_index, 'path': str(atlas_path),
                'sha256': body_surface_evidence._contact_batch_atlas(paths, atlas_path),
                'samples': mapped,
            })
    return refs


def _payload(tmp_path, mode='stationary', *, bound=True, interface_visibility='visible',
             choice='direct_contact'):
    tmp_path.mkdir(parents=True, exist_ok=True)
    names, points = _poses()
    from nonfoot_support_fixture import FPS, build_nonfoot_support_fixture
    from exercise_motion_pkg.body_surface_evidence import (
        adjudicate_root_visual_interface_visibility,
        review_body_surface_contact_samples,
    )
    from exercise_motion_pkg.source_frame_clock import (
        build_source_frame_clock, source_frame_clock_path_for_video,
        write_source_frame_clock,
    )
    video, pose_reference_path, pose_reference, _ = build_nonfoot_support_fixture(
        tmp_path / 'source', frame_count=len(points), sample_frames=range(len(points)),
        sides=('left',))
    video_sha = hashlib.sha256(video.read_bytes()).hexdigest()
    from exercise_motion_pkg.pose_fidelity import _canonical_source_pose_sha256
    pose_sha = _canonical_source_pose_sha256(pose_reference)
    pose_reference_sha = hashlib.sha256(pose_reference_path.read_bytes()).hexdigest()
    clock_path = write_source_frame_clock(
        build_source_frame_clock(
            source_video_path=video, output_video_path=video,
            crop_start_seconds=0., output_fps=FPS),
        output_path=source_frame_clock_path_for_video(video))
    clock_sha = hashlib.sha256(clock_path.read_bytes()).hexdigest()
    observations = [{
        'sampleId': f'sample-{index}', 'sourceTimeSec': float(index) / FPS,
        'sourcePoseFrameIndex': index, 'sourceFrameIndex': index,
        'sourceFps': FPS, 'contactState': 'direct_contact', 'visible': False,
        'surfaceId': 'bench-top',
    } for index in range(len(points))]
    source = {
        'sourceVideoSha256': video_sha,
        'sourcePosePayloadSha256': pose_sha,
        'sourceFrameClockReceiptSha256': clock_sha,
        'observations': observations,
    }
    reviewed = {
        'schemaVersion': 1, 'contactId': 'shoulder-bench',
        'bodyRegion': {'name': 'shoulder', 'side': 'left'},
        'contactMode': mode, 'sourceEvidence': source,
        'patchBinding': None, 'surfaceEstimate': None, 'geometryProvenance': None,
    }
    review_result = review_body_surface_contact_samples(
        reviewed, video, pose_reference,
        caption_images=lambda *, response_schema, **_kwargs: json.dumps({
            alias: choice for alias in response_schema['properties']}),
        receipt_directory=tmp_path / 'receipts',
        review_identity={'model': 'geometry-test'},
        source_pose_reference_path=pose_reference_path,
        source_pose_reference_sha256=pose_reference_sha)
    reviewed = review_result['record']
    binding = {'primitiveId': 'wearSphere:left_shoulder',
               'points': [{'triangleIndex': 0, 'barycentric': [1., 0., 0.]}]}
    # The first native shoulder-cap vertex lies on the selected source surface.
    from exercise_motion_pkg.body_surface_geometry import body_surface_primitive_meshes, evaluate_contact_patch
    meshes = body_surface_primitive_meshes(points[:1], names)
    source_point = evaluate_contact_patch(meshes, binding)[0, 0]
    record = {**deepcopy(reviewed),
              'patchBinding': binding if bound else None,
              'surfaceEstimate': {'normal': [0., 1., 0.], 'offsetMeters': float(source_point[1])} if bound else None,
              'geometryProvenance': {'kind': 'calibrated'} if bound else None}
    atlas_refs = _atlas_refs_for_review(
        video, review_result['receiptPath'], tmp_path / 'atlases')
    adjudication = adjudicate_root_visual_interface_visibility(
        reviewed, video, pose_reference,
        review_receipt_path=review_result['receiptPath'],
        review_receipt_sha256=review_result['receiptSha256'],
        source_pose_reference_path=pose_reference_path,
        source_pose_reference_sha256=pose_reference_sha,
        atlas_refs=atlas_refs,
        sample_ids=[row['sampleId'] for row in observations],
        interface_visibility=interface_visibility,
        receipt_directory=tmp_path / 'visibility-receipts')
    reviewed = adjudication['record']
    record['visibilityAdjudication'] = reviewed['visibilityAdjudication']
    source_evidence = {
        'bodySupport': {'bodySurfaceContacts': [record]},
        'bodySurfaceContactEvidence': {
            'status': 'observed', 'sourceVideoSha256': video_sha,
            'reviews': [{
                'contactId': reviewed['contactId'], 'status': 'observed',
                'requirement': {'disposition': 'required', 'region': 'shoulder',
                                'side': 'left', 'surface': 'bench-top',
                                'contactMode': mode},
                'record': deepcopy(reviewed), 'receiptPath': review_result['receiptPath'],
                'receiptSha256': review_result['receiptSha256'],
                'coverage': {'allCanonicalPoseFramesObserved': True,
                             'canonicalPoseFrameCount': len(points)},
            }],
        },
    }
    payload = {
        'jointNames': names,
        'frames': [{'sourceTimeSec': float(i) / FPS, 'joints': dict(zip(names, row.tolist()))}
                   for i, row in enumerate(points)],
        'sourceFootSupportEvidence': source_evidence,
        'sourcePoseCameraReference': {
            'sourcePose': {'sourceVideoSha256': video_sha, 'pose': pose_reference},
            'sourceTimelineMapping': {
                'selectedSegmentSha256': video_sha,
                'sourcePosePayloadSha256': pose_sha,
                'selectedFrameClockReceiptSha256': clock_sha,
                'selectedSegmentPath': str(video),
                'sourcePoseReferencePath': str(pose_reference_path),
                'sourcePoseReferenceSha256': pose_reference_sha,
            },
            'camera': {'bilateralAssignment': 'identity'},
        },
    }
    return payload, points, names


def _surface_record_locations(payload):
    support = payload['sourceFootSupportEvidence']
    return (support['bodySupport']['bodySurfaceContacts'][0],
            support['bodySurfaceContactEvidence']['reviews'][0]['record'])


def _set_visibility_reference(payload, reference):
    for record in _surface_record_locations(payload):
        if reference is None:
            record.pop('visibilityAdjudication', None)
        else:
            record['visibilityAdjudication'] = deepcopy(reference)


def test_geometry_requires_source_verified_visible_direct_contact(tmp_path):
    payload, points, names = _payload(tmp_path / 'positive')
    source_files = [
        Path(payload['sourcePoseCameraReference']['sourceTimelineMapping'][key])
        for key in ('selectedSegmentPath', 'sourcePoseReferencePath')
    ]
    review_path = Path(payload['sourceFootSupportEvidence'][
        'bodySurfaceContactEvidence']['reviews'][0]['receiptPath'])
    visibility_path = Path(_surface_record_locations(payload)[0][
        'visibilityAdjudication']['receiptPath'])
    original_bytes = {path: path.read_bytes() for path in [*source_files, review_path, visibility_path]}
    evidence = support_evidence(payload)
    assert evidence['status'] == 'confirmed'
    assert len(evidence['bodySurfaceContacts']) == 1
    assert {path: path.read_bytes() for path in original_bytes} == original_bytes

    fabricated, _, _ = _payload(tmp_path / 'fabricated')
    fake_ref = {'receiptPath': str(tmp_path / 'does-not-exist.json'),
                'receiptSha256': '0' * 64}
    _set_visibility_reference(fabricated, fake_ref)
    assert support_evidence(fabricated).get('bodySurfaceContacts', []) == []

    tampered, _, _ = _payload(tmp_path / 'tampered')
    tamper_ref = _surface_record_locations(tampered)[0]['visibilityAdjudication']
    Path(tamper_ref['receiptPath']).write_text('{"tampered":true}', encoding='utf-8')
    assert support_evidence(tampered).get('bodySurfaceContacts', []) == []

    foreign, _, _ = _payload(tmp_path / 'foreign')
    other_source, _, _ = _payload(tmp_path / 'other-source')
    _set_visibility_reference(
        foreign, _surface_record_locations(other_source)[0]['visibilityAdjudication'])
    assert support_evidence(foreign).get('bodySurfaceContacts', []) == []

    occluded, _, _ = _payload(
        tmp_path / 'occluded', interface_visibility='occluded_or_ambiguous')
    assert support_evidence(occluded).get('bodySurfaceContacts', []) == []

    unresolved, _, _ = _payload(
        tmp_path / 'unresolved', choice='unresolved')
    assert support_evidence(unresolved).get('bodySurfaceContacts', []) == []

    missing_overlay, _, _ = _payload(tmp_path / 'missing-overlay')
    _set_visibility_reference(missing_overlay, None)
    assert support_evidence(missing_overlay).get('bodySurfaceContacts', []) == []

    missing_context, _, _ = _payload(tmp_path / 'missing-context')
    missing_context['sourcePoseCameraReference']['sourceTimelineMapping'].pop(
        'sourcePoseReferencePath')
    assert support_evidence(missing_context).get('bodySurfaceContacts', []) == []

    visible_negative, _, _ = _payload(
        tmp_path / 'visible-negative', choice='no_contact')
    negative = support_evidence(visible_negative)
    assert negative.get('bodySurfaceContacts', []) == []
    assert negative.get('status') != 'confirmed'


def test_legacy_visible_claim_is_non_authoritative_and_raw_bytes_are_preserved(tmp_path):
    payload, _, _ = _payload(tmp_path)
    review = payload['sourceFootSupportEvidence']['bodySurfaceContactEvidence']['reviews'][0]
    original_receipt = Path(review['receiptPath'])
    before = original_receipt.read_bytes()
    _set_visibility_reference(payload, None)
    for record in _surface_record_locations(payload):
        for row in record['sourceEvidence']['observations']:
            row['visible'] = True
    result = support_evidence(payload)
    assert result.get('bodySurfaceContacts', []) == []
    assert original_receipt.read_bytes() == before


def test_bound_stationary_patch_uses_native_mesh_and_sliding_leaves_tangent_free(tmp_path):
    payload, points, names = _payload(tmp_path, 'stationary')
    evidence = support_evidence(payload)
    assert len(evidence['bodySurfaceContacts']) == 1
    assert evidence['status'] == 'confirmed'
    assert evidence_is_complete(evidence, names)
    stationary = geometry_errors(points, names, evidence)
    rig = SimpleNamespace(names=names, width=6,
                          dependencies=np.ones((len(names) * 3, 6)))
    stationary_dependencies = geometry_dependencies(rig, evidence)
    assert stationary.shape == (len(points), stationary_dependencies.shape[0])
    assert np.linalg.norm(stationary[1, 1:]) > .1
    assert stationary_dependencies.shape[1] == rig.width
    report = validate_support_geometry(payload, points, names)
    assert not report['passed']
    assert 'body_surface_contact_geometry_mismatch' in report['rejectionReasons']
    selected = {**evidence, '_fitFrameStateIndices': [1]}
    selected_residual = geometry_errors(points[1:2], names, selected)
    assert selected_residual.shape == (1, stationary_dependencies.shape[0])
    np.testing.assert_allclose(selected_residual, 0., atol=1e-12)

    sliding_payload, sliding_points, sliding_names = _payload(tmp_path / 'slide', 'sliding')
    sliding_evidence = support_evidence(sliding_payload)
    sliding = geometry_errors(sliding_points, sliding_names, sliding_evidence)
    sliding_rig = SimpleNamespace(names=sliding_names, width=6,
                                  dependencies=np.ones((len(sliding_names) * 3, 6)))
    sliding_dependencies = geometry_dependencies(sliding_rig, sliding_evidence)
    assert sliding.shape == (len(sliding_points), sliding_dependencies.shape[0])
    assert sliding_dependencies.shape[1] == sliding_rig.width
    np.testing.assert_allclose(sliding, 0., atol=1e-12)


def test_body_surface_mesh_binding_forwards_valid_native_foot_geometry(tmp_path, monkeypatch):
    from exercise_motion_pkg import body_surface_geometry, native_foot_geometry

    payload, points, names = _payload(tmp_path)
    native = json.loads((Path(__file__).parent / 'fixtures' /
                         'native_foot_geometry_v1.json').read_text(encoding='utf-8'))['reference']
    payload['nativeFootGeometry'] = native
    evidence = support_evidence(payload)
    expected = native_foot_geometry.validated_native_foot_geometry(native)
    assert evidence['nativeFootGeometry'] == expected

    original = body_surface_geometry.body_surface_primitive_meshes
    seen = {}

    def capture_binding(*args, **kwargs):
        seen.update(kwargs.get('binding') or {})
        return original(*args, **kwargs)

    monkeypatch.setattr(body_surface_geometry, 'body_surface_primitive_meshes', capture_binding)
    from exercise_motion_pkg.support_geometry import _body_surface_contact_residuals
    _body_surface_contact_residuals(points, names, evidence)
    assert seen['nativeFootGeometry'] == expected

    payload['nativeFootGeometry'] = {'version': 999}
    invalid = support_evidence(payload)
    assert 'native_foot_geometry_invalid' in invalid['_bodySurfaceContactErrors']
    invalid_report = validate_support_geometry(payload, points, names)
    assert not invalid_report['passed']
    assert 'body_surface_contact_evidence_unresolved' in invalid_report['rejectionReasons']


def test_unbound_or_rolling_surface_record_fails_closed(tmp_path, monkeypatch):
    payload, points, names = _payload(tmp_path, 'stationary', bound=False)
    report = validate_support_geometry(payload, points, names)
    assert not report['passed']
    assert 'body_surface_contact_evidence_unresolved' in report['rejectionReasons']

    missing_payload, missing_points, missing_names = _payload(tmp_path / 'missing')
    missing_payload['sourceFootSupportEvidence']['bodySupport'].pop('bodySurfaceContacts')
    missing_evidence = support_evidence(missing_payload)
    assert missing_evidence['required'] is True
    assert missing_evidence['status'] == 'confirmed'
    assert missing_evidence['_bodySurfaceGeometryPending'] is True
    assert not support_contact_readiness(missing_payload)['passed']
    source_reference = missing_payload['sourcePoseCameraReference']
    deferred = support_contact_readiness(
        missing_payload, require_geometry=False,
        source_pose=source_reference['sourcePose'],
        source_video_path=source_reference['sourceTimelineMapping']['selectedSegmentPath'])
    assert deferred['passed']
    missing_report = validate_support_geometry(missing_payload, missing_points, missing_names)
    assert not missing_report['passed']
    assert any('required_contact_binding_missing' in error
               for error in missing_report['evidenceErrors'])

    rolling_payload, rolling_points, rolling_names = _payload(tmp_path / 'rolling', 'rolling')
    rolling_report = validate_support_geometry(rolling_payload, rolling_points, rolling_names)
    assert rolling_report['passed']
    rolling_evidence = support_evidence(rolling_payload)
    rolling_residual = geometry_errors(rolling_points, rolling_names, rolling_evidence)
    assert rolling_residual.shape == (2, 1)
    np.testing.assert_allclose(rolling_residual, 0., atol=1e-12)
    lifted = rolling_points.copy()
    lifted[1, rolling_names.index('left_shoulder'), 1] += .01
    lifted_report = validate_support_geometry(rolling_payload, lifted, rolling_names)
    assert not lifted_report['passed']
    assert 'body_surface_contact_geometry_mismatch' in lifted_report['rejectionReasons']

    # A finite surface polygon is part of the calibrated geometry. Plane
    # proximity cannot pass when the bound body patch lies beyond its edge.
    polygon_payload, polygon_points, polygon_names = _payload(tmp_path / 'polygon')
    polygon_record = polygon_payload['sourceFootSupportEvidence']['bodySupport'][
        'bodySurfaceContacts'][0]
    from exercise_motion_pkg.body_surface_geometry import body_surface_primitive_meshes, evaluate_contact_patch
    mesh = body_surface_primitive_meshes(polygon_points[:1], polygon_names)
    center = evaluate_contact_patch(mesh, polygon_record['patchBinding'])[0, 0]
    polygon_record['surfaceEstimate']['polygonWorld'] = [
        [center[0] - .02, center[1], center[2] - .02],
        [center[0] + .02, center[1], center[2] - .02],
        [center[0] + .02, center[1], center[2] + .02],
        [center[0] - .02, center[1], center[2] + .02],
    ]
    polygon_evidence = support_evidence(polygon_payload)
    polygon_residual = geometry_errors(polygon_points, polygon_names, polygon_evidence)
    polygon_rig = SimpleNamespace(names=polygon_names, width=6,
                                  dependencies=np.ones((len(polygon_names) * 3, 6)))
    polygon_dependencies = geometry_dependencies(polygon_rig, polygon_evidence)
    assert polygon_residual.shape == (len(polygon_points), polygon_dependencies.shape[0])
    assert polygon_dependencies.shape[1] == polygon_rig.width
    assert polygon_residual[0, 3] == 0.
    assert polygon_residual[1, 3] > 0.

    rolling_polygon, rolling_polygon_points, rolling_polygon_names = _payload(
        tmp_path / 'rolling-polygon', 'rolling')
    rolling_polygon_record = rolling_polygon['sourceFootSupportEvidence']['bodySupport'][
        'bodySurfaceContacts'][0]
    rolling_polygon_record['surfaceEstimate']['polygonWorld'] = polygon_record[
        'surfaceEstimate']['polygonWorld']
    finite_rolling_report = validate_support_geometry(
        rolling_polygon, rolling_polygon_points, rolling_polygon_names)
    # A footprint that does not contain every active frame's rolling contact
    # still fails closed, but as a geometry failure rather than a blanket
    # "rolling + polygon unsupported" rejection.
    assert not finite_rolling_report['passed']
    assert any('geometry_unavailable' in error
               for error in finite_rolling_report['evidenceErrors'])

    # A footprint that spans the migrating contact on both frames is a
    # representable rolling support and must pass.
    offset = float(rolling_polygon_record['surfaceEstimate']['offsetMeters'])
    rolling_polygon_record['surfaceEstimate']['polygonWorld'] = [
        [-.6, offset, -.6], [.6, offset, -.6],
        [.6, offset, .6], [-.6, offset, .6],
    ]
    wide_rolling_report = validate_support_geometry(
        rolling_polygon, rolling_polygon_points, rolling_polygon_names)
    assert wide_rolling_report['passed']
    wide_rolling_evidence = support_evidence(rolling_polygon)
    wide_rolling_residual = geometry_errors(
        rolling_polygon_points, rolling_polygon_names, wide_rolling_evidence)
    assert wide_rolling_residual.shape == (2, 1)
    assert np.all(wide_rolling_residual >= -1e-9)

    mismatched_payload, mismatched_points, mismatched_names = _payload(tmp_path / 'mismatch')
    mismatched_payload['sourcePoseCameraReference']['sourceTimelineMapping'][
        'selectedFrameClockReceiptSha256'] = 'e' * 64
    mismatch_report = validate_support_geometry(
        mismatched_payload, mismatched_points, mismatched_names)
    assert not mismatch_report['passed']
    assert 'body_surface_contact_source_video_mapping_mismatch' not in mismatch_report['evidenceErrors']
    assert any('source_mapping_mismatch' in error for error in mismatch_report['evidenceErrors'])

    altered_payload, altered_points, altered_names = _payload(tmp_path / 'altered')
    altered_payload['sourceFootSupportEvidence']['bodySupport'][
        'bodySurfaceContacts'][0]['sourceEvidence']['observations'][0]['contactState'] = 'no_contact'
    altered_report = validate_support_geometry(altered_payload, altered_points, altered_names)
    assert not altered_report['passed']
    assert any('does_not_match_review' in error for error in altered_report['evidenceErrors'])
