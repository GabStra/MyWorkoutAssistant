from exercise_motion_pkg.body_support_observation import _contact_timeline_candidates
from exercise_motion_pkg.feco_review import dense_review_evidence


def test_dense_disagreement_adds_only_a_review_point_without_claiming_stationarity():
    times = [i / 30 for i in range(7)]
    pose = {"coordinateSpace": "normalized_image_xy", "frames": [
        {"sourceTimeSec": t, "joints": {"left_ankle": [.4, .8], "left_heel": [.38, .82],
                                        "left_toe": [.46, .82]},
         "jointConfidence": {"left_ankle": .95, "left_heel": .95, "left_toe": .95}}
        for t in times]}
    patch = {"sourceTimesSec": times, "sourceTimeBasis": "absolute_source_video",
             "feet": {"left": {"states": ["unknown"] + ["full_sole"] * 6}}}
    evidence = {"footPatchEvidence": patch}
    rows = [{"heel": 30, "toes": 91, "sole": 35} for _ in times]
    dense = {"feet": {"left": rows}, "regionSizes": {"heel": 30, "toes": 91, "sole": 35}}
    baseline = _contact_timeline_candidates(pose, evidence)
    assert [r["poseFrameIndex"] for r in baseline] == [0]
    rows[2]["heel"] = 0
    rows[3] = None
    rows[4]["heel"] = 1
    assert _contact_timeline_candidates(pose, evidence, dense=dense) == baseline
    rows[5]["heel"] = 2
    augmented = _contact_timeline_candidates(pose, evidence, dense=dense)
    assert augmented[:-1] == baseline
    assert augmented[-1]["poseFrameIndex"] == 4
    assert augmented[-1]["sourceTrackStationary"] is False
    assert augmented[-1]["reviewOnly"] is True


def test_dense_receipt_cannot_cross_source_identity(tmp_path, monkeypatch):
    monkeypatch.setenv("MWA_FECO_HOME", str(tmp_path))
    steps = []
    pose = {"sourceVideoSha256": "another", "coordinateSpace": "normalized_image_xy"}
    assert dense_review_evidence(tmp_path / "source.mp4", pose, "actual", steps) is None
    assert steps == ["feco_unbound_pose"]


def test_bilateral_contact_preserves_release_and_requires_evidence_on_each_side(monkeypatch):
    import pytest
    from exercise_motion_pkg import feco_contact

    full = {'heel': 30, 'sole': 35, 'toes': 91}
    dense = {'regionSizes': full, 'feet': {
        'left': [full, full, dict(full, heel=0), full],
        'right': [full] * 4}}
    monkeypatch.setattr(feco_contact, 'dense_review_evidence', lambda *args: dense)
    pose = {'sourceVideoSha256': 'source', 'frames': [
        {'sourceTimeSec': index / 30., 'jointConfidence': {'right_ankle': 1.},
         'joints': {'right_ankle': [.2, .7]}} for index in range(4)]}
    receipt = feco_contact.measure_contact(None, pose, {}, {'legs': 'mirrored'})
    assert receipt['fullSole'] == {'right': 'dense_full_contact'}
    assert receipt['sides']['left']['fullFrames'] == 3
    assert not feco_contact.validate_contact({}, None, None, receipt, .003)['passed']
    dense['feet']['left'] = [None] * 4
    with pytest.raises(ValueError, match='feco_left_foot_unobserved'):
        feco_contact.measure_contact(None, pose, {}, {})


def test_contact_requires_heel_and_forefoot_at_each_sample_and_rejects_sliding(monkeypatch):
    import numpy as np
    from exercise_motion_pkg import feco_contact

    payload = {'fixedRig': {'materialFrames': {}}, 'jointNames': [],
               'renderFloorY': 0., 'nativeFootGeometry': {}}
    evidence = {'fullSole': {'left': 'dense_full_contact', 'right': 'dense_full_contact'},
                'stationary': ['left', 'right']}
    vertices = {side: np.zeros((8, 6, 3)) for side in ('left', 'right')}
    monkeypatch.setattr(feco_contact, 'sole_vertices', lambda *args: vertices[args[-1]])

    def check():
        return feco_contact.validate_contact(payload, np.zeros(8), None, evidence, .003, axes={})

    assert check()['passed']
    vertices['right'][3, 0, 1] = .04
    assert not check()['passed']
    vertices['right'].fill(0.)
    vertices['left'][4, :, 2] = .01
    assert not check()['passed']


def test_feco_elevated_knee_conflict_survives_material_inference_without_erasing_direct_evidence():
    from exercise_motion_pkg import feco_contact
    from exercise_motion_pkg.contact_constraints import qualified_stationary_support_runs

    bound = {'sourceVideoSha256': 'clip'}
    joints = {'right_knee': [.4, .45], 'right_ankle': [.2, .46], 'left_ankle': [.3, .8]}
    pose = dict(bound, coordinateSpace='normalized_image_xy', frames=[
        {'joints': joints, 'jointConfidence': dict.fromkeys(joints, .9)} for _ in range(6)])
    receipt = dict(bound, checkpoint=feco_contact.CHECKPOINT, version=1,
                   poseDigest=feco_contact._digest(pose), fullSole={'left': 'dense_full_contact'},
                   sides={'left': {'regionalCounts': [[30, 35, 91]] * 6},
                          'right': {'regionalCounts': [[0, 0, 8]] * 6}})
    toe = dict(jointName='right_foot', surfaceKind='ground',
               source='exact_visual_contact_and_independent_stationary_toe')
    support = dict(bound, feet={'right': {'continuousSupport': False}}, contacts=[toe],
                   bodySupport=dict(bound, status='confirmed', stationaryJoints=['right_knee']),
                   bodySupportObservation=dict(bound, observation={'rightKneeContactSurface': 'bench'}),
                   fecoContact=receipt)
    payload = dict(sourcePoseReference=pose, sourceFootSupportEvidence=support,
                   nativeFootGeometry={'available': True})
    receipt['sides']['right']['regionalCounts'][1] = [0, 0, 91]
    feco_contact.reconcile_ground_support(payload)
    assert support['contacts'] == [toe]
    receipt['sides']['right']['regionalCounts'][1] = [0, 0, 8]
    support['visibleContactEvidence'] = {'observed': True}
    feco_contact.reconcile_ground_support(payload)
    assert support['contacts'] == [toe]
    del support['visibleContactEvidence']
    feco_contact.reconcile_ground_support(payload)
    assert support['contacts'] == []
    assert support['feet']['right']['groundContactConflict']['rejectedContacts'] == [toe]
    runs, diagnostic = qualified_stationary_support_runs(support, 'right', 6)
    assert not runs and diagnostic['reason'] == 'elevated_ankle_at_supported_knee'


def test_stationary_sole_requires_independent_ankle_and_dense_regions_on_same_clock():
    from exercise_motion_pkg.feco_contact import stationary_sole_sides
    from exercise_motion_pkg.feco_review import CHECKPOINT, _digest

    pose = dict(sourceVideoSha256='clip', coordinateSpace='normalized_image_xy', frames=[
        dict(sourceVideoSha256='clip', sourceParentFrameIndex=i, sourceTimeSec=i/30)
        for i in range(3)])
    ankle = dict(jointName='left_ankle', contactMotion='stationary', startFrame=0, endFrame=2,
                 sourceStartSample=0, sourceEndSample=2, sampleCount=3, startRatio=0., endRatio=1.,
                 sourceTimeBasis='absolute_source_video', sourceStartTimeSec=0., sourceEndTimeSec=2/30,
                 confidence=.99)
    counts = [[23, 34, 73] for _ in range(3)]
    receipt = dict(version=1, sourceVideoSha256='clip', poseDigest=_digest(pose),
                   checkpoint=CHECKPOINT, fullSole={'left': 'dense_full_contact'}, stationary=[],
                   sides={'left': dict(regionalCounts=counts, fullFrames=3),
                          'right': dict(regionalCounts=[[0, 0, 3]]*3, fullFrames=0)})
    evidence = dict(sourceVideoSha256='clip', fecoContact=receipt, temporalResolutionSufficient=True,
                    footContactCandidates=[ankle], feet={'left': dict(
                        contactIntervals=[ankle], supportSplitByUnresolvedFootPatch=True)})
    payload = dict(sourceFootSupportEvidence=evidence, sourcePoseReference=pose,
                   canonicalExecution={'stance': 'stationary_bilateral'}, groundContactMode='continuous',
                   nativeFootGeometry={'version': 2},
                   frames=[dict(sourceFrameIndex=i, sourceTimeSec=i/30) for i in range(3)])
    assert stationary_sole_sides(payload, evidence) == {'left'}
    assert receipt['stationary'] == [] and 'contacts' not in evidence
    assert not stationary_sole_sides(payload, dict(evidence, footContactCandidates=[]))
    assert not stationary_sole_sides(payload, dict(evidence, contacts=[dict(jointName='left_foot')]))
    assert not stationary_sole_sides(payload, dict(evidence, bodySupportObservation={
        'observation': {'leftFootSurfaceMotion': 'moving'}}))
    from exercise_motion_pkg.body_support_observation import CONTACT_TIMELINE_POLICY_VERSION
    sample = dict(sampleId='sole', side='right', landmark='foot', visible=True,
                  sourceTrackStationary=True, contactState='full_sole', surface='ground',
                  sourceTimeSec=0., sourceFps=30., sourceFrameIndex=0, sourcePoseFrameIndex=0)
    timeline = dict(schemaVersion=1, policyVersion=CONTACT_TIMELINE_POLICY_VERSION,
                    source='exact_source_visual_contact_timeline', sourceClock='video_frame_zero_seconds',
                    status='observed', sourceVideoSha256='clip', samples=[sample])
    observed = dict(source='exact_source_visual_support_observation', status='observed',
                    sourceVideoSha256='clip', contactTimeline=timeline)
    assert stationary_sole_sides(payload, dict(evidence, bodySupportObservation=observed)) == {'left'}
    sample['side'] = 'left'
    assert not stationary_sole_sides(payload, dict(evidence, bodySupportObservation=observed))
    counts[1][0] = 14
    assert not stationary_sole_sides(payload, evidence)
    counts[1][0] = 23
    payload['frames'][1]['sourceTimeSec'] += .01
    assert not stationary_sole_sides(payload, evidence)
    payload['frames'][1]['sourceTimeSec'] = 1/30
    pose['frames'][1]['sourceParentFrameIndex'] = 4
    payload['frames'][1]['sourceFrameIndex'] = 4
    assert not stationary_sole_sides(payload, evidence)
