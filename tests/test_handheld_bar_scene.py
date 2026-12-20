import copy

import numpy as np
from scipy.spatial.transform import Rotation

from exercise_motion_pkg.equipment_constraints import validate_grip_keyframes
from exercise_motion_pkg.equipment_scene import SceneRows, bind_scene, solved_equipment


def test_handheld_bar_follows_joint_grip_but_keeps_clearance_and_attachment_checks():
    names = ['left_hand', 'right_hand', 'left_hip', 'left_knee']
    points = np.tile([[-.25, .6, .15], [.25, .6, .15], [-.1, .9, 0.], [-.1, .3, 0.]],
                     (3, 1, 1))
    payload = {'exerciseMotionContract': {
        'requiredEquipment': ['BARBELL'], 'implementSupportMode': 'hands_only'},
        'renderFloorY': 0.}
    bound = bind_scene(payload, points, names, {
        'handRelationship': 'rigid_pair', 'endpointPair': names[:2], 'available': True,
        'distanceMeters': .5, 'distanceSource': 'explicit', 'toleranceMeters': .01})
    original = copy.deepcopy(bound)
    solver = SceneRows(bound['scene'], names, np.arange(3), 3, True, solving=True, floor=0.)
    moved = points.copy()
    moved[0, :2] = Rotation.from_euler('y', 15, degrees=True).apply(points[0, :2]) + [0., 0., .1]
    moved[1, :2, 2] = .06  # parallel shaft intersects the thigh
    moved[2, :2, 1] = .18  # plates cross the floor
    rows = solver.residual(moved)
    assert rows.shape == (3, len(solver.owners))
    assert set(solver.owners[-2]) == set(names)
    assert set(solver.owners[-1]) == set(names[:2])
    np.testing.assert_allclose(rows[:, :6], 0., atol=1e-14)
    np.testing.assert_allclose(rows[:, -2:], [[0., 0.], [-.025, 0.], [0., -.02]], atol=1e-14)

    solved = solved_equipment(bound, moved, names)
    assert bound == original
    report = validate_grip_keyframes(payload, moved, names, solved)
    assert report['scene']['maximumAttachmentErrorMeters'] < 1e-12
    assert not report['passed']
    np.testing.assert_allclose(report['scene']['minimumClearanceMeters'], -.025)
    # A submitted implement is independent of the hands, even if spacing still matches.
    detached = moved.copy()
    detached[:, :2, 1] += .08
    submitted = bind_scene(payload, detached, names, bound, {'equipmentConstraints': solved})
    report = validate_grip_keyframes(payload, detached, names, submitted)
    assert not report['passed']
    np.testing.assert_allclose(report['scene']['maximumAttachmentErrorMeters'], .08)

    moved[0, 0, 0] -= .05
    report = validate_grip_keyframes(payload, moved, names, solved_equipment(bound, moved, names))
    assert report['maximumSpacingErrorMeters'] > .04
    assert report['scene']['maximumAttachmentErrorMeters'] > .02


def test_inferred_handheld_bar_contacts_displayed_palms_between_wrists_and_tips():
    names = [s + '_' + j for s in ('left', 'right')
             for j in ('shoulder', 'elbow', 'wrist', 'hand')]
    points = np.tile([[x, y, 0.] for x in (-.25, .25) for y in (1.45, 1.15, .85, .76)],
                     (3, 1, 1))
    payload = {'exerciseMotionContract': {
        'requiredEquipment': ['BARBELL'], 'implementSupportMode': 'hands_only'},
        'renderFloorY': 0.}
    bound = bind_scene(payload, points, names, {
        'handRelationship': 'rigid_pair', 'endpointPair': ['left_hand', 'right_hand'],
        'available': True, 'distanceMeters': .5, 'toleranceMeters': .01,
        'distanceSource': 'robust_reconstruction_estimate'})
    solved = solved_equipment(bound, points, names)
    scene = solved['scene']
    assert scene['palmSpanMeters'] > bound['distanceMeters']
    assert validate_grip_keyframes(payload, points, names, solved)['passed']
    displaced = points.copy()
    displaced[:, :, 1] += .08
    assert not validate_grip_keyframes(payload, displaced, names, solved)['passed']


def test_close_bar_hinge_uses_bound_lockout_preserving_feet_and_grip():
    from exercise_motion_pkg.controlled_motion import FixedRig
    from exercise_motion_pkg.equipment_scene import bar_leg_gaps
    from exercise_motion_pkg.stationary_loop import standing_bar_reference

    joints = dict(pelvis=(0., 1., 0.), spine1=(0., 1.1, 0.), spine2=(0., 1.2, 0.),
                  spine3=(0., 1.35, 0.), neck=(0., 1.5, 0.), head=(0., 1.6, 0.))
    for side, sign in [('left_', -1), ('right_', 1)]:
        for part, x, y, z in [('hip', 0., .9, .1), ('knee', 0., .48, .1),
                              ('ankle', 0., .08, .1), ('foot', .12, .03, .1),
                              ('collar', 0., 1.4, .08), ('shoulder', 0., 1.45, .2),
                              ('elbow', .08, 1.16, .23), ('wrist', .16, .9, .25),
                              ('hand', .19, .81, .25)]:
            joints[side + part] = (x, y, z * sign)
    names = list(joints)
    source = np.tile(list(joints.values()), (60, 1, 1))
    angle = np.r_[np.full(30, 12.), np.full(30, -40.)]
    for i, name in enumerate(names):
        if not name.endswith(('hip', 'knee', 'ankle', 'foot')):
            source[:, i] = Rotation.from_euler('z', angle[:, None], degrees=True).apply(
                source[:, i] - [0., .9, 0.]) + [0., .9, 0.]
    rig = FixedRig(source, names)
    pins = np.zeros(source.shape[:2], dtype=bool)
    frames = []
    for i in range(len(source)):
        coords = {s + j: ([.48 if i < 30 else .7, .2] if j == 'shoulder' else [.5, .5])
                  for s in ('left_', 'right_') for j in ('shoulder', 'hip')}
        frames.append(dict(sourceParentFrameIndex=i, sourceVideoSha256='video',
                           sourceFrameClockSha256='clock', joints=coords,
                           jointConfidence=dict.fromkeys(coords, 1.)))
    payload = dict(fps=30, frames=[dict(sourceFrameIndex=i) for i in range(len(source))],
        exerciseMotionContract=dict(requiredEquipment=['BARBELL'], implementSupportMode='hands_only',
                                    definingAction='Hinge from standing with the bar close to the legs.'),
        canonicalExecution=dict(stance='stationary_bilateral', torso='sagittal', arms='mirrored', legs='mirrored'),
        sourcePoseReference=dict(sourceVideoSha256='video', sourceFrameClockSha256='clock', frames=frames,
                                 imageWidth=400, imageHeight=400, coordinateSpace='normalized_image_xy'),
        sourcePoseCameraReference=dict(sourceTimelineMapping=dict(verified=True, selectedSegmentSha256='video')))
    values, report = standing_bar_reference(rig, rig.initial, payload, pins)
    before, after = rig.decode(rig.initial), rig.decode(values)
    assert report['maximumExtensionCorrectionDegrees'] > 5.
    legs = [j for j, name in enumerate(names) if name.endswith(('hip', 'knee', 'ankle', 'foot'))]
    np.testing.assert_allclose(before[:, legs], after[:, legs], atol=1e-10)
    def span(p):
        return np.linalg.norm(p[:, names.index('left_hand')] - p[:, names.index('right_hand')], axis=1)
    np.testing.assert_allclose(span(after), span(before), atol=1e-10)
    assert 0. < bar_leg_gaps(after, names, palm_bar=True)[0] < .04
    frames[0]['sourceFrameClockSha256'] = 'another clip'
    assert standing_bar_reference(rig, rig.initial, payload, pins) is None
