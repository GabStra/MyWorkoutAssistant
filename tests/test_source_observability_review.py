from copy import deepcopy
import pytest

from exercise_motion_pkg.controlled_motion import fit_controlled_motion
from exercise_motion_pkg.source_observability import (
    evidence_digest, source_observability_review_failure,
    foot_endpoint_evidence_status, source_foot_endpoint_readiness,
    required_region_observation_metrics,
)


def reviewed_payload():
    row = {'sourceFrameIndex': 0, 'sourceTimeSec': 0.,
           'sourceToeImagePoint': [.4, .95], 'confidence': .99}
    patch = {'sourceVideoSha256': 'a' * 64,
             'feet': {'right': {'rayObservations': [row]}}}
    return {
        'sourceFootSupportEvidence': {'footPatchEvidence': patch},
        'sourceObservabilityReview': {
            'schemaVersion': 1, 'sourceVideoSha256': 'a' * 64,
            'footPatchEvidenceSha256': evidence_digest(patch),
            'unresolvedEndpoints': [{
                'side': 'right', 'endpoint': 'toe',
                'sourceFrameIndex': 0, 'sourceTimeSec': 0.,
                'raySha256': evidence_digest(row), 'frameSha256': 'b' * 64,
                'reason': 'Endpoint covered by opaque lettering; no visible toe.',
            }],
        },
    }


def test_reviewed_occlusion_stops_before_fit_without_erasing_high_confidence_ray():
    payload = reviewed_payload()
    before = deepcopy(payload)
    returned, report = fit_controlled_motion(payload, timeout_seconds=1.)
    assert returned == before == payload
    assert report['reason'] == 'source_observability_unresolved'
    assert report['checks'] == {'sourceSupportAuthority': False}
    assert report['applied'] is False


def test_review_cannot_silently_apply_to_changed_measurements_or_clear_authority():
    payload = reviewed_payload()
    payload['sourceFootSupportEvidence']['footPatchEvidence']['feet']['right'][
        'rayObservations'][0]['sourceTimeSec'] = 1.
    assert source_observability_review_failure(payload)['reason'].endswith('binding_invalid')
    payload = reviewed_payload()
    payload['sourceObservabilityReview']['unresolvedEndpoints'] = []
    assert source_observability_review_failure(payload)['reason'].endswith('binding_invalid')
    assert source_observability_review_failure({}) is None


def test_high_confidence_is_prediction_not_pixel_visibility_or_contact_authority():
    # Actual retained frame-145 endpoints are under title lettering.
    metrics = required_region_observation_metrics({
        'coordinateSpace': 'normalized_image_xy', 'frames': [{
            'joints': {'left_ankle': [.5396836400032043, .8886688351631165]},
            'jointConfidence': {'left_ankle': .9404897689819336},
        }]}, {'mustBeVisibleRegions': ['feet']})
    assert metrics['estimatedFrameCounts']['feet'] == 1
    assert metrics['directVisibilityEstablished'] is False
    payload = reviewed_payload()
    payload.pop('sourceObservabilityReview')
    payload['sourceFootSupportEvidence']['footPatchEvidence']['endpointEvidencePolicyVersion'] = 1
    assert not source_foot_endpoint_readiness(payload['sourceFootSupportEvidence'])['passed']
    before = deepcopy(payload)
    _, report = fit_controlled_motion(payload, timeout_seconds=1.)
    assert report['reason'] == 'physical_endpoint_visibility_unresolved'
    assert payload == before


def test_temporary_occlusion_requires_visible_bounds_and_independent_identity():
    observation = {
        'sourceVideoSha256': 'a' * 64,
        'footEndpointEvidence': {
            'sourceVideoSha256': 'a' * 64,
            'frames': [{'nativeTimeSec': i * .1, 'unmodifiedPixelsSha256': str(i) * 64}
                       for i in range(3)],
            'sides': {'left': {'visibility': ['visible', 'occluded', 'visible'],
                               'identityContinuity': 'supported'}},
        },
    }
    result = foot_endpoint_evidence_status(observation, 'left')
    assert result == {'sufficient': True, 'basis': 'temporally_inferred_between_visible_endpoints'}
    proof = observation['footEndpointEvidence']['sides']['left']
    proof['identityContinuity'] = 'unknown'
    assert not foot_endpoint_evidence_status(observation, 'left')['sufficient']
    proof['identityContinuity'] = 'supported'
    proof['visibility'][0] = 'occluded'
    assert not foot_endpoint_evidence_status(observation, 'left')['sufficient']


@pytest.mark.parametrize(('state', 'eligible'), [('forefoot', False), ('full_sole', True),
                                               ('unknown', True)])
def test_coarse_fullsole_permission_cannot_override_finer_review_only_contact(monkeypatch, state, eligible):
    from exercise_motion_pkg import support_answers
    from exercise_motion_pkg.contact_interpolation import _inferred_mesh_sole_ground_eligible
    evidence = {'sourceVideoSha256': 'a' * 64, 'bodySupportObservation': {
        'status': 'observed', 'source': 'exact_source_visual_support_observation',
        'sourceVideoSha256': 'a' * 64, 'policyVersion': support_answers.POLICY_VERSION,
        'observation': {'leftFoot': 'stationary_full_sole', 'leftFootSurface': 'ground',
                        'leftFootContactContinuity': 'continuous',
                        'leftFootSurfaceMotion': 'stationary'}}}
    monkeypatch.setattr(support_answers, 'validated_body_support_contact_timeline', lambda *args, **kwargs: [{
        'side': 'left', 'visible': True, 'contactState': state, 'reviewOnly': True}])
    original = deepcopy(evidence)
    assert _inferred_mesh_sole_ground_eligible(evidence, 'left', 'left_foot') is eligible
    assert evidence == original
