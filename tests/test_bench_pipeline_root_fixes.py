import copy
import json
from pathlib import Path

import numpy as np
import pytest
from scipy.spatial.transform import Rotation

from exercise_motion_pkg.pose_fidelity import registered_camera_pose_fidelity_metrics
from exercise_motion_pkg.temporal_quality import track_discontinuity_metrics
from exercise_motion_pkg.loop_cycles import rank_loop_cycles
from exercise_motion_pkg.structural_refinement import preserve_terminal_bone_lengths
from exercise_motion_pkg.models import MotionClip, MotionFrame
from exercise_motion_pkg import structural_refinement as refinement


def motion_fixture():
    joints = json.loads((Path(__file__).parent/'fixtures/sequence_stabilization_stance.json').read_text())['joints']
    frames = []
    for i in range(20):
        points = copy.deepcopy(joints)
        points['left_wrist'][0] += .15*np.sin(i/19*np.pi)
        frames.append({'timeSec': i/30, 'joints': points})
    return {'fps': 30., 'jointNames': list(joints), 'frames': frames}


def test_camera_registration_is_invariant_to_rigid_scene_rotation():
    motion = motion_fixture()
    camera = Rotation.from_euler('xyz', [23., 37., -18.], degrees=True)
    source = {'frames': [{'sourceTimeSec': f['timeSec'], 'joints':
              {n: (camera.apply(p)[:2]*.4+[.3, .6]).tolist() for n, p in f['joints'].items()}}
              for f in motion['frames']]}
    for angles in ([0, 0, 0], [45, 70, -12], [-32, 10, 90]):
        rotated = copy.deepcopy(motion)
        rotation = Rotation.from_euler('xyz', angles, degrees=True)
        for frame in rotated['frames']:
            frame['joints'] = {n: (rotation.apply(p)+[1, 2, 3]).tolist() for n, p in frame['joints'].items()}
        metrics = registered_camera_pose_fidelity_metrics(source, rotated)
        assert metrics['p90JointErrorBodyRatio'] < 1e-5
    damaged = copy.deepcopy(motion)
    for frame in damaged['frames']:
        frame['joints']['left_wrist'][0] += .5
    metrics = registered_camera_pose_fidelity_metrics(source, damaged)
    assert metrics['perJointMedianErrorBodyRatio']['left_wrist'] > .1


def test_source_correction_uses_elevated_camera_and_preserves_world_anchors():
    motion = motion_fixture()
    camera = Rotation.from_euler('xyz', [25., 35., -10.], degrees=True)
    target = copy.deepcopy(motion)
    rotation = Rotation.from_euler('z', 18., degrees=True)
    for frame in target['frames']:
        shoulder = np.asarray(frame['joints']['left_shoulder'])
        for name in ('left_elbow', 'left_wrist', 'left_hand'):
            frame['joints'][name] = (shoulder+rotation.apply(np.asarray(frame['joints'][name])-shoulder)).tolist()
    source = {'frames': [{'sourceTimeSec': f['timeSec'], 'joints':
              {n: (camera.apply(p)[:2]*.4+[.3, .6]).tolist() for n, p in f['joints'].items()}}
              for f in target['frames']]}
    clip = MotionClip(30., motion['jointNames'], [MotionFrame(f['timeSec'],
        {name: tuple(p) for name, p in f['joints'].items()}) for f in motion['frames']])
    result, report = refinement._align_hinge_articulation_to_source_pose(clip,
        source_pose_payload=source, chains=refinement.SOURCE_GUIDED_ARM_CHAINS)
    assert report['applied'] and report['cameraRegistration']['cameraModel'] == 'fixed_scaled_orthographic'
    before = registered_camera_pose_fidelity_metrics(source, motion)
    after = registered_camera_pose_fidelity_metrics(source, refinement._motion_clip_pose_payload(result), camera_reference=before)
    assert after['perJointMedianErrorBodyRatio']['left_wrist'] < before['perJointMedianErrorBodyRatio']['left_wrist']*.7
    for old, new in zip(clip.frames, result.frames):
        for name in ('pelvis', 'left_foot', 'right_foot'):
            np.testing.assert_allclose(old.joints[name], new.joints[name], atol=1e-10)


@pytest.mark.parametrize('fps', [15., 30., 60.])
@pytest.mark.parametrize('jump', [False, True])
def test_temporal_gate_separates_fast_smooth_motion_from_jump_at_each_rate(fps, jump):
    times = np.arange(int(fps*2)+1)/fps
    x = .4*np.tanh((times-1)*8)
    if jump:
        x += .35*(times >= 1)
    tracks = {'pelvis': np.zeros((len(x), 3)).tolist(),
              'left_hand': np.c_[x, np.ones(len(x)), np.zeros(len(x))].tolist()}
    result = track_discontinuity_metrics(tracks, root_joint='pelvis', fps=fps, body_height=1.8)
    assert result['severe'] is jump


def test_temporal_gate_retains_preexisting_sensitivity_on_fast_real_swing():
    # Fixture captured from the rejected wood candidate: a fast but smooth
    # left-hand swing whose 30 Hz steps exceed the coordinated limit. The
    # restored absolute residual floor, unchanged from before the rejected
    # local-prominence experiment, reports its 8 known events. This test locks
    # that preexisting sensitivity instead of expecting the rejected smooth
    # false-positive fix, which hid sustained and off-peak defects.
    fixture = json.loads(
        (Path(__file__).parent / 'fixtures/fast_smooth_hand_swing_loop.json').read_text())
    hand = np.asarray(fixture['leftHandRelativeToPelvis'])
    tracks = {'pelvis': np.zeros((len(hand), 3)).tolist(),
              'left_hand': hand.tolist()}
    kwargs = dict(root_joint='pelvis', fps=fixture['fps'],
                  body_height=fixture['bodyHeightMeters'])
    baseline = track_discontinuity_metrics(tracks, **kwargs)
    assert baseline['severe'] is True
    assert len(baseline['events']) == 8, baseline['events']

    # An off-peak one-frame 1 cm spike must add a fresh event at the injected
    # sample. The rejected prominence arm compared it with the surrounding
    # acceleration and dropped it.
    damaged = hand.copy()
    damaged[20] += [.01, 0., 0.]
    metrics = track_discontinuity_metrics(
        {'pelvis': tracks['pelvis'], 'left_hand': damaged.tolist()}, **kwargs)
    baseline_times = {round(event['timeSec'], 6) for event in baseline['events']}
    new_times = [event['timeSec'] for event in metrics['events']
                 if round(event['timeSec'], 6) not in baseline_times]
    assert any(abs(time - 20/30) <= 2/30 for time in new_times), new_times


def test_temporal_gate_keeps_small_defects_on_fast_real_swing():
    fixture = json.loads(
        (Path(__file__).parent / 'fixtures/fast_smooth_hand_swing_loop.json').read_text())
    hand = np.asarray(fixture['leftHandRelativeToPelvis'])
    peak = int(np.argmax(np.linalg.norm(np.diff(hand, axis=0), axis=-1)))
    one_centimetre = np.array([.01, 0., 0.])
    two_centimetres = np.array([.02, 0., 0.])
    cases = {
        'one_frame_spike': np.concatenate(
            [hand[:peak], (hand[peak] + one_centimetre)[None, :], hand[peak + 1:]]),
        'persistent_offset': np.concatenate(
            [hand[:peak], hand[peak:] + two_centimetres]),
        'two_frame_offset': np.concatenate(
            [hand[:peak], hand[peak:peak + 2] + two_centimetres, hand[peak + 2:]]),
        'off_peak_one_centimetre_spike': np.concatenate(
            [hand[:20], (hand[20] + one_centimetre)[None, :], hand[21:]]),
    }
    for label, damaged in cases.items():
        metrics = track_discontinuity_metrics(
            {'pelvis': np.zeros((len(damaged), 3)).tolist(),
             'left_hand': damaged.tolist()},
            root_joint='pelvis', fps=fixture['fps'],
            body_height=fixture['bodyHeightMeters'])
        assert metrics['severe'] is True, (label, metrics['events'])


def _fast_swing_track(fps):
    times = np.arange(int(fps * 2) + 1) / fps
    x = .795 * np.sin(2 * np.pi * times)
    return np.c_[x, np.ones(len(x)), np.zeros(len(x))]


def _direction_kink(track, peak, degrees):
    angle = np.deg2rad(degrees)
    cosine, sine = np.cos(angle), np.sin(angle)
    rotation = np.array([[cosine, -sine, 0.], [sine, cosine, 0.], [0., 0., 1.]])
    velocity = np.diff(track, axis=0)
    velocity[peak:] = velocity[peak:] @ rotation.T
    return np.concatenate([track[:1], track[:1] + np.cumsum(velocity, axis=0)])


@pytest.mark.parametrize('fps', [24., 30., 60., 90., 120.])
def test_temporal_gate_detects_centimetre_defects_and_small_kinks(fps):
    # A 1 cm residual spike and the small kinks must clear the absolute floor
    # and step limits at every rate, while the smooth sinusoidal swing stays
    # below the residual floor on its own. The rejected prominence ratio was
    # what dropped small defects, so it is not part of this discrimination.
    track = _fast_swing_track(fps)
    # Land the defect on the 30 Hz evaluation grid; between grid samples the
    # shared resampling attenuates one-frame defects for old and new alike.
    peak = int(round(fps * .5))
    offset = np.array([.02, 0., 0.])
    cases = {
        'one_centimetre_spike': np.concatenate([
            track[:peak], (track[peak] + [.01, 0., 0.])[None, :], track[peak + 1:]]),
        'two_centimetre_persistent': np.concatenate([
            track[:peak], track[peak:] + offset]),
        'two_centimetre_two_frame': np.concatenate([
            track[:peak], track[peak:peak + 2] + offset, track[peak + 2:]]),
        'ten_degree_kink': _direction_kink(track, peak, 10.),
        'fifteen_degree_kink': _direction_kink(track, peak, 15.),
    }
    for label, damaged in cases.items():
        metrics = track_discontinuity_metrics(
            {'pelvis': np.zeros((len(damaged), 3)).tolist(),
             'left_hand': damaged.tolist()},
            root_joint='pelvis', fps=fps, body_height=.78)
        assert metrics['severe'] is True, (label, fps, metrics['events'])
    smooth = track_discontinuity_metrics(
        {'pelvis': np.zeros((len(track), 3)).tolist(),
         'left_hand': track.tolist()},
        root_joint='pelvis', fps=fps, body_height=.78)
    assert smooth['severe'] is False, smooth['events']


@pytest.mark.parametrize('fps', [30., 45., 60., 90., 120.])
def test_temporal_gate_keeps_jump_detection_for_fast_limb_swing(fps):
    # Fast swing at each rate: a genuine one-sided step discontinuity must still
    # be rejected by the restored absolute floor and coordinated step limits.
    times = np.arange(int(fps * 2) + 1) / fps
    x = .795 * np.sin(2 * np.pi * times)
    tracks = {'pelvis': np.zeros((len(x), 3)).tolist(),
              'left_hand': np.c_[x, np.ones(len(x)), np.zeros(len(x))].tolist()}
    smooth = track_discontinuity_metrics(tracks, root_joint='pelvis', fps=fps, body_height=.78)
    assert smooth['severe'] is False, smooth['events']
    jump_x = x + .12 * (times >= 1.)
    jump = track_discontinuity_metrics(
        {'pelvis': tracks['pelvis'],
         'left_hand': np.c_[jump_x, np.ones(len(x)), np.zeros(len(x))].tolist()},
        root_joint='pelvis', fps=fps, body_height=.78)
    assert jump['severe'] is True


def test_temporal_gate_flags_sustained_alternating_jitter():
    # Sustained frame-to-frame jitter raises every residual, so a local
    # prominence ratio absorbs it into its own background. The restored
    # absolute floor must keep flagging it.
    sample_count = 60
    alternating = np.zeros((sample_count, 3))
    alternating[::2, 0] = .02
    alternating[1::2, 0] = -.02
    metrics = track_discontinuity_metrics(
        {'pelvis': np.zeros((sample_count, 3)).tolist(),
         'left_hand': alternating.tolist()},
        root_joint='pelvis', fps=30., body_height=.78)
    assert metrics['severe'] is True


def test_source_aware_gate_accepts_source_faithful_fast_swing():
    # The fixture's fast swing produces absolute residual candidates at the
    # leg-length scale. Supplied as its own reference, every candidate is
    # explained by the source motion and must not be reported as introduced.
    fixture = json.loads(
        (Path(__file__).parent / 'fixtures/fast_smooth_hand_swing_loop.json').read_text())
    hand = np.asarray(fixture['leftHandRelativeToPelvis'])
    tracks = {'pelvis': np.zeros((len(hand), 3)).tolist(),
              'left_hand': hand.tolist()}
    kwargs = dict(root_joint='pelvis', fps=fixture['fps'],
                  body_height=fixture['bodyHeightMeters'])
    metrics = track_discontinuity_metrics(
        tracks, reference_tracks=tracks, reference_fps=fixture['fps'], **kwargs)
    assert metrics['referencePolicy'] == 'source_relative_residual_excess_v1'
    assert metrics['events'], 'the absolute candidates are retained as evidence'
    assert all(event['introducedByProcessing'] is False for event in metrics['events'])


def test_source_aware_gate_rejects_defects_introduced_on_fast_swing():
    fixture = json.loads(
        (Path(__file__).parent / 'fixtures/fast_smooth_hand_swing_loop.json').read_text())
    hand = np.asarray(fixture['leftHandRelativeToPelvis'])
    tracks = {'pelvis': np.zeros((len(hand), 3)).tolist(),
              'left_hand': hand.tolist()}
    kwargs = dict(root_joint='pelvis', fps=fixture['fps'],
                  body_height=fixture['bodyHeightMeters'])
    peak = int(np.argmax(np.linalg.norm(np.diff(hand, axis=0), axis=-1)))
    one_centimetre = np.array([.01, 0., 0.])
    two_centimetres = np.array([.02, 0., 0.])
    cases = {
        'one_frame_spike': np.concatenate(
            [hand[:peak], (hand[peak] + one_centimetre)[None, :], hand[peak + 1:]]),
        'persistent_offset': np.concatenate(
            [hand[:peak], hand[peak:] + two_centimetres]),
        'two_frame_offset': np.concatenate(
            [hand[:peak], hand[peak:peak + 2] + two_centimetres, hand[peak + 2:]]),
        'dense_kink': _direction_kink(hand, peak, 10.),
    }
    for label, damaged in cases.items():
        metrics = track_discontinuity_metrics(
            {'pelvis': tracks['pelvis'], 'left_hand': damaged.tolist()},
            reference_tracks=tracks, reference_fps=fixture['fps'], **kwargs)
        introduced = [event for event in metrics['events']
                      if event['introducedByProcessing']]
        assert introduced, (label, metrics['events'])


def test_source_aware_gate_rejects_introduced_sustained_jitter():
    sample_count = 60
    source = np.zeros((sample_count, 3))
    jittered = np.zeros((sample_count, 3))
    jittered[::2, 0] = .02
    jittered[1::2, 0] = -.02
    metrics = track_discontinuity_metrics(
        {'pelvis': source.tolist(), 'left_hand': jittered.tolist()},
        root_joint='pelvis', fps=30., body_height=.78,
        reference_tracks={'pelvis': source.tolist(), 'left_hand': source.tolist()},
        reference_fps=30.)
    assert any(event['introducedByProcessing'] for event in metrics['events'])
    assert len(metrics['events']) >= 50, metrics['events']


def test_source_aware_gate_rejects_one_frame_impulse_below_the_speed_gate():
    # A spike on an otherwise static limb never clears the absolute speed gate,
    # yet it is a real interpolation defect. The source-relative path must
    # still report it as introduced.
    sample_count = 60
    source = np.zeros((sample_count, 3))
    damaged = source.copy()
    damaged[20] += [0., .01, 0.]
    metrics = track_discontinuity_metrics(
        {'pelvis': source.tolist(), 'left_hand': damaged.tolist()},
        root_joint='pelvis', fps=30., body_height=.78,
        reference_tracks={'pelvis': source.tolist(), 'left_hand': source.tolist()},
        reference_fps=30.)
    introduced = [event for event in metrics['events']
                  if event['introducedByProcessing']]
    assert introduced, metrics['events']
    assert all(event['absoluteCandidate'] is False for event in introduced)


def _wood_fixture():
    return json.loads(
        (Path(__file__).parent / 'fixtures/wood_knot_source_aware_reference.json').read_text())


def _wood_metrics(joints, reference):
    fixture = _wood_fixture()
    names = fixture['jointNames']
    doubled_out = np.concatenate([joints, joints], axis=0)
    doubled_ref = np.concatenate([reference, reference, reference[:1]], axis=0)
    metrics = track_discontinuity_metrics(
        {name: doubled_out[:, index].tolist() for index, name in enumerate(names)},
        root_joint='pelvis', fps=fixture['fps'],
        body_height=fixture['bodyHeightMeters'],
        reference_tracks={name: doubled_ref[:, index].tolist()
                          for index, name in enumerate(names)},
        reference_fps=fixture['fps'])
    # First copy only, matching the production intra-clip window.
    seam_time = len(joints)/fixture['fps']
    metrics = dict(metrics, events=[
        event for event in metrics['events'] if event['timeSec'] < seam_time])
    return metrics


def test_retained_wood_acceptance_with_a_distinct_reference():
    # The review's missing committed coverage: the retained artifact evaluated
    # against its real controlledArticulationReferenceJoints, never against a
    # copy of itself.
    fixture = _wood_fixture()
    metrics = _wood_metrics(np.asarray(fixture['joints']), np.asarray(fixture['reference']))
    assert metrics['referenceStatus'] == 'enabled'
    assert metrics['events'], 'fast source arcs stay reported as evidence'
    assert not [event for event in metrics['events'] if event['introducedByProcessing']], \
        metrics['events']


def test_retained_wood_records_alignment_scale_and_coverage():
    fixture = _wood_fixture()
    metrics = _wood_metrics(np.asarray(fixture['joints']), np.asarray(fixture['reference']))
    assert metrics['referenceNativeFps'] == fixture['fps']
    assert metrics['referenceAlignmentShiftFrames'] == 0
    # Recorded, not silently trusted: the retained fit travels within ~2% of
    # its articulation reference; any producer drift will show here first.
    assert .95 < metrics['referenceAmplitudeRatio'] < 1.05
    grid_end = (2*len(fixture['joints']) - 1)/fixture['fps']
    assert metrics['referenceCoverageEndSec'] >= grid_end


def test_perpendicular_impulse_survives_source_curvature_masking():
    # v1423 counterexample: a one-frame ~1 cm impulse on left_hand frame 54 of
    # the retained artifact left the residual magnitude inside the historical
    # floor while adding a large directional residual. The magnitude-only
    # channel explained it away; the vector channel must introduce it.
    fixture = _wood_fixture()
    joints = np.asarray(fixture['joints'])
    counterexample = fixture['orthogonalCounterexample']
    damaged = joints.copy()
    column = fixture['jointNames'].index(counterexample['joint'])
    damaged[counterexample['frame'], column] += counterexample['impulseMeters']
    metrics = _wood_metrics(damaged, np.asarray(fixture['reference']))
    hits = [event for event in metrics['events']
            if event['introducedByProcessing'] and event['joint'] == counterexample['joint']
            and abs(event['timeSec'] - counterexample['frame']/fixture['fps']) <= 2.5/fixture['fps']]
    assert hits, metrics['events']
    body = fixture['bodyHeightMeters']
    for event in hits:
        magnitude_excess = (event['velocityResidualBodyRatioAt30Hz']
                            - event['referenceVelocityResidualBodyRatioAt30Hz'])*body
        # Proves the vector channel is the discriminator here: the historical
        # magnitude test alone would have explained this sample away.
        assert magnitude_excess <= max(event['referenceVelocityResidualBodyRatioAt30Hz']
                                       * body/3., .003*body), event


def test_reference_alignment_drift_is_recorded_but_never_repaired():
    # A whole-frame offset between reference and output is either a producer
    # clock mistake or a real phase defect. Re-anchoring the reference on the
    # best shift would hide both; the metric must record the shift while the
    # honest shift-0 classification keeps flagging the mis-phased residuals.
    fixture = _wood_fixture()
    joints = np.asarray(fixture['joints'])
    drifted_reference = np.roll(np.asarray(fixture['reference']), 1, axis=0)
    metrics = _wood_metrics(joints, drifted_reference)
    assert metrics['referenceStatus'] == 'enabled'
    assert metrics['referenceAlignmentShiftFrames'] == 1
    assert metrics['referenceMisalignmentMeters'] > 0.
    assert [event for event in metrics['events'] if event['introducedByProcessing']], \
        'phase drift must stay visible'


def test_missing_or_short_reference_is_surfaced_not_silently_absolute():
    fixture = _wood_fixture()
    joints = np.asarray(fixture['joints'])
    reference = np.asarray(fixture['reference'])
    doubled_out = np.concatenate([joints, joints], axis=0)
    tracks = {name: doubled_out[:, index].tolist()
              for index, name in enumerate(fixture['jointNames'])}
    body = fixture['bodyHeightMeters']
    without = track_discontinuity_metrics(tracks, root_joint='pelvis',
                                          fps=fixture['fps'], body_height=body)
    assert without['referenceStatus'] == 'not_supplied'
    assert 'referencePolicy' not in without
    doubled_ref = np.concatenate([reference, reference, reference[:1]], axis=0)
    reference_tracks = {name: doubled_ref[:, index].tolist()
                        for index, name in enumerate(fixture['jointNames'])}
    # Two closing samples short: classification must report the coverage gap
    # instead of silently reverting to the absolute-only false-positive mode.
    for name in reference_tracks:
        reference_tracks[name] = reference_tracks[name][:-2]
    truncated = track_discontinuity_metrics(tracks, root_joint='pelvis',
                                            fps=fixture['fps'], body_height=body,
                                            reference_tracks=reference_tracks,
                                            reference_fps=fixture['fps'])
    assert truncated['referenceStatus'] == 'insufficient_coverage'
    assert truncated['evaluatedCoverageEndSec'] > truncated['referenceCoverageEndSec']
    assert 'referencePolicy' not in truncated


@pytest.mark.parametrize('fps', [24., 25., 45., 50.])
def test_source_aware_classification_survives_every_clip_rate(fps):
    # v1423 P1: the duration guard rejected perfectly aligned references
    # whenever the evaluation grid quantised past the doubled reference end
    # (24/25/45/50/23.976 fps), silently reverting to the old false positives.
    times = np.arange(int(round(fps*2))+1)/fps
    hand = np.c_[.795*np.sin(2*np.pi*times), np.ones(len(times)), np.zeros(len(times))]
    doubled = np.concatenate([hand, hand, hand[:1]], axis=0)
    tracks = {'pelvis': np.zeros((len(doubled), 3)).tolist(),
              'left_hand': doubled.tolist()}
    metrics = track_discontinuity_metrics(
        tracks, root_joint='pelvis', fps=fps, body_height=.78,
        reference_tracks=dict(tracks), reference_fps=fps)
    assert metrics['evaluationFps'] == max(30., fps)
    assert metrics['referenceStatus'] == 'enabled', metrics
    assert not [event for event in metrics['events'] if event['introducedByProcessing']], \
        metrics['events']


@pytest.mark.parametrize('fps', [60., 120.])
def test_off_grid_spikes_and_alternating_jitter_survive_high_rate_evaluation(fps):
    # v1423 P2: the fixed 30 Hz grid subsampled faster inputs, so a one-frame
    # defect between grid samples vanished and frame-alternating jitter
    # aliased into a constant offset. Evaluation now uses the native sample
    # clock, so both must be detected at their true times.
    times = np.arange(int(round(fps*2))+1)/fps
    hand = np.c_[.795*np.sin(2*np.pi*times), np.ones(len(times)), np.zeros(len(times))]
    tracks = {'pelvis': np.zeros((len(hand), 3)).tolist(),
              'left_hand': hand.tolist()}
    peak = int(round(fps*.5)) + 1  # deliberately off the 30 Hz grid
    spiked = hand.copy()
    spiked[peak] += [.01, 0., 0.]
    metrics = track_discontinuity_metrics(
        {'pelvis': tracks['pelvis'], 'left_hand': spiked.tolist()},
        root_joint='pelvis', fps=fps, body_height=.78,
        reference_tracks=tracks, reference_fps=fps)
    hits = [event for event in metrics['events']
            if event['introducedByProcessing']
            and abs(event['timeSec'] - peak/fps) <= 1.5/fps]
    assert hits, metrics['events']
    jittered = hand.copy()
    jittered[::2, 1] += .02
    jittered[1::2, 1] -= .02
    metrics = track_discontinuity_metrics(
        {'pelvis': tracks['pelvis'], 'left_hand': jittered.tolist()},
        root_joint='pelvis', fps=fps, body_height=.78,
        reference_tracks=tracks, reference_fps=fps)
    introduced = [event for event in metrics['events'] if event['introducedByProcessing']]
    assert len(introduced) >= 8, len(introduced)


def test_terminal_bones_use_current_edits_despite_initial_noop_metadata():
    payload = motion_fixture()
    frames = [MotionFrame(f['timeSec'], {n: tuple(p) for n, p in f['joints'].items()}) for f in payload['frames']]
    original = MotionClip(30., payload['jointNames'], frames)
    changed = copy.deepcopy(original)
    for frame in changed.frames:
        frame.joints['left_hand'] = tuple(np.array(frame.joints['left_wrist'])+[.3, 0, 0])
    result, report = preserve_terminal_bone_lengths(changed, original)
    assert report.get('reason') != 'source_preserving_refinement_changed_no_joints'
    assert report['applied']
    lengths = [np.linalg.norm(np.array(f.joints['left_hand'])-f.joints['left_wrist']) for f in result.frames]
    assert max(lengths)-min(lengths) < 1e-6


def test_cycle_diagnostics_remain_available_when_geometry_proposals_fail():
    payload = motion_fixture()
    for i, frame in enumerate(payload['frames']):
        for point in frame['joints'].values():
            point[0] += i*.1
    diagnostics = {}
    assert not rank_loop_cycles(payload, endpoint_correction_ratio=.06, diagnostics=diagnostics)
    assert diagnostics['counts']['intervalPairs'] > 0
    assert diagnostics['counts']['endpointFeasible'] == 0
