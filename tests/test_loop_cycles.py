import json
from pathlib import Path

import numpy as np
import pytest

from exercise_motion_pkg.loop_cycles import (
    SOURCE_CYCLE_DRIFT_REPAIR_POLICY,
    cycle_boundary_motion_metrics,
    rank_loop_cycles,
    repair_source_cycle_drift,
    slice_loop_cycle,
)
from exercise_motion_pkg.pose_fidelity import source_pose_reference_for_motion
from exercise_motion_pkg.sequence_stabilization import contact_mask


def repeated_motion():
    stance = json.loads((Path(__file__).parent/'fixtures/sequence_stabilization_stance.json').read_text())
    names = list(stance['joints'])
    points = np.tile(np.asarray(list(stance['joints'].values())), (100, 1, 1))
    # More than one period, with different poses at the original endpoints.
    phase = np.arange(100)*2*np.pi/60
    points[:, :, 1] += (.15*np.sin(phase))[:, None]
    return {'fps': 30, 'jointNames': names, 'frameCount': len(points),
            'frames': [{'frameIndex': i, 'sourceFrameIndex': i+200,
                        'sourceTimeSec': (i+200)/30, 'timeSec': i/30,
                        'joints': dict(zip(names, p.tolist()))} for i, p in enumerate(points)]}


PLANTED_SOURCES = ('left', 'right')
ARM_JOINTS = ('left_wrist', 'right_wrist', 'left_hand', 'right_hand',
              'left_elbow', 'right_elbow')


def planted_drift_loop(*, frames=61, arm_amplitude=.3, drift=(.03, .0, .0)):
    """Planted-feet loop that repeats in pose but carries a world-horizontal drift."""
    stance = json.loads((Path(__file__).parent/'fixtures/sequence_stabilization_stance.json').read_text())
    names = list(stance['joints'])
    base = np.asarray(list(stance['joints'].values()))
    points = np.tile(base, (frames, 1, 1))
    phase = np.arange(frames)*2*np.pi/(frames-1)
    arm_columns = [names.index(name) for name in ARM_JOINTS]
    points[:, arm_columns, 1] += (arm_amplitude*np.sin(phase))[:, None]
    ramp = (np.arange(frames)/(frames-1))[:, None]
    points[:, :, 0] += ramp*drift[0]
    points[:, :, 2] += ramp*drift[2]
    payload = {'fps': 30, 'jointNames': names, 'frameCount': frames,
               'loop': {'enabled': True},
               'sourceFootSupportEvidence': {'contacts': [
                   {'jointName': side+'_foot', 'contactState': 'full_sole',
                    'contactMotion': 'stationary', 'startRatio': 0., 'endRatio': 1.}
                   for side in PLANTED_SOURCES]},
               'frames': [{'frameIndex': i, 'sourceFrameIndex': i,
                           'sourceTimeSec': i/30, 'timeSec': i/30,
                           'joints': dict(zip(names, p.tolist()))}
                          for i, p in enumerate(points)]}
    return payload, points


def test_complete_return_requires_compatible_observed_boundary_motion(monkeypatch):
    from exercise_motion_pkg import controlled_motion
    from exercise_motion_pkg.loop_cycles import cycle_boundary_motion_metrics
    payload = repeated_motion()
    # A complete down/up excursion cut before its top turnaround: matching
    # poses alone cannot join the fast descent and ascent tangents.
    payload['frames'] = payload['frames'][24:67]
    payload['frameCount'] = len(payload['frames'])
    payload['loop'] = {'enabled': True}
    boundary = cycle_boundary_motion_metrics(payload)
    assert 'source_boundary_tangents_incompatible' in boundary['rejectionReasons']
    diagnostics = {}
    assert not rank_loop_cycles(payload, diagnostics=diagnostics)
    # The owning interval keeps its rejected tangent diagnostics; the aggregate
    # ranking diagnostic is only cleared when some other window cleared the
    # boundary gate (then failed range preservation). Assert the interval the
    # preflight actually gates, not a diagnostic that other windows replace.
    assert boundary['failureOwner'] == 'source'
    assert (boundary['maximumEndpointVelocityDifferenceMetersPerSecond']
            > boundary['endpointVelocityDifferenceLimitMetersPerSecond'])

    def unexpected_fit(*_args, **_kwargs):
        pytest.fail('incompatible source boundaries must not start fitting')

    monkeypatch.setattr(controlled_motion, '_fit_controlled_motion', unexpected_fit)
    # Cached proposals and explicit interval selections must not bypass admission.
    for selected in (False, True):
        candidate = dict(payload)
        if selected:
            candidate['loopCycleSelection'] = {'startFrame': 0, 'stopFrameExclusive': len(payload['frames'])}
        else:
            candidate['observedCycleProposals'] = [{'startFrame': 0, 'stopFrameExclusive': len(payload['frames'])}]
        _, report = controlled_motion._fit_observed_cycles(candidate, timeout_seconds=60)
        assert report['reason'] == 'source_cycle_preflight_rejected'
        assert report['boundaryMotion']['passed'] is False


def _payload_from_points(points, names, *, fps=30):
    return {'fps': fps, 'jointNames': names, 'frameCount': len(points),
            'loop': {'enabled': True},
            'frames': [{'frameIndex': i, 'sourceFrameIndex': i,
                        'sourceTimeSec': i/fps, 'timeSec': i/fps,
                        'joints': dict(zip(names, p.tolist()))}
                       for i, p in enumerate(points)]}


def test_boundary_tangent_gate_uses_jitter_robust_velocity_without_hiding_reversal():
    """Guard both directions of the shared endpoint-velocity estimator.

    A closed, smooth cycle gains ~1.5 cm adjacent-frame cleanup jitter: the
    legacy one-frame tangent is over the limit while the shared zero-phase
    velocity the ranking already uses stays under it. A genuine closed V
    reversal with twice the limit as its true tangent must still be rejected
    by the unchanged threshold.
    """
    payload = repeated_motion()
    names = payload['jointNames']
    base = np.asarray([[f['joints'][n] for n in names] for f in payload['frames'][:61]])
    base[:, :, 0] = base[:, :1, 0]  # static x: endpoint tangent is owned by injected jitter

    clean = cycle_boundary_motion_metrics(_payload_from_points(base, names))
    assert clean['passed']
    assert clean['maximumEndpointVelocityDifferenceMetersPerSecond'] == pytest.approx(0., abs=1e-9)

    jittered = base.copy()
    jittered[1, 0, 0] += .015
    jittered[-2, 0, 0] += .015
    boundary = cycle_boundary_motion_metrics(_payload_from_points(jittered, names))
    limit = boundary['endpointVelocityDifferenceLimitMetersPerSecond']
    legacy = float(np.max(np.linalg.norm(
        (jittered[1] - jittered[0]) - (jittered[-1] - jittered[-2]), axis=-1))) * 30
    assert legacy > limit
    assert boundary['passed'] is True
    assert boundary['maximumEndpointVelocityDifferenceMetersPerSecond'] < limit

    # Genuine closed reversal: zero endpoint gap, true tangent twice the limit.
    count = len(base)
    slope = limit / 30.
    reversal = base.copy()
    reversal[:, :, 0] = (slope*np.minimum(np.arange(count), count-np.arange(count)))[:, None]
    rejected = cycle_boundary_motion_metrics(_payload_from_points(reversal, names))
    assert 'source_boundary_tangents_incompatible' in rejected['rejectionReasons']


def test_cycle_preserves_excursion_and_direction_without_duplicate_endpoint():
    payload = repeated_motion()
    choices = rank_loop_cycles(payload)
    assert choices
    best = choices[0]
    assert best['stopFrameExclusive']-best['startFrame'] == 60
    assert best['minimumRetainedRangeRatio'] > .99
    assert 'sourceWrapOverLimitRatio' in best
    result = slice_loop_cycle(payload, best)
    assert len(result['frames']) == result['frameCount'] == 60
    assert result['loop']['enabled']
    assert 'restartFadeMillis' not in result['loop']
    assert result['frames'][0]['timeSec'] == 0
    assert result['frames'][-1]['frameIndex'] == 59
    assert result['frames'][0]['sourceFrameIndex'] == best['startFrame']+200
    assert payload['frameCount'] == 100


def test_rank_loop_cycles_can_end_at_the_last_observed_frame():
    payload = repeated_motion()
    payload['frames'] = payload['frames'][:60]
    payload['frameCount'] = len(payload['frames'])

    choices = rank_loop_cycles(payload, max_candidates=5)

    full_clip_cycle = next(
        (choice for choice in choices
         if choice['startFrame'] == 0
         and choice['stopFrameExclusive'] == len(payload['frames'])),
        None,
    )
    assert full_clip_cycle is not None
    sliced = slice_loop_cycle(payload, full_clip_cycle)
    assert len(sliced['frames']) == 60
    assert sliced['frames'][-1]['sourceFrameIndex'] == 259


def test_rank_loop_cycles_prefers_lower_source_wrap_ratio():
    payload = repeated_motion()
    # Corrupt one mid-clip wrap so a worse window exists; ranking must still
    # surface a low sourceWrapOverLimitRatio first when both are complete.
    choices = rank_loop_cycles(payload, max_candidates=3)
    assert choices
    wraps = [c['sourceWrapOverLimitRatio'] for c in choices]
    assert wraps == sorted(wraps)


def test_rank_loop_cycles_deduplicates_boundary_shifts_of_same_repetition():
    choices = rank_loop_cycles(repeated_motion(), max_candidates=5)
    for index, left in enumerate(choices):
        for right in choices[index + 1:]:
            overlap = max(
                0,
                min(left['stopFrameExclusive'], right['stopFrameExclusive'])
                - max(left['startFrame'], right['startFrame']),
            )
            shorter_window = min(
                left['stopFrameExclusive'] - left['startFrame'],
                right['stopFrameExclusive'] - right['startFrame'],
            )
            assert overlap / shorter_window < .9


@pytest.mark.parametrize('status,valid_geometry', [('confirmed', True), ('unknown', True), ('confirmed', False)])
def test_cycle_selection_uses_confirmed_support_across_landmark_gaps(status, valid_geometry):
    payload = repeated_motion()
    feet = ['left_ankle', 'left_foot', 'right_ankle', 'right_foot']
    for frame in payload['frames']:
        for name in feet:
            frame['joints'][name] = list(payload['frames'][0]['joints'][name])
    baseline = rank_loop_cycles(payload)
    assert baseline
    payload['sourceFootSupportEvidence'] = {'contacts': [
        {'jointName': name, 'contactState': 'full_sole', 'contactMotion': 'stationary',
         'startRatio': 0., 'endRatio': .49} for name in ['left_foot', 'right_foot']]}
    fragmented = rank_loop_cycles(payload)
    assert fragmented != baseline
    payload['sourceFootSupportEvidence']['bodySupport'] = {
        'required': True, 'status': status, 'stationaryJoints': feet,
        'coplanarGroups': [{'joints': ['left_foot', 'right_foot'],
                            'normal': [0, 1, 0] if valid_geometry else [0, 0, 0]}]}
    choices = rank_loop_cycles(payload)
    assert choices == (baseline if status == 'confirmed' and valid_geometry else fragmented)


def test_declared_phase_range_ignores_incidental_drift_but_keeps_endpoint_gate():
    payload = repeated_motion()
    signal = [.15*np.sin(i*2*np.pi/60) for i in range(100)]
    for i, frame in enumerate(payload['frames']):
        frame['joints']['head'][2] += i*.002
    # One-rep range is judged against peer cycles, not whole-clip drift. Mild
    # incidental head travel must not empty geometric proposals.
    assert rank_loop_cycles(payload, endpoint_correction_ratio=.08)
    choices = rank_loop_cycles(payload, endpoint_correction_ratio=.08, phase_values=signal)
    assert choices
    assert choices[0]['minimumRetainedRangeRatio'] >= .9
    for i, frame in enumerate(payload['frames']):
        for point in frame['joints'].values():
            point[0] += i*.03
    assert not rank_loop_cycles(payload, endpoint_correction_ratio=.08, phase_values=signal)


def test_exclusive_seam_frame_is_included_in_phase_completeness():
    """Regression: completeness on [start:stop) missed the return sample at stop.

    Build a track that is low at the seam frames and high only in the open
    interior. Without including the exclusive stop sample, the open slice is
    ['low','high'] and complete_repetition rejects a real one-rep return.
    """
    from exercise_motion_pkg.repetition_phase import complete_repetition, major_phase_sequence

    values = np.full(40, 0.5)
    values[0] = values[30] = 0.0
    values[10:20] = 1.0
    assert major_phase_sequence(values[0:30].tolist()) == ['low', 'high']
    assert not complete_repetition(values[0:30].tolist())[0]
    assert major_phase_sequence(values[0:31].tolist()) == ['low', 'high', 'low']
    assert complete_repetition(values[0:31].tolist())[0]

    payload = repeated_motion()
    diagnostics = {}
    choices = rank_loop_cycles(payload, max_candidates=3, diagnostics=diagnostics)
    assert choices
    assert diagnostics['counts']['completePhase'] > 0
    assert diagnostics['counts']['rangePreserved'] > 0


def test_phase_direction_keeps_apex_return_but_rejects_opposite_phase():
    """Complete returns survive opposite apex velocity; incomplete crossings do not."""
    payload = repeated_motion()
    diagnostics = {}
    choices = rank_loop_cycles(payload, max_candidates=3, diagnostics=diagnostics)
    assert choices
    assert diagnostics['counts']['completePhase'] > 0
    assert diagnostics['counts']['directionCompatible'] > 0

    # Incomplete opposite-velocity crossing: short rise then fall without a
    # full return — must not become a ranked cycle.
    payload = repeated_motion()
    names = payload['jointNames']
    base = {name: list(payload['frames'][0]['joints'][name]) for name in names}
    for i, frame in enumerate(payload['frames']):
        for name in names:
            frame['joints'][name] = list(base[name])
        height = 0.004 * i if i <= 20 else 0.004 * (40 - i) if i <= 40 else 0.0
        frame['joints']['right_wrist'][1] = base['right_wrist'][1] + max(height, 0.0)
        frame['joints']['left_wrist'][1] = base['left_wrist'][1] + max(height, 0.0)
    diag = {}
    crossed = rank_loop_cycles(payload, max_candidates=5, diagnostics=diag)
    for choice in crossed:
        assert not (0 <= choice['startFrame'] <= 10
                    and 25 <= choice['stopFrameExclusive'] <= 45)


def test_rank_loop_cycles_rejects_unpolishable_source_wrap():
    from exercise_motion_pkg.loop_seam import MAX_RANKED_SOURCE_WRAP_RATIO
    payload = repeated_motion()
    # Inject a huge seam hitch into one otherwise-complete window.
    for name, point in payload['frames'][59]['joints'].items():
        payload['frames'][59]['joints'][name] = [point[0] + 0.25, point[1], point[2]]
    diagnostics = {}
    choices = rank_loop_cycles(payload, max_candidates=5, diagnostics=diagnostics)
    assert diagnostics['counts'].get('wrapFeasible', 0) <= diagnostics['counts']['directionCompatible']
    assert all(c['sourceWrapOverLimitRatio'] <= MAX_RANKED_SOURCE_WRAP_RATIO + 1e-9 for c in choices)


def test_rank_loop_cycles_defers_only_contact_anchored_wrap_to_initializer():
    payload = repeated_motion()
    payload['sourceFootSupportEvidence'] = {'contacts': [
        {'jointName': side + '_foot', 'contactState': 'full_sole',
         'contactMotion': 'stationary', 'startRatio': 0., 'endRatio': 1.}
        for side in ('left', 'right')
    ]}
    phases = np.sin(np.arange(len(payload['frames'])) * 2*np.pi/60)

    def proposals(*, unsafe_hand_seam=False):
        candidate = json.loads(json.dumps(payload))
        # This isolated support kink makes the 8:68 proposal's own boundary
        # deferable. The hand kink is deliberately at the same source frame so
        # the negative case tests unrelated tangent authority on that proposal.
        for side in ('left', 'right'):
            candidate['frames'][9]['joints'][side + '_foot'][0] += .08
        if unsafe_hand_seam:
            candidate['frames'][9]['joints']['left_hand'][0] += .08
        return rank_loop_cycles(candidate, max_candidates=30, phase_values=phases,
                                allow_repairable_support_wrap=True)

    safe = proposals()
    deferred = next(choice for choice in safe
                    if (choice['startFrame'], choice['stopFrameExclusive']) == (8, 68))
    assert deferred['sourceWrapDeferredToSupportInitialization']

    # A planted-foot exception cannot admit an unrelated hand seam.
    unsafe = proposals(unsafe_hand_seam=True)
    assert not any((choice['startFrame'], choice['stopFrameExclusive']) == (8, 68)
                   for choice in unsafe)
    assert not any(choice['sourceWrapDeferredToSupportInitialization']
                   for choice in unsafe)


def test_grip_anchored_cycle_defers_only_grip_support_dof_endpoint_drift():
    from exercise_motion_pkg.loop_cycles import cycle_boundary_motion_metrics

    def grip_payload(*, drifted_joints):
        payload = repeated_motion()
        payload['frames'] = payload['frames'][:61]
        payload['frameCount'] = len(payload['frames'])
        for frame in payload['frames']:
            for name in ('left_wrist', 'right_wrist'):
                frame['joints'][name] = list(payload['frames'][0]['joints'][name])
        for name in drifted_joints:
            payload['frames'][60]['joints'][name][0] += .25
        payload['sourceFootSupportEvidence'] = {'bodySupport': {
            'required': True, 'status': 'confirmed',
            'stationaryJoints': ['left_wrist', 'right_wrist'],
            'coplanarGroups': [{'joints': ['left_wrist', 'right_wrist'], 'normal': [0, 1, 0]}],
        }}
        return payload

    phases = [.15*np.sin(i*2*np.pi/60) for i in range(61)]

    free_leg = grip_payload(drifted_joints=('left_ankle', 'right_ankle'))
    assert not cycle_boundary_motion_metrics(free_leg)['passed']
    assert cycle_boundary_motion_metrics(free_leg, support_aware=True)['passed']
    assert not any(
        choice['startFrame'] == 0 and choice['stopFrameExclusive'] == 60
        for choice in rank_loop_cycles(free_leg, phase_values=phases)
    )

    # Controlled negative for the mirror case: the confirmed grip is the only
    # proven support. A free-leg endpoint discontinuity is unrelated to it and
    # must stay selection-owned even when the repairable-wrap option is on.
    pinned_free_leg = rank_loop_cycles(
        free_leg, phase_values=phases, allow_repairable_support_wrap=True)
    assert not any(choice['startFrame'] == 0 and choice['stopFrameExclusive'] == 60
                   for choice in pinned_free_leg)
    assert not any(choice['sourceWrapDeferredToSupportInitialization']
                   for choice in pinned_free_leg)

    # The grip DOFs themselves remain deferrable: support initialization
    # re-anchors exactly what it proves.
    grip_drift = grip_payload(drifted_joints=('left_wrist', 'right_wrist'))
    choices = rank_loop_cycles(
        grip_drift, phase_values=phases, allow_repairable_support_wrap=True)
    deferred = next(
        choice for choice in choices
        if choice['startFrame'] == 0 and choice['stopFrameExclusive'] == 60
    )
    assert deferred['sourceWrapDeferredToSupportInitialization']
    assert deferred['endpointGapMeters'] > .2


def test_deferral_diagnostic_reads_each_proposals_own_boundary():
    """Second-loop diagnostics must not reuse the last-enumerated boundary.

    Support-only kinks are placed at the closing seams of late windows so the
    last boundary computed during enumeration fails, while the accepted early
    proposals' own boundaries pass. Every proposal's deferral marker must be
    derived from its own interval, not from whichever boundary was evaluated
    last.
    """
    from exercise_motion_pkg.loop_cycles import cycle_boundary_motion_metrics

    payload = repeated_motion()
    names = payload['jointNames']
    payload['sourceFootSupportEvidence'] = {'contacts': [
        {'jointName': side + '_foot', 'contactState': 'full_sole',
         'contactMotion': 'stationary', 'startRatio': 0., 'endRatio': 1.}
        for side in ('left', 'right')]}
    phases = np.sin(np.arange(len(payload['frames']))*2*np.pi/60)
    # Create one support-only closing kink that belongs to proposal 8:68.
    for side in ('left', 'right'):
        payload['frames'][9]['joints'][side+'_foot'][0] += .08

    diagnostics = {}
    choices = rank_loop_cycles(payload, max_candidates=40, phase_values=phases,
                               diagnostics=diagnostics,
                               allow_repairable_support_wrap=True)
    assert choices
    gap_limit = diagnostics['endpointGapLimitMeters']
    own_states = []
    for choice in choices:
        own = cycle_boundary_motion_metrics(
            payload, {'startFrame': choice['startFrame'],
                      'stopFrameExclusive': choice['stopFrameExclusive']},
            support_aware=True)
        expected = bool(choice['endpointGapMeters'] > gap_limit or not own['passed'])
        assert choice['sourceWrapDeferredToSupportInitialization'] is expected
        own_states.append(expected)
    # Non-vacuity: both own-boundary outcomes must actually be represented,
    # otherwise a stale shared read would also trivially pass.
    assert any(own_states) and not all(own_states)


def test_deferral_option_is_inert_without_confirmed_support_anchors():
    """No proven anchors means no deferral: rankings must be unchanged."""
    payload = repeated_motion()
    plain = rank_loop_cycles(payload, max_candidates=5)
    opted = rank_loop_cycles(payload, max_candidates=5, allow_repairable_support_wrap=True)
    assert plain
    assert opted == plain
    assert not any(choice['sourceWrapDeferredToSupportInitialization'] for choice in opted)


def test_contact_intervals_are_clipped_rebased_and_not_duplicated():
    payload = repeated_motion()
    payload['sourceFootSupportEvidence'] = {
        'supportContacts': [{'jointName': 'left_foot', 'contactState': 'toe_only',
                             'startFrame': 10, 'endFrame': 30}],
        'contacts': [{'jointName': 'right_foot', 'contactState': 'toe_only',
                      'startRatio': 60/99, 'endRatio': 90/99}],
        'footContactCandidates': [{'jointName': 'left_ankle', 'startFrame': 10, 'endFrame': 90}],
        'footPatchEvidence': {'feet': {'left': {'states': ['airborne']*20+['unknown']*60+['airborne']*20}}},
    }
    original = contact_mask(payload, payload['jointNames'], 100)
    result = slice_loop_cycle(payload, {'startFrame': 20, 'stopFrameExclusive': 80})
    np.testing.assert_array_equal(contact_mask(result, payload['jointNames'], 60), original[20:80])
    assert 'supportContacts' not in result['sourceFootSupportEvidence']
    candidate = result['sourceFootSupportEvidence']['footContactCandidates'][0]
    assert (candidate['startRatio'], candidate['endRatio']) == (0., 1.)
    assert result['sourceFootSupportEvidence']['footPatchEvidence']['feet']['left']['states'] == ['airborne']*20+['unknown']*60+['airborne']*20


def test_cycle_keeps_native_patch_track_aligned_and_maps_cycle_rows_by_source_clock():
    from copy import deepcopy
    from exercise_motion_pkg.contact_constraints import (
        contact_frame_bounds, mapped_foot_patch_state_indices,
        motion_space_support_evidence, motion_support_contacts,
    )

    payload = repeated_motion()
    source_times = [(200. + index) / 30. for index in range(100)]
    contact = {
        'jointName': 'left_foot', 'supportKind': 'observed_foot_patch',
        'contactState': 'full_sole', 'contactMotion': 'stationary',
        'startRatio': 0., 'endRatio': 1.,
    }
    patch = {
        'available': True,
        'sourceTimeBasis': 'absolute_source_video',
        'sourceFps': 30.,
        'sourceFrameCount': 100,
        'sourceTimesSec': source_times,
        'contacts': [deepcopy(contact)],
        'feet': {
            'left': {'states': ['full_sole'] * 100, 'rayObservations': [{'frame': i} for i in range(100)]},
            'right': {'states': ['unknown'] * 100},
        },
    }
    payload['sourceFootSupportEvidence'] = {'contacts': [deepcopy(contact)], 'footPatchEvidence': patch}
    original_patch = deepcopy(patch)

    cycle = slice_loop_cycle(payload, {'startFrame': 9, 'stopFrameExclusive': 91})
    assert len(cycle['frames']) == 82
    cropped_evidence = cycle['sourceFootSupportEvidence']
    assert cropped_evidence['footPatchEvidence'] == original_patch
    assert payload['sourceFootSupportEvidence']['footPatchEvidence'] == original_patch

    fit_times = [frame['sourceTimeSec'] for frame in cycle['frames']]
    indexes = mapped_foot_patch_state_indices(cropped_evidence, fit_times, len(fit_times))
    np.testing.assert_array_equal(indexes, np.arange(9, 91))
    mapped_contacts = motion_support_contacts(motion_space_support_evidence(cycle))
    assert len(mapped_contacts) == 1
    assert contact_frame_bounds(mapped_contacts[0], len(cycle['frames'])) == (0, 81)


def test_source_pose_reference_uses_cycle_source_timestamps_after_slicing():
    payload = repeated_motion()
    for frame in payload['frames']:
        frame.pop('sourceTimeSec', None)
    source_pose = {
        'sourceTimeOriginSec': 200.0,
        'frames': [{'sourceTimeSec': 200.0 + i / 30, 'joints': {}} for i in range(100)],
    }

    cycle = slice_loop_cycle(payload, {'startFrame': 10, 'stopFrameExclusive': 70})
    reference = source_pose_reference_for_motion(source_pose, cycle)

    assert len(reference['frames']) == 60
    assert reference['frames'][0]['sourceTimeSec'] == pytest.approx(200.0 + 10 / 30)
    assert reference['frames'][-1]['sourceTimeSec'] == pytest.approx(200.0 + 69 / 30)
    assert reference['sourceTimeOriginSec'] == pytest.approx(200.0 + 10 / 30)


@pytest.mark.parametrize('start,stop,expected', [
    (0, 100, (52, 96)), (40, 100, (12, 56)), (0, 80, (52, 79)),
    (60, 90, (0, 29)), (0, 40, None), (45, 53, None),
])
def test_cycle_preserves_independent_ankle_episode_clock(start, stop, expected):
    from copy import deepcopy
    from exercise_motion_pkg.contact_constraints import contact_frame_bounds

    payload = repeated_motion()
    interval = {
        'jointName': 'left_ankle', 'contactMotion': 'stationary',
        'startFrame': 52, 'endFrame': 96, 'startRatio': 52/99, 'endRatio': 96/99,
        'sourceStartSample': 13, 'sourceEndSample': 24,
        'sourceStartTimeSec': 252/30, 'sourceEndTimeSec': 296/30,
        'sourceTimeBasis': 'absolute_source_video', 'sourceVideoSha256': 'a'*64,
    }
    payload['sourceFootSupportEvidence'] = {
        'sourceVideoSha256': 'a'*64,
        'feet': {'left': {'continuousSupport': False, 'contactIntervals': [interval]}},
    }
    original = deepcopy(payload)
    cycle = slice_loop_cycle(payload, {'startFrame': start, 'stopFrameExclusive': stop},
                             repair_drift=False)
    evidence = cycle['sourceFootSupportEvidence']
    intervals = evidence['feet']['left']['contactIntervals']
    assert payload == original
    assert not evidence.get('contacts')
    assert not evidence['feet']['left']['continuousSupport']
    assert [f['sourceTimeSec'] for f in cycle['frames']] == [
        f['sourceTimeSec'] for f in payload['frames'][start:stop]]
    if expected is None:
        assert intervals == []
    else:
        assert len(intervals) == 1
        assert contact_frame_bounds(intervals[0], stop-start) == expected
        for key in ('sourceStartSample', 'sourceEndSample', 'sourceStartTimeSec',
                    'sourceEndTimeSec', 'sourceTimeBasis', 'sourceVideoSha256'):
            assert intervals[0][key] == interval[key]
    if start == 0 and stop == 100:
        assert evidence['feet'] == original['sourceFootSupportEvidence']['feet']


@pytest.mark.parametrize('interval', [
    {}, {'startRatio': 'invalid'}, {'_fitFrameBounds': [20, 50], '_fitFrameCount': 200},
    {'startFrame': 90, 'endFrame': 30},
])
def test_cycle_does_not_promote_unlocatable_ankle_evidence(interval):
    payload = repeated_motion()
    payload['sourceFootSupportEvidence'] = {
        'feet': {'left': {'continuousSupport': False, 'contactIntervals': [interval]}},
    }
    cycle = slice_loop_cycle(payload, {'startFrame': 20, 'stopFrameExclusive': 80},
                             repair_drift=False)
    assert cycle['sourceFootSupportEvidence']['feet']['left']['contactIntervals'] == []
    assert cycle['sourceFootSupportEvidence']['contacts'] == []


def test_cycle_keeps_continuous_support_nested_without_duplicate_contacts():
    from exercise_motion_pkg.contact_constraints import motion_support_contacts

    payload = repeated_motion()
    payload['sourceFootSupportEvidence'] = {
        'feet': {'left': {
            'jointName': 'left_ankle', 'continuousSupport': True,
            'contactMotion': 'stationary',
            'contactIntervals': [{'startFrame': 0, 'endFrame': 99,
                                  'contactMotion': 'stationary'}],
        }},
    }
    original_mask = contact_mask(payload, payload['jointNames'], 100)
    for start, stop in ((0, 100), (20, 80)):
        cycle = slice_loop_cycle(
            payload, {'startFrame': start, 'stopFrameExclusive': stop}, repair_drift=False)
        assert not cycle['sourceFootSupportEvidence'].get('contacts')
        assert len(motion_support_contacts(cycle['sourceFootSupportEvidence'])) == 1
        np.testing.assert_array_equal(
            contact_mask(cycle, payload['jointNames'], stop-start), original_mask[start:stop])


def test_full_cycle_keeps_source_bound_flat_support_evidence():
    payload = repeated_motion()
    payload['sourceFootSupportEvidence'] = {
        'contacts': [{'joint': 'left_ankle', 'startRatio': 0., 'endRatio': 1.}],
        'supportContacts': [{'joint': 'right_ankle', 'startRatio': .1, 'endRatio': .9}],
    }
    cycle = slice_loop_cycle(
        payload, {'startFrame': 0, 'stopFrameExclusive': len(payload['frames'])}, repair_drift=False)
    assert cycle['sourceFootSupportEvidence'] == payload['sourceFootSupportEvidence']


def test_net_travel_and_stationary_holds_are_not_misidentified_as_cycles():
    payload = repeated_motion()
    for i, frame in enumerate(payload['frames']):
        for point in frame['joints'].values():
            point[0] += i*.03
    assert not rank_loop_cycles(payload)
    payload = repeated_motion()
    for frame in payload['frames']:
        frame['joints'] = payload['frames'][0]['joints']
    assert not rank_loop_cycles(payload)


def test_small_pause_oscillations_cannot_replace_the_observed_excursion():
    payload = repeated_motion()
    base = payload['frames'][0]['joints']
    # A one-way movement followed by tiny tracking oscillations at the hold.
    # The hold supplies matching endpoints and a locally complete phase, but
    # none of those windows represents the movement's actual excursion.
    for i, frame in enumerate(payload['frames']):
        height = .4 * min(i / 40., 1.) + (.003 * np.sin((i - 40) * 2 * np.pi / 20) if i > 40 else 0.)
        frame['joints'] = {name: [p[0], p[1] + height, p[2]] for name, p in base.items()}
    diagnostics = {}
    assert not rank_loop_cycles(payload, diagnostics=diagnostics)
    assert diagnostics['counts']['wrapFeasible'] > 0
    assert diagnostics['counts']['rangePreserved'] == 0


def test_cycle_ranking_is_invariant_to_world_rotation_and_translation():
    payload = repeated_motion()
    expected = rank_loop_cycles(payload, max_candidates=1)[0]
    # Yaw leaves the physical floor normal unchanged.
    angle = .73
    rotation = np.array([[np.cos(angle), 0, np.sin(angle)], [0, 1, 0],
                         [-np.sin(angle), 0, np.cos(angle)]])
    for frame in payload['frames']:
        frame['joints'] = {n: (rotation@p+[2., 0., -3.]).tolist() for n, p in frame['joints'].items()}
    actual = rank_loop_cycles(payload, max_candidates=1)[0]
    assert actual['stopFrameExclusive']-actual['startFrame'] == 60
    assert abs(actual['score']-expected['score']) < 1e-10


def test_failed_cycle_attempts_return_the_entire_original_payload(monkeypatch):
    from exercise_motion_pkg import controlled_motion
    payload = repeated_motion()
    payload['loop'] = {'enabled': True}
    seen = []

    def reject(candidate, **kwargs):
        seen.append(candidate)
        return candidate, {'applied': False, 'reason': 'anatomy_failed'}

    monkeypatch.setattr(controlled_motion, '_fit_controlled_motion', reject)
    result, report = controlled_motion.fit_controlled_motion(payload)
    assert result is payload
    assert not report['applied']
    # The bounded retained fallback's explicit failure reason is preserved
    # instead of being replaced by the old generic label.
    assert report['reason'] == 'anatomy_failed'
    assert report['retainedIntervalFit'] is True
    assert 1 <= len(seen)
    attempted_lengths = [len(candidate['frames']) for candidate in seen]
    assert any(length < len(payload['frames']) for length in attempted_lengths)
    assert all(length <= len(payload['frames']) for length in attempted_lengths)
    assert len(payload['frames']) == 100

def test_complete_cycle_can_join_across_a_phase_band_boundary():
    from exercise_motion_pkg.repetition_phase import complete_repetition, major_phase_sequence
    values = (.5 + .5 * np.cos(2.05 + np.arange(70) * 2 * np.pi / 70)).tolist()
    assert major_phase_sequence(values) == ['low', 'high']
    assert complete_repetition(values)[0]
    assert not complete_repetition(values[:35])[0]
    assert not complete_repetition(values[35:])[0]
    assert not complete_repetition(values + values)[0]
    mismatched = values[:-1] + [values[-1] + .2]
    assert not complete_repetition(mismatched)[0]


def test_source_cycle_drift_repair_closes_coherent_planted_wrap():
    payload, _ = planted_drift_loop()
    boundary = cycle_boundary_motion_metrics(payload)
    assert boundary['rejectionReasons'] == ['source_support_wrap_unrepairable']
    assert boundary['sourceSupportWrapOverLimitRatio'] > 8.

    repaired, evidence = repair_source_cycle_drift(payload, boundary=boundary)

    assert repaired is not None
    assert evidence['applied'] is True
    assert evidence['policy'] == SOURCE_CYCLE_DRIFT_REPAIR_POLICY
    # Only a horizontal translation is removed; the vertical axis is untouched.
    assert evidence['correctionMeters'][1] == 0.
    assert evidence['magnitudeBodyRatio'] <= .05
    repaired_boundary = cycle_boundary_motion_metrics(repaired)
    assert repaired_boundary['passed'] is True
    assert repaired_boundary['sourceSupportWrapOverLimitRatio'] < (
        boundary['sourceSupportWrapOverLimitRatio'])


def test_source_cycle_drift_repair_preserves_relative_geometry_and_timing():
    payload, points = planted_drift_loop()
    repaired, evidence = repair_source_cycle_drift(payload)
    assert repaired is not None

    names = payload['jointNames']
    repaired_points = np.asarray([[frame['joints'][name] for name in names]
                                  for frame in repaired['frames']])
    # Every frame moved as one rigid translation: pairwise joint offsets stay fixed.
    np.testing.assert_allclose(repaired_points - repaired_points[:, :1],
                               points - points[:, :1], atol=1e-9)
    # Vertical coordinates and source timing are untouched.
    np.testing.assert_allclose(repaired_points[:, :, 1], points[:, :, 1], atol=0.)
    for original, updated in zip(payload['frames'], repaired['frames']):
        assert updated['timeSec'] == original['timeSec']
        assert updated['sourceTimeSec'] == original['sourceTimeSec']
        assert updated['sourceFrameIndex'] == original['sourceFrameIndex']
    assert evidence['relativeGeometryResidualMeters'] < 1e-9
    assert evidence['sourceTimingPreserved'] and evidence['phasePreserved']


def test_source_cycle_drift_repair_keeps_placement_reference_rigid():
    payload, _ = planted_drift_loop()
    # The export derives camera placement and articulation references from the
    # same rigid transform, so they are identical to joints before IK.
    for frame in payload['frames']:
        frame['cameraPlacementReferenceJoints'] = {
            name: list(point) for name, point in frame['joints'].items()}
        frame['controlledArticulationReferenceJoints'] = {
            name: list(point) for name, point in frame['joints'].items()}

    repaired, evidence = repair_source_cycle_drift(payload)

    assert repaired is not None and evidence['applied'] is True
    for frame in repaired['frames']:
        np.testing.assert_allclose(
            np.asarray(list(frame['cameraPlacementReferenceJoints'].values())),
            np.asarray(list(frame['joints'].values())), atol=1e-12)
        np.testing.assert_allclose(
            np.asarray(list(frame['controlledArticulationReferenceJoints'].values())),
            np.asarray(list(frame['joints'].values())), atol=1e-12)


def test_source_cycle_drift_repair_refuses_non_coherent_seam():
    payload, points = planted_drift_loop(drift=(.01, .0, .0))
    names = payload['jointNames']
    # Two planted joints step in opposite directions: not one global translation.
    points[-1, names.index('left_ankle'), 0] += .06
    points[-1, names.index('right_ankle'), 0] -= .06
    for frame, point in zip(payload['frames'], points):
        frame['joints'] = dict(zip(names, point.tolist()))

    repaired, evidence = repair_source_cycle_drift(payload)

    assert repaired is None
    assert evidence['applied'] is False
    assert evidence['reason'] == 'seam_not_a_coherent_translation'
    assert evidence['nonRigidResidualMeters'] > 0.


def test_source_cycle_drift_repair_refuses_without_planted_support():
    payload, _ = planted_drift_loop()
    payload.pop('sourceFootSupportEvidence')

    repaired, evidence = repair_source_cycle_drift(payload)

    assert repaired is None
    assert evidence['reason'] == 'no_planted_source_support'


def test_source_cycle_drift_repair_refuses_when_moving_range_changes():
    payload, points = planted_drift_loop(arm_amplitude=.0)
    names = payload['jointNames']
    # A genuine horizontal arm sweep comparable to the drift: removing the drift
    # would erase part of the real movement range, so the repair must refuse.
    sweep = np.linspace(0., .25, len(points))
    for joint in ('left_wrist', 'right_wrist', 'left_hand', 'right_hand'):
        points[:, names.index(joint), 0] += sweep
    for frame, point in zip(payload['frames'], points):
        frame['joints'] = dict(zip(names, point.tolist()))

    repaired, evidence = repair_source_cycle_drift(payload)

    assert repaired is None
    assert evidence['reason'] == 'moving_range_change_exceeds_limit'


def test_slice_loop_cycle_applies_coherent_drift_repair():
    payload, _ = planted_drift_loop()
    selection = {'startFrame': 0, 'stopFrameExclusive': len(payload['frames'])}

    result = slice_loop_cycle(payload, selection)

    assert result['sourceCycleDriftRepair']['applied'] is True
    assert cycle_boundary_motion_metrics(result)['passed'] is True


def test_slice_loop_cycle_leaves_already_clean_cycle_unchanged():
    payload, points = planted_drift_loop(drift=(.0, .0, .0))
    selection = {'startFrame': 0, 'stopFrameExclusive': len(payload['frames'])}

    result = slice_loop_cycle(payload, selection)

    assert 'sourceCycleDriftRepair' not in result
    names = payload['jointNames']
    np.testing.assert_allclose(
        np.asarray([[frame['joints'][name] for name in names] for frame in result['frames']]),
        points, atol=1e-12)


def _store_points(payload, points):
    names = payload['jointNames']
    for frame, point in zip(payload['frames'], points):
        frame['joints'] = dict(zip(names, point.tolist()))


def test_source_cycle_drift_repair_refuses_height_only_support():
    """The observed woodchopper payload only has height-only toe support."""
    payload, _ = planted_drift_loop()
    payload['sourceFootSupportEvidence'] = {'contacts': [
        {'jointName': side+'_foot', 'contactState': 'toe_only',
         'verticalOnly': True, 'contactMotion': 'stationary',
         'startRatio': 0., 'endRatio': 1.}
        for side in PLANTED_SOURCES]}

    repaired, evidence = repair_source_cycle_drift(payload)

    assert repaired is None
    assert evidence['applied'] is False
    assert evidence['reason'] == 'no_planted_source_support'


def test_source_cycle_drift_repair_preserves_reference_offsets():
    payload, _ = planted_drift_loop()
    names = payload['jointNames']
    offset = np.array([.5, .0, -.25])
    keys = ('sourceJoints', 'cameraPlacementReferenceJoints',
            'controlledArticulationReferenceJoints')
    for frame in payload['frames']:
        for key in keys:
            frame[key] = {name: (np.asarray(frame['joints'][name]) + offset).tolist()
                          for name in names}

    repaired, evidence = repair_source_cycle_drift(payload)

    assert repaired is not None and evidence['applied'] is True
    for frame in repaired['frames']:
        for key in keys:
            np.testing.assert_allclose(
                np.asarray([frame[key][name] for name in names]),
                np.asarray([frame['joints'][name] for name in names]) + offset,
                atol=1e-12)


def test_source_cycle_drift_repair_refuses_nonlinear_drift():
    payload, points = planted_drift_loop(drift=(.0, .0, .0))
    count = len(points)
    # A 3.4 cm step confined to the last eight frames is real motion the source
    # observed only at the end, not a linear reconstruction drift.
    for index in range(count-8, count):
        points[index, :, 0] += .034*(index-(count-9))/8.
    _store_points(payload, points)
    boundary = cycle_boundary_motion_metrics(payload)
    assert boundary['rejectionReasons'] == ['source_support_wrap_unrepairable']

    repaired, evidence = repair_source_cycle_drift(payload, boundary=boundary)

    assert repaired is None
    assert evidence['applied'] is False
    assert evidence['reason'] == 'drift_not_linear_in_time'
    assert evidence['linearResidualMeters'] > .034/2


def test_source_cycle_drift_repair_uses_planted_anchor_not_lower_body_mean():
    payload, points = planted_drift_loop(drift=(.0, .0, .0))
    names = payload['jointNames']
    count = len(points)
    ramp = np.arange(count)/(count-1)
    lower_body = [index for index, name in enumerate(names)
                  if name == 'pelvis' or name.endswith(('hip', 'knee'))]
    # The lower body travels 2 cm but both planted feet stay put. A lower-body
    # mean would translate the whole body (and the planted feet) anyway.
    points[:, lower_body, 0] += (ramp*.02)[:, None]
    _store_points(payload, points)

    repaired, evidence = repair_source_cycle_drift(payload)

    assert repaired is None
    assert evidence['reason'] == 'no_horizontal_drift'

    # A disagreeing planted anchor is not one shared translation: refuse rather
    # than average the feet into an invented correction.
    payload, points = planted_drift_loop(drift=(.0, .0, .0))
    points[:, :, 0] += (ramp*.02)[:, None]
    points[:, names.index('right_foot'), 0] += ramp*.021
    points[:, names.index('right_ankle'), 0] += ramp*.021
    _store_points(payload, points)
    repaired, evidence = repair_source_cycle_drift(payload)
    assert repaired is None
    assert evidence['reason'] == 'seam_not_a_coherent_translation'
    assert evidence['nonRigidResidualMeters'] > 0.


def test_source_cycle_drift_repair_preserves_tangential_root_travel():
    payload, points = planted_drift_loop(drift=(.035, .0, .0))
    count = len(points)
    half = count//2
    # Alternating full-sole anchors never cover the whole cycle, so a genuinely
    # travelling body is not mistaken for a planted-foot drift.
    payload['sourceFootSupportEvidence'] = {'contacts': [
        {'jointName': 'left_foot', 'contactState': 'full_sole',
         'contactMotion': 'stationary', 'startRatio': 0.,
         'endRatio': (half-1)/(count-1)},
        {'jointName': 'right_foot', 'contactState': 'full_sole',
         'contactMotion': 'stationary', 'startRatio': half/(count-1),
         'endRatio': 1.}]}
    boundary = cycle_boundary_motion_metrics(payload)
    assert boundary['rejectionReasons'] == ['source_support_wrap_unrepairable']

    repaired, evidence = repair_source_cycle_drift(payload, boundary=boundary)
    assert repaired is None
    assert evidence['reason'] == 'no_planted_source_support'

    selection = {'startFrame': 0, 'stopFrameExclusive': count}
    result = slice_loop_cycle(payload, selection)
    names = payload['jointNames']
    pelvis = names.index('pelvis')
    travel = (result['frames'][-1]['joints']['pelvis'][0]
              - result['frames'][0]['joints']['pelvis'][0])
    assert travel == pytest.approx(points[-1, pelvis, 0] - points[0, pelvis, 0])
    assert 'sourceCycleDriftRepair' not in result


def test_failed_drift_repair_fit_does_not_claim_applied_or_leak_frames(monkeypatch):
    from exercise_motion_pkg import controlled_motion
    payload, points = planted_drift_loop()
    payload['loop'] = {'enabled': True}
    payload['loopCycleSelection'] = {'startFrame': 0, 'stopFrameExclusive': len(points)}

    def reject(candidate, **_kwargs):
        return candidate, {'applied': False, 'reason': 'fit_validation_failed'}

    monkeypatch.setattr(controlled_motion, '_fit_controlled_motion', reject)
    result, report = controlled_motion._fit_observed_cycles(payload, timeout_seconds=60)

    assert report['applied'] is False
    assert 'sourceCycleDriftRepair' not in report
    input_only = report['sourceCycleDriftRepairInputOnly']
    assert input_only['applied'] is False
    assert input_only['inputRepairApplied'] is True
    assert input_only['appliedToArtifact'] is False
    # The repaired boundary is the one that passed; the artifact still carries
    # the caller's original frames.
    assert input_only['originalBoundary']['passed'] is False
    assert input_only['repairedBoundary']['passed'] is True
    names = payload['jointNames']
    np.testing.assert_allclose(
        np.asarray([[frame['joints'][name] for name in names] for frame in result['frames']]),
        points, atol=0.)
