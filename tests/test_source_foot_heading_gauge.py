"""Focused tests for the uncertainty-aware source-material foot heading gauge.

Covers the toe-only gauge treatment in controlled_motion: the source-fixed
constant bias estimate, its composition in the material rebind (objective and
gate share one gauge), identifiability (a candidate whose heading deviates
from the source is still rejected), the matched gate hinge rows, the legacy
(full-sole/unstamped) no-op, and the residual/Jacobian row-layout invariant.
"""
import json
from pathlib import Path

import numpy as np
import pytest

from exercise_motion_pkg import controlled_motion as motion
from exercise_motion_pkg.native_foot_observations import (
    SourceFootMarkerSampler, projected_foot_vectors,
)


def _rot2(angle_radians):
    cosine, sine = np.cos(angle_radians), np.sin(angle_radians)
    return np.asarray([[cosine, -sine], [sine, cosine]])


def _helper_frames(count=5):
    names = ['pelvis', 'right_ankle', 'right_foot']
    frames = []
    for _ in range(count):
        frames.append({
            'sourceJoints': {'pelvis': [0., 0., 0.], 'right_ankle': [0., 0., 0.],
                             'right_foot': [0., 0., 0.1]},
            'boneSides': {'right_ankle->right_foot': [1., 0., 0.]},
        })
    return names, frames


def _helper_geometry():
    return {'sides': {'right': {
        'ankleToFootJointLengthMeters': 0.1,
        'heelFromAnkleLocalMeters': [0., 0., 0.],
        'toeFromAnkleLocalMeters': [0.15, 0., 0.],
    }}}


def _helper_rays(count=3, ray_angle_degrees=-12.):
    ray = np.asarray([np.cos(np.deg2rad(ray_angle_degrees)),
                      np.sin(np.deg2rad(ray_angle_degrees))])
    rays = []
    for index in range(count):
        rays.append({
            'leftFrame': index, 'rightFrame': index, 'alpha': 0.,
            'ankleJointIndex': 1, 'footJointIndex': 2,
            'sourceRay': ray.copy(), 'sourceSide': 'right', 'motionSide': 'right',
            'targetRay': ray.copy(), 'headingOffsetRadians': 0.,
        })
    return rays


def test_gauge_bias_helper_recovers_constant_offset_from_source_pose():
    names, frames = _helper_frames()
    projection = np.array([[0., 0., 1.], [0., 1., 0.]])
    # Toe material vector points along +x in the image; the ray sits at -12 deg.
    bias = motion._source_material_gauge_bias(
        frames, names, _helper_rays(), projection,
        _helper_geometry()['sides'], 'right', 'right')
    assert bias is not None
    assert bias['biasDegrees'] == pytest.approx(12., abs=1e-6)
    assert bias['sampleCount'] == 3
    assert bias['dispersionP95Degrees'] == pytest.approx(0., abs=1e-6)
    assert bias['basis'] == 'source_material_toe_vs_camera_ray_circular_median'


def test_gauge_bias_helper_requires_identifiable_samples_and_source_data():
    names, frames = _helper_frames()
    projection = np.array([[0., 0., 1.], [0., 1., 0.]])
    assert motion._source_material_gauge_bias(
        frames, names, _helper_rays(count=2), projection,
        _helper_geometry()['sides'], 'right', 'right') is None
    assert motion._source_material_gauge_bias(
        frames, names, _helper_rays(), projection, None, 'right', 'right') is None
    assert motion._source_material_gauge_bias(
        frames, names, _helper_rays(), projection,
        _helper_geometry()['sides'], 'left', 'left') is None
    broken = [{**frame, 'boneSides': {}} for frame in frames]
    assert motion._source_material_gauge_bias(
        broken, names, _helper_rays(), projection,
        _helper_geometry()['sides'], 'right', 'right') is None


def test_rebind_composes_bias_and_keeps_legacy_rows_raw():
    ray = np.asarray([1., 0.])
    bias = -0.33
    rows = [
        {'sourceRay': ray.copy(), 'targetRay': ray.copy(), 'headingOffsetRadians': 0.5,
         'materialGaugeBiasRadians': bias, 'sourceSide': 'right', 'motionSide': 'right',
         'heelPhasePreservation': {'stanceTargetAngleRadians': 0.7,
                                   'nativePhaseRadians': 0.2, 'noiseThresholdRadians': 0.1}},
        {'sourceRay': ray.copy(), 'targetRay': ray.copy(), 'headingOffsetRadians': 0.42,
         'sourceSide': 'left', 'motionSide': 'left'},
    ]
    rebounded = motion._source_foot_pose_constraint(
        {'available': True, 'sourceFootRayObservations': rows},
        sampling_rig={'materialFrames': {'version': 1}},
    )
    debiased, legacy = rebounded['sourceFootRayObservations']
    assert np.allclose(debiased['targetRay'], _rot2(bias) @ ray)
    assert debiased['headingOffsetRadians'] == pytest.approx(bias)
    assert debiased['heelPhasePreservation']['stanceTargetAngleRadians'] == pytest.approx(
        0.7 - 0.5 + bias)
    assert np.allclose(legacy['targetRay'], ray)
    assert legacy['headingOffsetRadians'] == 0.
    assert 'heelPhasePreservation' not in legacy


def _joint_ray_constraint(bias_radians):
    """Gate rows in the joint-ray endpoint mode (no material rig bound)."""
    names = ['pelvis', 'right_ankle', 'right_foot']
    source_ray = np.asarray([1., 0.])
    row = {
        'leftFrame': 0, 'rightFrame': 0, 'alpha': 0.,
        'ankleJointIndex': 1, 'footJointIndex': 2,
        'sourceRay': source_ray.copy(),
        'targetRay': _rot2(bias_radians) @ source_ray,
        'headingOffsetRadians': bias_radians,
        'materialGaugeBiasRadians': bias_radians,
        'sourceSide': 'right', 'motionSide': 'right',
    }
    constraint = {
        'available': True, 'projection': np.array([[0., 0., 1.], [0., 1., 0.]]),
        'sourceFootRayObservations': [row],
    }
    return names, constraint


def _candidate_at_image_angle(angle_degrees):
    points = np.zeros((1, 3, 3))
    points[0, 1] = [0., 1., 0.]
    direction = np.array([0., np.sin(np.deg2rad(angle_degrees)),
                          np.cos(np.deg2rad(angle_degrees))])
    points[0, 2] = points[0, 1] + 0.12 * direction
    return points


def test_debiased_gate_still_rejects_heading_away_from_the_source():
    # The woodchopper right-side case: a -19.3 deg source gauge bias.
    bias = np.deg2rad(-19.3)
    names, constraint = _joint_ray_constraint(bias)
    # Source-faithful candidate: its toe vector sits at the RAW ray rotated by
    # the same source bias, so the debiased residual is zero and it passes.
    evidence = motion._source_foot_ray_fit_evidence(
        _candidate_at_image_angle(-19.3), constraint)
    assert evidence['passed'] is True
    assert evidence['bySide']['right']['gaugeMode'] == 'source_material_gauge_debiased'
    assert evidence['headingOffsetDegreesBySide']['right'] == pytest.approx(-19.3, abs=1e-6)

    # Candidate deviating +25 deg from the source pose is still rejected.
    drifted = motion._source_foot_ray_fit_evidence(
        _candidate_at_image_angle(-19.3 + 25.), constraint)
    assert drifted['passed'] is False
    assert drifted['bySide']['right']['absoluteAngularResidualP95Degrees'] == pytest.approx(
        25., abs=1e-6)

    # A candidate chasing the RAW ray (the old biased objective's pull) deviates
    # +19.3 deg from the source and remains rejected: the bias is fixed to the
    # source and cannot absorb candidate heading error.
    chaser = motion._source_foot_ray_fit_evidence(
        _candidate_at_image_angle(0.), constraint)
    assert chaser['passed'] is False
    assert chaser['bySide']['right']['absoluteAngularResidualP95Degrees'] == pytest.approx(
        19.3, abs=1e-6)


def _material_rig_setup():
    names = ['pelvis', 'left_ankle', 'left_foot', 'right_ankle', 'right_foot']
    q = np.zeros((5, 18))
    q[:, 3:6] = np.array([0., .03, -.02])
    rig_data = dict(
        jointNames=names, parents=[-1, 0, 1, 0, 3], order=list(range(5)),
        rotationJointNames=names, coordinates=q,
        offsets=[[0., 0., 0.], [-.1, -.8, 0.], [0., 0., .134],
                 [.1, -.8, 0.], [0., 0., .134]],
        interpolation='limited_quaternion_hermite_v2')
    rig_data['materialFrames'] = dict(
        version=1, referenceCoordinates=q.copy(),
        referenceBoneSides={f'{side}_ankle->{side}_foot': [[1., 0., 0.]] * 5
                           for side in ('left', 'right')})
    geometry = json.loads((Path(__file__).parent / 'fixtures' / 'native_foot_geometry_v1.json')
                          .read_text(encoding='utf-8'))['reference']
    for side in ('left', 'right'):
        geometry['sides'][side]['toeFromAnkleLocalMeters'][1:] = [.009, .012]
        geometry['sides'][side]['heelFromAnkleLocalMeters'][1:] = [-.006, .015]
    rig = motion.FixedRig.__new__(motion.FixedRig)
    rig.names = names
    rig.parents = rig_data['parents']
    rig.order = rig_data['order']
    rig.offsets = np.asarray(rig_data['offsets'])
    rig.active = list(range(len(names)))
    rig.slots = {joint: 3 + 3 * joint for joint in rig.active}
    rig.width = q.shape[1]
    rig.root = 0
    rig.initial = q.copy()
    rig.material_frames = rig_data['materialFrames']
    rig.native_foot_geometry_for_sampling = geometry
    rig.native_foot_scale_for_sampling = .2
    return rig_data, geometry, rig, q


def _biased_right_rows(rig, q, geometry, bias_radians, residual_radians):
    """Four adjacent right-side ray rows rebound to the material gauge."""
    projection = np.array([[.6, .1, -.2], [0., -.7, .05]])
    clocks = [(0, 1, .25), (1, 2, .5), (2, 3, .75), (3, 4, .2)]
    rows_obs = [dict(leftFrame=left, rightFrame=right, alpha=alpha, motionSide='right')
                for left, right, alpha in clocks]
    sampling = {**motion._sampling_payload(rig, q), '_observationWrap': True}
    sampler = SourceFootMarkerSampler(sampling, rows_obs, geometry, wrap=True)
    vectors = projected_foot_vectors(sampler.sample(q), projection)[:, 0]
    rays = []
    for observation, vector in zip(rows_obs, vectors):
        # Rebind rotates the stored sourceRay by the bias; pre-rotate so the
        # final target sits exactly residual_radians away from the material
        # vector, making the expected p95 hinge deterministic.
        source_ray = _rot2(-bias_radians - residual_radians) @ vector
        rays.append({**observation, 'sourceSide': 'right', 'sourceTime': float(len(rays)),
                     'ankleJointIndex': rig.names.index('right_ankle'),
                     'footJointIndex': rig.names.index('right_foot'),
                     'sourceRay': source_ray / np.linalg.norm(source_ray),
                     'targetRay': source_ray.copy(), 'headingOffsetRadians': 0.,
                     'confidenceWeight': .9, 'materialGaugeBiasRadians': bias_radians})
    constraint = {'available': True, 'projection': projection,
                  'offset': np.array([.1, .2]), 'normalization': 1., 'weight': 2.,
                  'sourceFootRayObservations': rays,
                  'sourceFootHeelImageObservations': [],
                  'sourceFootHeelTrajectoryEvents': [],
                  'sourceFootNativeMarkerVectorObservations': [],
                  'nativeMarkerGeometry': geometry, '_nativeFootObservationWrap': True}
    rebounded = motion._source_foot_pose_constraint(
        constraint, sampling_rig=sampling)
    return constraint, rebounded


def test_hinge_rows_zero_inside_and_positive_outside_the_gate_tolerance():
    rig_data, geometry, rig, q = _material_rig_setup()
    points = motion.decode_rig(rig_data, q) if hasattr(motion, 'decode_rig') else None
    from exercise_motion_pkg.rig_playback import decode_rig
    points = decode_rig(rig_data, q)
    bias = 0.35
    tolerance_radians = motion._source_foot_ray_heading_tolerance_radians()

    _, inside = _biased_right_rows(rig, q, geometry, bias, residual_radians=0.2)
    rows_inside = motion._source_foot_ray_fit_rows(points, inside)
    assert motion._source_foot_ray_hinge_sides(inside) == ['right']
    assert rows_inside.shape[0] == 4 + 1
    assert rows_inside[4] == 0.0  # p95 11.5 deg stays inside the unchanged 15 deg gate
    evidence_inside = motion._source_foot_ray_fit_evidence(points, inside)
    assert evidence_inside['passed'] is True
    assert evidence_inside['bySide']['right']['gaugeMode'] == 'source_material_gauge_debiased'
    assert evidence_inside['bySide']['right']['materialGaugeBiasDegrees'] == pytest.approx(
        np.degrees(bias))

    _, outside = _biased_right_rows(rig, q, geometry, bias, residual_radians=0.55)
    rows_outside = motion._source_foot_ray_fit_rows(points, outside)
    assert rows_outside.shape[0] == 5
    fit_limit = tolerance_radians - motion.SOURCE_FOOT_RAY_FIT_MARGIN_RADIANS
    expected_hinge = motion.SUPPORT_ARTICULATION_FIT_WEIGHT * (0.55 - fit_limit)
    assert rows_outside[4] == pytest.approx(expected_hinge, rel=1e-6)
    assert motion._source_foot_ray_fit_evidence(points, outside)['passed'] is False


def test_hinge_layout_keeps_projection_rows_and_jacobian_shapes_equal():
    from exercise_motion_pkg.rig_playback import decode_rig
    rig_data, geometry, rig, q = _material_rig_setup()
    points = decode_rig(rig_data, q)
    constraint, rebounded = _biased_right_rows(rig, q, geometry, 0.35, residual_radians=0.2)
    constraint['observations'] = [dict(leftFrame=1, rightFrame=2, alpha=.37, jointIndex=0,
                                       sourcePoint=np.zeros(2), confidenceWeight=.7)]
    rows = motion._source_projection_fit_rows(
        points, constraint,
        native_sampling_rig={**motion._sampling_payload(rig, q), '_observationWrap': True})
    jacobian = motion._source_projection_fit_jacobian(
        constraint, frame_count=len(q), joint_count=len(rig.names),
        rig=rig, coordinates=q)
    assert rows.shape[0] == jacobian.shape[0]
    layout = motion._source_physical_foot_layout(constraint, rig, q)
    assert layout['pattern'].shape == (rows.size - 2, q.size)
    assert layout['hingeCount'] == 1
    assert layout['pattern'].getrow(layout['rayCount']).nnz > 0
    # Two short left-side rows (<3) must not open a hinge side.
    assert motion._source_foot_ray_hinge_sides(rebounded) == ['right']


def test_raw_camera_ray_side_also_gets_the_gate_matched_hinge():
    """An un-stamped side is still measured by the same 15 degree gate.

    The hinge must follow gate applicability, not gauge provenance: a side with
    enough observed rays but no material-gauge stamp would otherwise be scored
    against the gate while the objective could not reach it (the workchopper
    left-foot case, where the heel is unobserved).
    """
    from exercise_motion_pkg.rig_playback import decode_rig
    rig_data, geometry, rig, q = _material_rig_setup()
    points = decode_rig(rig_data, q)
    constraint, rebounded = _biased_right_rows(rig, q, geometry, 0.0, residual_radians=0.55)
    for row in rebounded['sourceFootRayObservations']:
        row.pop('materialGaugeBiasRadians', None)
    assert motion._source_foot_ray_hinge_sides(rebounded) == ['right']
    rows = motion._source_foot_ray_fit_rows(points, rebounded)
    assert rows.shape[0] == 5
    expected_hinge = motion.SUPPORT_ARTICULATION_FIT_WEIGHT * (
        0.55 - (motion._source_foot_ray_heading_tolerance_radians()
                - motion.SOURCE_FOOT_RAY_FIT_MARGIN_RADIANS))
    assert rows[4] == pytest.approx(expected_hinge, rel=1e-6)
    assert all(np.allclose(row['targetRay'], row['sourceRay'])
               and row['headingOffsetRadians'] == 0.
               for row in rebounded['sourceFootRayObservations'])
    evidence = motion._source_foot_ray_fit_evidence(points, rebounded)
    assert evidence['bySide']['right']['gaugeMode'] == 'raw_camera_ray'


def test_flat_sole_material_gauge_removes_ankle_height_bias_but_rejects_wrong_yaw():
    """Flat-sole gauge absorbs SMPL-vs-subject pitch drop without hiding yaw errors."""
    names = ['pelvis', 'right_ankle', 'right_foot']
    # Source pose has a floating heel (foot dropped -0.07 m below ankle) facing +X.
    frames = [{
        'sourceJoints': {
            'pelvis': [0., 0.5, 0.],
            'right_ankle': [0., 0.10, 0.],
            'right_foot': [0.115, 0.03, 0.],
        },
        'boneSides': {'right_ankle->right_foot': [0., 0., 1.]},
    } for _ in range(4)]
    # Oblique camera with strong vertical sensitivity (-0.5*Y).
    projection = np.array([[0.33, -0.03, -0.40], [0.07, -0.50, 0.10]])
    geometry = {'sides': {'right': {
        'ankleToFootJointLengthMeters': 0.135,
        'heelFromAnkleLocalMeters': [-0.037, 0.021, -0.057],
        'toeFromAnkleLocalMeters': [0.181, -0.010, 0.013],
    }}}
    # Observed 2-D ray corresponds to the steeper source ankle->foot drop.
    source_vec = projection @ np.array([0.115, -0.07, 0.])
    source_ray = source_vec / np.linalg.norm(source_vec)
    rays = [{'leftFrame': i, 'rightFrame': i, 'alpha': 0.,
             'sourceRay': source_ray, 'targetRay': source_ray} for i in range(4)]
    gauge = motion._source_material_gauge_bias(
        frames, names, rays, projection, geometry['sides'], 'right', 'right',
        flat_sole_normal=np.array([0., 1., 0.]))
    assert gauge is not None
    assert gauge['candidatePoseContributes'] is False
    # Verify calibrated ray matches a flat-sole candidate at source yaw (+X)
    # and rejects a flat-sole candidate turned +25 deg away in yaw.
    bias = gauge['biasRadians']
    calibrated_target = _rot2(bias) @ source_ray
    d = np.array([0.181, -0.010, 0.013]) - np.array([-0.037, 0.021, -0.057])
    alpha_flat = float(np.arctan2(-d[2], d[0]))
    tl = np.array([0.181, -0.010, 0.013])
    for yaw_deg, expect_pass in ((0.0, True), (25.0, False)):
        h_fwd = np.array([np.cos(np.deg2rad(yaw_deg)), 0., np.sin(np.deg2rad(yaw_deg))])
        h_lat = np.cross(h_fwd, np.array([0., 1., 0.]))
        b_fwd = np.cos(alpha_flat) * h_fwd + np.sin(alpha_flat) * np.array([0., 1., 0.])
        b_up = np.cross(h_lat, b_fwd)
        toe_rel = b_fwd * tl[0] + h_lat * tl[1] + b_up * tl[2]
        cand_2d = projection @ toe_rel
        cand_2d /= np.linalg.norm(cand_2d)
        err_deg = abs(float(np.degrees(np.arctan2(
            calibrated_target[0] * cand_2d[1] - calibrated_target[1] * cand_2d[0],
            float(np.dot(calibrated_target, cand_2d))))))
        assert (err_deg <= 15.0) is expect_pass


