"""Immutable replay re-derives inferred-support proof from candidate-bound evidence."""
from copy import deepcopy

import numpy as np

from exercise_motion_pkg import controlled_motion as motion
from exercise_motion_pkg.support_geometry import (
    _SOURCE_AUDIT_SEAL, _VerifiedInferredSupportAudit, inferred_support_source_identity,
)
from tests.test_support_geometry import _inferred_geometry_case


def _bound_candidate():
    payload, points, names, _, hypothesis, audit = _inferred_geometry_case()
    candidate = {
        'sourcePoseCameraReference': payload['sourcePoseCameraReference'],
        'frames': [{'joints': {name: point.tolist() for name, point in zip(names, frame)}}
                   for frame in points],
        'inferredBodySupportGeometry': hypothesis,
    }
    return payload, names, candidate, audit


def test_bound_hypothesis_is_carried_and_geometry_reverified():
    payload, names, candidate, audit = _bound_candidate()
    assert motion._candidate_bound_inferred_hypothesis(candidate, names) is not None
    hypothesis = motion._replay_inferred_hypothesis(candidate, deepcopy(candidate), names)
    verification = motion._verify_replay_inferred_geometry(
        (payload, audit, None), hypothesis, candidate, names)
    assert verification['passed'] is True and verification['sourceApproval'] is False


def test_replay_rejects_modified_candidate_or_source_identity():
    _, names, candidate, _ = _bound_candidate()
    moved = deepcopy(candidate)
    moved['frames'][1]['joints']['left_hand'][0] += 1e-6
    assert motion._candidate_bound_inferred_hypothesis(moved, names) is None
    other_source = deepcopy(candidate)
    other_source['sourcePoseCameraReference']['sourceTimelineMapping'][
        'selectedSegmentSha256'] = 'c' * 64
    assert motion._candidate_bound_inferred_hypothesis(other_source, names) is None
    assert motion._candidate_bound_inferred_hypothesis(
        {k: v for k, v in candidate.items() if k != 'inferredBodySupportGeometry'}, names) is None


def test_replay_reverification_rejects_modified_geometry_and_contact_timing():
    payload, names, candidate, audit = _bound_candidate()
    hypothesis = motion._replay_inferred_hypothesis(candidate, deepcopy(candidate), names)
    shifted = deepcopy(hypothesis)
    shifted['surfaces'][0]['polygonMeters'] = [
        [x + 2., y, z] for x, y, z in shifted['surfaces'][0]['polygonMeters']]
    assert motion._verify_replay_inferred_geometry(
        (payload, audit, None), shifted, candidate, names)['passed'] is False
    contradicting = _VerifiedInferredSupportAudit(
        inferred_support_source_identity(payload),
        [{'surfaceId': 'bench-top', 'activeFrameIndices': [1]}], _SOURCE_AUDIT_SEAL,
        allowed_requirements={('hand', 'left', 'bench')})
    result = motion._verify_replay_inferred_geometry(
        (payload, contradicting, None), hypothesis, candidate, names)
    assert result['passed'] is False
