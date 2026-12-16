import numpy as np
import pytest
from scipy.spatial.transform import Rotation

from exercise_motion_pkg.motion_placement import contact_consistent_target, root_motion_quality, register_contact_placement


def test_contacts_remove_common_drift_without_changing_articulation():
    stance = np.array([[0., 1., 0.], [-.2, 0., 0.], [.2, 0., 0.], [0., 1.5, .1]])
    truth = np.tile(stance, (60, 1, 1))
    truth[:, 0, 1] += .1*np.sin(np.arange(60)/10.)
    drift = np.column_stack([.2*np.sin(np.arange(60)), np.zeros(60), np.arange(60)*.01])
    observed = truth+drift[:, None, :]
    pinned = np.zeros(observed.shape[:2], dtype=bool)
    pinned[:, 1:3] = True
    result, shift, report = contact_consistent_target(observed, pinned, truth)
    np.testing.assert_allclose(result, truth, atol=1e-12)
    np.testing.assert_allclose(shift, -drift, atol=1e-12)
    assert report['supportedFrames'] == 60
    rotation = Rotation.from_euler('xyz', [.2, .7, -.4]).as_matrix()
    rotated, _, _ = contact_consistent_target(observed@rotation+3, pinned, truth@rotation+3)
    np.testing.assert_allclose(rotated, result@rotation+3, atol=1e-12)


def test_release_preserves_jump_and_no_contact_preserves_travel():
    target = np.zeros((48, 3, 3))
    target[:, :, 0] = np.arange(48)[:, None]*.02
    pinned = np.zeros(target.shape[:2], dtype=bool)
    unchanged, shift, _ = contact_consistent_target(target, pinned, target+10)
    np.testing.assert_array_equal(unchanged, target)
    assert not shift.any()
    target[10:38, :, 1] += (.22*np.sin(np.linspace(0, np.pi, 28)))[:, None]
    pinned[:10, 1:] = True
    pinned[38:, 1:] = True
    anchors = target+[.2, 0., -.3]
    result, _, _ = contact_consistent_target(target, pinned, anchors)
    np.testing.assert_allclose(result[:, :, 1], target[:, :, 1])
    np.testing.assert_allclose(np.diff(result[:, 0, 0]), .02)
    assert root_motion_quality(result[:, 0], 30., .8)['passed']


def test_registered_root_is_preserved_across_contact_membership_changes():
    target = np.zeros((30, 3, 3))
    target[:, 0, 0] = np.linspace(0., .1, len(target))
    anchors = target.copy()
    anchors[:, 1, 0] += .1
    anchors[:, 2, 0] -= .1
    pinned = np.zeros(target.shape[:2], dtype=bool)
    pinned[:15, 1:] = True
    pinned[15:, 1] = True
    reference = target[:, 0] + [0., .03, 0.]
    result, shift, _ = contact_consistent_target(
        target, pinned, anchors, root_reference=reference)
    np.testing.assert_allclose(result[:, 0], reference)
    np.testing.assert_allclose(shift, np.tile([0., .03, 0.], (30, 1)))
    np.testing.assert_array_equal(result[pinned], anchors[pinned])


def test_registration_preserves_root_jerk_with_conflicting_contact_motion():
    count = 90
    points = np.tile([[0., 1., 0.], [-.2, 0., 0.], [.2, 0., 0.]], (count, 1, 1))
    points[:, 0, 1] += .05 * np.sin(np.arange(count) / 15.)
    points[:, 1, 0] += .03 * np.sin(np.arange(count) / 2.)
    pinned = np.zeros(points.shape[:2], dtype=bool)
    pinned[:, 1:] = True
    pinned[35:45, 1] = False
    reference = points[:, 0].copy()
    result, report = register_contact_placement(points, pinned, 0, 30., reference)
    assert report['rootTemporalPreserved']
    assert report['registeredRootJerk'] <= report['rootJerkLimit']
    np.testing.assert_allclose(result-result[:, :1], points-points[:, :1], atol=1e-12)
    assert np.ptp(result[:, 0, 1]) >= .99 * np.ptp(reference[:, 1])


def test_root_continuity_rejects_teleport_but_allows_fast_travel():
    root = np.column_stack([np.arange(60)*.25, np.zeros(60), np.zeros(60)])
    assert root_motion_quality(root, 30., .8)['passed']
    root[30:] += [.3, 0., 0.]
    report = root_motion_quality(root, 30., .8)
    assert not report['passed']
    assert report['frames'] == [29, 30]
    rotation = Rotation.from_euler('xyz', [.2, .7, -.4]).as_matrix()
    assert root_motion_quality(root@rotation+5, 30., .8)['frames'] == report['frames']


def test_stance_registration_removes_placement_reset_without_inventing_contacts():
    truth = np.tile(np.array([[0., 1., 0.], [-.2, 0., 0.], [.2, 0., 0.]]), (60, 1, 1))
    truth[:, 0, 1] += .1*np.sin(np.arange(60)/10.)
    observed = truth.copy()
    observed[30:] += [.3, 0., .2]
    pinned = np.zeros(observed.shape[:2], dtype=bool)
    pinned[:29, 1:] = True
    pinned[31:, 1:] = True
    original_mask = pinned.copy()
    registered, report = register_contact_placement(observed, pinned, 0, 30., truth[:, 0])
    assert report['applied']
    assert root_motion_quality(registered[:, 0], 30., .8)['passed']
    np.testing.assert_array_equal(pinned, original_mask)
    np.testing.assert_allclose(registered-registered[:, :1], observed-observed[:, :1], atol=1e-12)
    # A global coordinate origin remains arbitrary; motion must match.
    np.testing.assert_allclose(np.diff(registered[:, 0], axis=0), np.diff(truth[:, 0], axis=0), atol=.003)


@pytest.mark.parametrize('count,release,landing,reset', [(48, 10, 38, 20), (540, 110, 430, 230)])
def test_registration_preserves_flight_with_an_independent_root_reference(count, release, landing, reset):
    truth = np.tile(np.array([[0., 1., 0.], [-.2, 0., 0.], [.2, 0., 0.]]), (count, 1, 1))
    truth[release:landing, :, 1] += (.22*np.sin(np.linspace(0., np.pi, landing-release)))[:, None]
    observed = truth.copy()
    observed[reset:] += [.3, 0., .2]
    pinned = np.zeros(observed.shape[:2], dtype=bool)
    pinned[:release, 1:] = True
    pinned[landing:, 1:] = True
    registered, report = register_contact_placement(observed, pinned, 0, 30., truth[:, 0])
    assert report['applied']
    np.testing.assert_allclose(registered[:, 0, 1], truth[:, 0, 1], atol=1e-7)
    assert np.ptp(registered[:, 0, 1]) > .21
    np.testing.assert_allclose(registered-registered[:, :1], observed-observed[:, :1], atol=1e-12)


def test_already_registered_stance_is_an_exact_noop():
    points = np.tile(np.array([[0., 1., 0.], [-.2, 0., 0.], [.2, 0., 0.]]), (30, 1, 1))
    pinned = np.zeros(points.shape[:2], dtype=bool)
    pinned[:, 1:] = True
    registered, report = register_contact_placement(points, pinned, 0, 30., points[:, 0])
    np.testing.assert_array_equal(registered, points)
    assert report['reason'] == 'placement_already_coherent'


def test_observed_floor_anchors_remove_vertical_reset_and_preserve_flight():
    count, release, landing = 90, 25, 65
    truth = np.tile(np.array([[0., 1., 0.], [-.2, 0., 0.], [.2, 0., 0.]]), (count, 1, 1))
    truth[release:landing, :, 1] += (.22*np.sin(np.linspace(0., np.pi, landing-release)))[:, None]
    observed = truth.copy()
    observed[:45, :, 1] += .35
    observed[45:, :, 1] -= .2
    pinned = np.zeros(observed.shape[:2], dtype=bool)
    pinned[:release, 1:] = True
    pinned[landing:, 1:] = True
    registered, report = register_contact_placement(observed, pinned, 0, 30., truth[:, 0],
                                                     ground_contacts=pinned, floor=0.)
    assert report['observedGroundEpisodes'] == 4
    np.testing.assert_allclose(registered[:, 0], truth[:, 0], atol=.0001)
    np.testing.assert_allclose(registered-registered[:, :1], observed-observed[:, :1], atol=1e-12)
    assert np.max(registered[release:landing, 1:, 1]) > .21


def test_contact_height_gauge_preserves_articulation_and_relative_support_heights():
    from exercise_motion_pkg.motion_placement import align_registered_contacts_above_floor

    points = np.tile(np.array([[0., 1., 0.], [-.2, -.03, 0.], [.2, .2, 0.]]), (8, 1, 1))
    pinned = np.zeros(points.shape[:2], dtype=bool)
    pinned[:, 1:] = True
    result, shift = align_registered_contacts_above_floor(points, pinned, [1, 2], 0.)
    assert shift == .03
    np.testing.assert_allclose(result[:, 1, 1], 0.)
    np.testing.assert_allclose(result[:, 2, 1], .23)
    np.testing.assert_allclose(result-result[:, :1], points-points[:, :1])
    result, shift = align_registered_contacts_above_floor(points, np.zeros_like(pinned), [1, 2], 0.)
    assert shift == 0.
    np.testing.assert_array_equal(result, points)


def test_cyclic_registration_shares_only_seam_stance_and_preserves_reference_travel():
    count = 40
    points = np.zeros((count, 4, 3))
    points[:, 0, 0] = np.linspace(0., .02, count)
    points[:, 0, 1] = .05*np.sin(2.*np.pi*np.arange(count)/(count - 1))
    # Right ankle is planted across the wrap but the two raw episodes disagree;
    # that mismatch must not become an independent world-space anchor pair.
    points[0:10, 1] = [.2, 0., 0.]
    points[30:40, 1] = [.2, 0., .03]
    points[0:10, 1, 0] += .002*np.sin(np.arange(10))
    points[30:40, 1, 0] += .002*np.sin(np.arange(10))
    points[0:7, 2] = [-.2, 0., 0.]
    points[0:7, 2, 1] += .001*np.sin(np.arange(7))
    # Two interior hand contacts are separate plants and must stay independent.
    points[12:16, 3] = [.1, .5, -.2]
    points[25:29, 3] = [.1, .5, .2]
    points[12:16, 3, 0] += .001*np.sin(np.arange(4))
    points[25:29, 3, 0] += .001*np.sin(np.arange(4))
    pinned = np.zeros((count, 4), dtype=bool)
    pinned[0:10, 1] = pinned[30:40, 1] = True
    pinned[0:7, 2] = True
    pinned[12:16, 3] = pinned[25:29, 3] = True
    reference = points[:, 0].copy()
    plain, plain_report = register_contact_placement(points, pinned, 0, 30., reference)
    registered, report = register_contact_placement(
        points, pinned, 0, 30., reference, cyclic=True)
    assert plain_report['sharedSeamAnchors'] == []
    assert plain_report['independentAnchorCount'] == plain_report['observedEpisodes'] == 5
    assert report['sharedSeamAnchors'] == [
        {'jointIndex': 1, 'episodeFrames': [[0, 10], [30, 40]]}]
    assert report['independentAnchorCount'] == 4
    # Sharing the seam anchor brings the two right-ankle plants together while
    # keeping the pose endpoints distinct (the raw .03 m seam mismatch remains).
    plain_gap = np.linalg.norm(plain[0:10, 1].mean(0) - plain[30:40, 1].mean(0))
    cyclic_gap = np.linalg.norm(registered[0:10, 1].mean(0) - registered[30:40, 1].mean(0))
    assert cyclic_gap < .5*plain_gap
    assert np.linalg.norm(registered[0, 1] - registered[-1, 1]) > .02
    # The cyclic correction closes with the reference's own seam increment.
    np.testing.assert_allclose(registered[0, 0]-registered[-1, 0],
                               reference[0]-reference[-1], atol=2e-3)
    traveling = reference.copy()
    traveling[:, 2] += np.linspace(0., .04, count)
    traveled, _ = register_contact_placement(points, pinned, 0, 30., traveling, cyclic=True)
    np.testing.assert_allclose(traveled[0, 0]-traveled[-1, 0],
                               traveling[0]-traveling[-1], atol=5e-3)
    assert np.linalg.norm(traveled[0, 0]-traveled[-1, 0]) > .02


def test_registration_contact_masks_excludes_requalified_ankle_lift_range():
    from exercise_motion_pkg.controlled_motion import _registration_contact_masks

    names = ['pelvis', 'left_foot', 'right_foot']
    count = 20
    pinned = np.zeros((count, 3), dtype=bool)
    pinned[:, 1:] = True
    ground = pinned.copy()
    frames = [{'sourceFrameIndex': i + 50} for i in range(count)]
    evidence = {
        'sourcePoseDistalAnklePolicyVersion': 1,
        'footPatchEvidence': {'sourceTimesSec': [i / 30.0 for i in range(count)]},
        'feet': {
            'left': {'returningAnkleLiftSampleRange': [4, 15]},
            'right': {'returningAnkleLiftSampleRange': [4, 15]},
        },
    }
    reg_pinned, reg_ground = _registration_contact_masks(pinned, ground, names, frames, evidence)
    # Rest frames [0..3] and [16..19] remain registered; lift range [4..15] is freed.
    assert reg_pinned[:4, 1:].all() and reg_pinned[16:, 1:].all()
    assert not reg_pinned[4:16, 1:].any()
    assert not reg_ground[4:16, 1:].any()
    # Original masks are never mutated.
    assert pinned[:, 1:].all() and ground[:, 1:].all()
