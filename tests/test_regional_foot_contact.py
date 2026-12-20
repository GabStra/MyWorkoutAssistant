import hashlib
import json

import cv2
import numpy as np
import pytest

from exercise_motion_pkg.regional_foot_contact import reconcile_regional_foot_contacts
from exercise_motion_pkg.bake_and_rank import load_verified_source_pose_reference
from nonfoot_support_fixture import build_nonfoot_support_fixture


@pytest.mark.parametrize('case', ['unchanged', 'lift', 'blank', 'occluded', 'gap', 'ambiguous'])
def test_regional_contact_requires_the_same_visible_interface_between_contacts(tmp_path, case):
    video, path, _, payload = build_nonfoot_support_fixture(
        tmp_path, frame_count=6, sample_frames=range(6),
        observation_overrides={'leftFoot': 'stationary_full_sole', 'leftFootSurface': 'raised_surface',
                               'leftFootSurfaceMotion': 'stationary', 'leftFootContactContinuity': 'continuous'})
    writer = cv2.VideoWriter(str(video), cv2.VideoWriter_fourcc(*'mp4v'), 10., (320, 240))
    for index in range(6):
        frame = np.full((240, 320, 3), 160, np.uint8)
        if case != 'blank':
            y = 201 - (4 if case == 'lift' and index == 2 else 0)
            frame[y - 15:y, 120:150] = 30
            frame[201:] = 220
        writer.write(frame)
    writer.release()
    digest = hashlib.sha256(video.read_bytes()).hexdigest()
    path.write_text(json.dumps({**json.loads(path.read_text()), 'sourceVideoSha256': digest}))
    ref = load_verified_source_pose_reference(path, video)
    obs = payload['sourceFootSupportEvidence']['bodySupportObservation']
    timeline = obs['contactTimeline']
    vis = obs['nonfootVisibilityReview']
    for receipt in (obs, timeline, vis):
        receipt['sourceVideoSha256'] = digest
    for row in timeline['samples'] + vis['samples']:
        row.pop('jointName')
        row.update(landmark='region', contactRegion='foot')
    for index, row in enumerate(timeline['samples']):
        row.update(visible=False, surface='raised_surface')
        if index in (2, 3):
            row.update(contactState='no_contact', surface='none')
    timeline.update(complete=True, expectedSampleIds=[r['sampleId'] for r in timeline['samples']])
    if case == 'gap':
        timeline['samples'].pop(1)
    if case == 'occluded':
        vis['samples'][2]['visibility'] = 'occluded'
    if case == 'ambiguous':
        timeline['samples'][1].update(contactState='unknown', surface='unknown')
    result = reconcile_regional_foot_contacts(video, ref, obs)
    if case != 'unchanged':
        assert result == timeline
        assert any(r['contactState'] == 'no_contact' for r in result['samples'])
        return
    assert all(r['contactState'] == 'direct_contact' for r in result['samples'])
    assert timeline['samples'][2]['contactState'] == result['samples'][2]['rawContactState'] == 'no_contact'
    assert result['samples'][2]['regionalContactReconciliation']['sourceVideoSha256'] == digest
    obs['contactTimeline'] = result
    vis['samples'][2]['visibility'] = 'unknown'
    assert reconcile_regional_foot_contacts(video, ref, obs) == timeline
