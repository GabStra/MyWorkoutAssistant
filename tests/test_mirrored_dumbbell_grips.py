import numpy as np
from scipy.spatial.transform import Rotation

from exercise_motion_pkg.equipment_scene import SceneRows, infer_scene, solved_equipment


def test_close_mirrored_grips_follow_solved_forearms_and_clear_the_opposite_bell():
    names = [f'{side}_{part}' for side in ('left', 'right')
             for part in ('shoulder', 'elbow', 'wrist', 'hand')]
    right = np.array([[.16, .40, 0.], [.21, .53, .10], [.12, .78, .04], [.08, .86, .02]])
    pose = np.vstack((right * [-1., 1., 1.], right))
    reference = np.stack((pose, pose))
    equipment = {'handRelationship': 'independent'}
    scene = infer_scene({'requiredEquipment': ['DUMBBELLS']}, reference, names,
                        equipment, floor=0., mirrored=True)
    solved = reference.copy()
    solved[1] = Rotation.from_euler('y', 15., degrees=True).apply(pose)
    result = solved_equipment({**equipment, 'scene': scene}, solved, names)
    rows = SceneRows(result['scene'], names, np.arange(2), 2, True)
    assert rows.validate(solved, None, floor=0.)['passed']
    left, right = [rotation[:, :, 0] for _, _, rotation in rows.solids]
    lateral = solved[:, 4] - solved[:, 0]
    lateral /= np.linalg.norm(lateral, axis=1, keepdims=True)
    reflected = left - 2 * np.sum(left * lateral, axis=1, keepdims=True) * lateral
    np.testing.assert_allclose(reflected, right, atol=1e-10)
    for axis, elbow, wrist in ((left, 1, 2), (right, 5, 6)):
        np.testing.assert_allclose(
            np.sum(axis * (solved[:, wrist] - solved[:, elbow]), axis=1), 0., atol=1e-10)
