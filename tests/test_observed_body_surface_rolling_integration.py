"""End-to-end integration tests for source-bound observed rolling body support.

These tests drive the real producer validator, the real fitted-mesh binder and
the real support-geometry consumer. They deliberately never construct a plane
or contact on behalf of an ambiguous source.
"""
import hashlib
import json
import sys
from copy import deepcopy
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parent))
from test_body_surface_geometry import _poses

from exercise_motion_pkg import source_support_stage
from exercise_motion_pkg.support_geometry import support_evidence, validate_support_geometry

VIDEO_SHA = 'a' * 64
POSE_SHA = 'b' * 64
CLOCK_SHA = 'c' * 64
RECEIPT_ID = 'rolling-knee-bench'


def _knee_plane(points, names, side='left', *, normal=(0., 1., 0.)):
    """Return a finite horizontal footprint under one native knee sphere."""
    from exercise_motion_pkg.body_surface_geometry import body_surface_primitive_meshes
    meshes = body_surface_primitive_meshes(points, names)
    mesh = meshes[f'wearSphere:{side}_knee']
    normal = np.asarray(normal, dtype=float)
    normal /= np.linalg.norm(normal)
    signed = np.einsum('fvc,c->fv', mesh['vertices'], normal)
    offset = float(np.min(signed))
    axis = np.eye(3)[int(np.argmin(np.abs(normal)))]
    first = np.cross(normal, axis)
    first /= np.linalg.norm(first)
    second = np.cross(normal, first)
    centre = points[0, names.index(f'{side}_knee')]
    centre = centre - (float(centre @ normal) - offset) * normal
    polygon = [centre + .4 * first + .4 * second, centre + .4 * first - .4 * second,
               centre - .4 * first - .4 * second, centre - .4 * first + .4 * second]
    return {'normal': normal.tolist(), 'offsetMeters': offset,
            'polygonWorld': [row.tolist() for row in polygon]}


def _observations(points, state='direct_contact', visible=True):
    return [{
        'sampleId': f'{RECEIPT_ID}-{index}', 'sourceTimeSec': float(index),
        'sourcePoseFrameIndex': index, 'sourceFrameIndex': index, 'sourceFps': 1.,
        'contactState': state, 'visible': visible, 'surfaceId': 'bench-top',
    } for index in range(len(points))]


def _payload(tmp_path, *, mode='rolling', surface_estimate='valid',
             state='direct_contact', visible=True, polygon=True):
    tmp_path.mkdir(parents=True, exist_ok=True)
    names, points = _poses()
    points = points.copy()
    # A rolling contact migrates in x/z but keeps one support height in y.
    points[1, names.index('left_knee')] = [-.2, .55, .1]
    observations = _observations(points, state, visible)
    source = {
        'sourceVideoSha256': VIDEO_SHA, 'sourcePosePayloadSha256': POSE_SHA,
        'sourceFrameClockReceiptSha256': CLOCK_SHA, 'observations': observations,
    }
    reviewed = {
        'schemaVersion': 1, 'contactId': RECEIPT_ID,
        'bodyRegion': {'name': 'knee', 'side': 'left'}, 'contactMode': mode,
        'sourceEvidence': source, 'patchBinding': None,
        'surfaceEstimate': None, 'geometryProvenance': None,
    }
    if surface_estimate is not None:
        estimate = (_knee_plane(points, names) if surface_estimate == 'valid'
                    else surface_estimate)
        if not polygon and isinstance(estimate, dict):
            estimate = {key: value for key, value in estimate.items()
                        if key != 'polygonWorld'}
        support = {'contactId': RECEIPT_ID, 'contactMode': mode, 'estimate': estimate,
                   'geometryProvenance': {'kind': 'calibrated', 'cue': 'controlled_observed_bench'},
                   'uncertainty': {'positionMeters': .004, 'normalRadians': .02}}
        reviewed = source_support_stage._attach_observed_body_surface_support(reviewed, support)
    samples = [{key: row[key] for key in (
        'sampleId', 'sourceTimeSec', 'sourcePoseFrameIndex', 'sourceFrameIndex',
        'sourceFps', 'surfaceId')} | {'imageSha256': 'd' * 64} for row in observations]
    request = {
        'policyVersion': 'fixture', 'reviewIdentity': {'model': 'fixture'},
        'contactId': reviewed['contactId'], 'bodyRegion': reviewed['bodyRegion'],
        'contactMode': mode, 'surfaceId': 'bench-top',
        'sourceVideoSha256': VIDEO_SHA, 'sourcePosePayloadSha256': POSE_SHA,
        'sourceFrameClockReceiptSha256': CLOCK_SHA, 'samples': samples,
    }
    receipt = {
        'schemaVersion': 1, 'requestBinding': request,
        'requestSha256': hashlib.sha256(json.dumps(
            request, sort_keys=True, separators=(',', ':'), ensure_ascii=False,
        ).encode()).hexdigest(),
        'reviewIdentity': {'model': 'fixture'}, 'promptPolicyVersion': 'fixture',
        'rawResponses': {row['sampleId']: json.dumps({'choice': state})
                         for row in observations},
    }
    receipt_path = tmp_path / 'receipt.json'
    receipt_path.write_text(json.dumps(receipt), encoding='utf-8')
    receipt_sha = hashlib.sha256(receipt_path.read_bytes()).hexdigest()
    source_evidence = {
        # The producer deliberately emits no pre-bound contact geometry.
        'bodySupport': {},
        'bodySurfaceContactEvidence': {
            'status': 'observed', 'sourceVideoSha256': VIDEO_SHA,
            'reviews': [{
                'contactId': RECEIPT_ID, 'status': 'observed',
                'requirement': {'disposition': 'required', 'region': 'knee',
                                'side': 'left', 'surface': 'bench-top', 'contactMode': mode},
                'record': deepcopy(reviewed), 'receiptPath': str(receipt_path),
                'receiptSha256': receipt_sha,
                'coverage': {'allCanonicalPoseFramesObserved': True,
                             'canonicalPoseFrameCount': len(points)},
            }],
        },
    }
    payload = {
        'jointNames': names,
        'frames': [{'sourceTimeSec': float(i), 'joints': dict(zip(names, row.tolist()))}
                   for i, row in enumerate(points)],
        'sourceFootSupportEvidence': source_evidence,
        'sourcePoseCameraReference': {
            'sourcePose': {'sourceVideoSha256': VIDEO_SHA},
            'sourceTimelineMapping': {
                'selectedSegmentSha256': VIDEO_SHA,
                'sourcePosePayloadSha256': POSE_SHA,
                'selectedFrameClockReceiptSha256': CLOCK_SHA,
            },
            'camera': {'bilateralAssignment': 'identity'},
        },
    }
    return payload, points, names


def test_observed_rolling_support_binds_and_passes_end_to_end(tmp_path):
    payload, points, names = _payload(tmp_path)
    evidence = support_evidence(payload)
    assert evidence.get('bodySurfaceContacts'), evidence.get('_bodySurfaceContactErrors')
    bound = evidence['bodySurfaceContacts'][0]
    assert bound['contactMode'] == 'rolling'
    assert bound['patchBinding']['primitiveId'] == 'wearSphere:left_knee'
    assert bound['surfaceEstimate']['polygonWorld']
    assert bound['uncertainty'] == {'positionMeters': .004, 'normalRadians': .02}
    assert bound['geometryProvenance']['kind'] == 'calibrated'

    report = validate_support_geometry(payload, points, names)
    assert report['passed'], report


def test_unobserved_contact_is_never_bound(tmp_path):
    payload, points, names = _payload(tmp_path, state='no_contact')
    evidence = support_evidence(payload)
    assert not evidence.get('bodySurfaceContacts')
    report = validate_support_geometry(payload, points, names)
    assert report.get('bodySurfaceContactGeometry', {}).get('required') in (False, None)


def test_observed_without_surface_estimate_fails_closed(tmp_path):
    payload, points, names = _payload(tmp_path, surface_estimate=None)
    evidence = support_evidence(payload)
    assert not evidence.get('bodySurfaceContacts')
    assert evidence.get('_bodySurfaceContactErrors')
    report = validate_support_geometry(payload, points, names)
    assert not report['passed']


def test_rolling_support_requires_finite_footprint_and_uncertainty(tmp_path):
    points_names = _poses()
    names, points = points_names
    estimate = _knee_plane(points, names)
    with pytest.raises(ValueError, match='polygonWorld'):
        source_support_stage._validated_observed_body_surface_support({
            'contactId': RECEIPT_ID, 'contactMode': 'rolling',
            'normal': estimate['normal'], 'offsetMeters': estimate['offsetMeters'],
            'geometryProvenance': {'kind': 'inferred'},
            'uncertainty': {'positionMeters': .01, 'normalRadians': .01},
        })
    with pytest.raises(ValueError, match='uncertainty'):
        source_support_stage._validated_observed_body_surface_support({
            'contactId': RECEIPT_ID, 'contactMode': 'rolling',
            'normal': estimate['normal'], 'offsetMeters': estimate['offsetMeters'],
            'polygonWorld': estimate['polygonWorld'],
            'geometryProvenance': {'kind': 'inferred'},
        })


def test_footprint_without_material_fails_closed_in_consumer(tmp_path):
    points_names = _poses()
    names, points = points_names
    estimate = _knee_plane(points, names)
    # Move the footprint far away from the body: the supplied plane is finite
    # but its material cannot meet it, so binding must fail closed.
    for vertex in estimate['polygonWorld']:
        vertex[0] += 10.
    payload, points, names = _payload(tmp_path, surface_estimate=estimate)
    evidence = support_evidence(payload)
    assert not evidence.get('bodySurfaceContacts')
    assert any('binding_unavailable' in error
               for error in evidence.get('_bodySurfaceContactErrors') or [])
