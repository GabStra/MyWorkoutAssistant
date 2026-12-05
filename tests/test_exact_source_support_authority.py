"""Replay the retained native cut through the actual readiness boundary."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path

import pytest

from exercise_motion_pkg.bake_and_rank import load_verified_source_pose_reference
from exercise_motion_pkg.source_frame_clock import load_verified_source_frame_clock
from exercise_motion_pkg.support_geometry import (
    conditional_ground_support_hypothesis,
    pre_reconstruction_source_support_readiness,
)


def test_exact_source_support_authority_rejects_unverified_claims():
    scratch = Path(__file__).resolve().parents[1] / '.scratch'
    root = scratch / 'calf-exact-handoff'
    workspace = root / 'm6-clock-corrected'
    video = workspace / 'input/selected_segment.mp4'
    contract_path = (scratch / 'movement-sol-worklist/strategy-audit/worker-production-calf'
                     / 'fit-78c8f1-e2a2b30905fd-280e3f.json')
    if not video.is_file() or not contract_path.is_file():
        pytest.skip('Retained native M6 replay inputs are local artifacts')

    def load(path):
        return json.loads(path.read_text(encoding='utf-8-sig'))

    contract = load(contract_path)['exerciseMotionContract']
    pose = load_verified_source_pose_reference(
        workspace / 'segment_detection/exact_source_pose_reference.json', video)
    assert pose
    clock_path = video.with_suffix('.source_frame_clock.json')
    clock = load_verified_source_frame_clock(clock_path, expected_video_path=video)
    frames = clock['frames']
    assert [row['sourceFrameIndex'] for row in frames] == list(range(359, 408))
    # Replay the independently documented v2333 visual exclusions, not a
    # positive contact measurement or a receipt persisted to the source cache.
    review = {
        'schemaVersion': 1,
        'videoSha256': 'fdf8e17b899473a551e73d71619f87d9708161bf0cb9f1ff0b7c1becd2ee872a',
        'clockSha256': '5d5cfa21db2a73c0fbd1387765c566a5cd3ca482bf2ad355bf03632a2822e214',
        'feet': {side: [
            {'outputFrameIndex': i, 'sourceFrameIndex': 359 + i,
             'surface': 'same_floor_no_local_riser',
             'heel': 'clear' if 6 <= i <= 25 else 'unresolved'}
            for i in range(49)
        ] for side in ('left', 'right')},
    }
    assert hashlib.sha256(clock_path.read_bytes()).hexdigest() == review['clockSha256']

    def readiness(evidence):
        return pre_reconstruction_source_support_readiness(
            evidence, source_frames=pose['frames'], source_pose=pose,
            source_video_path=video, ground_contact_mode='continuous',
            exercise_motion_contract=contract)

    configured = load(root / 'm6-current-production-support.json')['sourceSupport']
    for evidence in (configured, {k: v for k, v in configured.items()
                                  if k != 'stationarySoleIntervalReview'}):
        result = readiness(evidence)
        assert not result['passed']
        assert result['rejectionReasons'] == ['continuous_full_sole_claim_unverified']
        assert result['unresolvedContinuousFullSoleClaimSides'] == ['right']
    assert readiness({**configured, 'reviewedNegativeSupport': review})[
        'rejectionReasons'] == ['native_floor_review_contradicts_support']

    independent = load(root / 'm6-corrected-preflight.json')['sourceSupport']
    independent['bodySupportObservation'] = load(
        root / 'm6-independent-endpoint-review.json')['observation']

    def hypothesis(evidence):
        return conditional_ground_support_hypothesis(
            evidence, video, contract, allow_inferred_support=True,
            require_observed_support=False)

    assert hypothesis(independent) is None
    independent['reviewedNegativeSupport'] = review
    assert conditional_ground_support_hypothesis(
        independent, video, contract, allow_inferred_support=True) is None
    assert not readiness(independent)['passed']
    offered = hypothesis(independent)
    assert offered['status'] == 'conditional_nonadmitted'
    assert offered['sourceSupportApproved'] is offered['geometryApproved'] is False
    assert offered['contactMotion'] == 'unknown'
    assert set(offered['sides']) == {'left', 'right'}
    for rows in offered['sides'].values():
        assert rows == [
            {**frame, 'selectedTimeSec': index / clock['outputFps']}
            for index, frame in enumerate(frames)
        ]

    wrong_clock = deepcopy(independent)
    wrong_clock['reviewedNegativeSupport']['clockSha256'] = '0' * 64
    assert hypothesis(wrong_clock) is None
    assert readiness(wrong_clock)['rejectionReasons'] == ['native_floor_review_unverified']

    ambiguous_side = deepcopy(independent)
    ambiguous_side['bodySupportObservation']['footEndpointEvidence']['sides']['right'][
        'identityContinuity'] = 'unknown'
    assert hypothesis(ambiguous_side) is None
    assert not readiness(ambiguous_side)['passed']
