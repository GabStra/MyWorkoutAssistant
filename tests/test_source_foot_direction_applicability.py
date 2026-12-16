"""Focused regressions for heel-direction applicability and source calibration.

These tests protect the v1560 correction boundary: contact/height ownership is
not a direction obligation, explicit obligations fail closed when authority is
missing, unknown provenance stays unresolved, and the ray gauge is frozen from
solver-input source data rather than a candidate pose.
"""
from __future__ import annotations

import ast
import inspect
import textwrap

import numpy as np
import pytest

from exercise_motion_pkg import controlled_motion as motion


def _evidence():
    return {
        'available': False, 'passed': True,
        'authoritySampleCount': 0,
        'bySide': {
            'left': {'observationCount': 0, 'passed': True},
            'right': {'observationCount': 0, 'passed': True},
        },
    }


def test_heel_unobserved_toe_support_is_not_a_measured_heel_pass():
    constraint = {
        'available': True,
        'sourceFootPitchReferenceSourceByMotionSide': {
            'left': 'heel_unobserved', 'right': 'heel_unobserved'},
        'sourceFootHeelUnresolvedToeOnlyObservationCountByMotionSide': {
            'left': 4, 'right': 9},
        'sourceFootRayObservations': [
            {'motionSide': 'left', 'sourceSide': 'left'},
            {'motionSide': 'right', 'sourceSide': 'right'},
        ],
    }
    applicability = motion._source_foot_direction_applicability(
        constraint, direction_guard_required=False,
        expected_authority_samples_by_side={'left': 0, 'right': 0})
    assert applicability['status'] == 'not_applicable'
    assert applicability['applicable'] is False
    assert applicability['footContactOwnedIsNotAnObligation'] is True

    gated = motion._apply_source_foot_direction_gate(
        _evidence(), applicable=applicability)
    assert gated['gateApplicable'] is False
    assert gated['available'] is False
    assert gated['passed'] is True
    assert gated['measured'] is False
    assert gated['reason'] == (
        'heel_unobserved_toe_or_height_only_no_direction_obligation')


def test_explicit_heel_observation_without_samples_fails_closed():
    constraint = {
        'available': True,
        'sourceFootHeelImageObservations': [
            {'motionSide': 'left'}, {'motionSide': 'right'}],
    }
    applicability = motion._source_foot_direction_applicability(
        constraint, direction_guard_required=False,
        expected_authority_samples_by_side={'left': 0, 'right': 0})
    assert applicability['status'] == 'applicable'

    gated = motion._apply_source_foot_direction_gate(
        _evidence(), applicable=applicability)
    assert gated['gateApplicable'] is True
    assert gated['passed'] is False
    assert gated['measured'] is False
    assert gated['reason'] == 'source_foot_direction_authority_unavailable'
    assert set(gated['missingSides']) == {'left', 'right'}


def test_validated_support_orientation_guard_without_measured_direction_is_not_an_obligation():
    # A support owner can require the articulation guard while the source
    # affirmatively reports ``heel_unobserved`` and only camera rays. That
    # provenance does not observe a 3D heel direction: pitch is unobserved and
    # the camera ray keeps its own heading gate. The guard must not turn the
    # missing, unobservable 3D pitch sample into an obligation that would force
    # invented evidence or a guaranteed failure.
    applicability = motion._source_foot_direction_applicability(
        {'available': True,
         'sourceFootPitchReferenceSourceByMotionSide': {
             'left': 'heel_unobserved', 'right': 'heel_unobserved'},
         'sourceFootHeelUnresolvedToeOnlyObservationCountByMotionSide': {
             'left': 13, 'right': 39},
         'sourceFootRayObservations': [
             {'motionSide': 'left', 'sourceSide': 'left'},
             {'motionSide': 'right', 'sourceSide': 'right'}]},
        direction_guard_required=True,
        expected_authority_samples_by_side={'left': 0, 'right': 0})
    assert applicability['status'] == 'not_applicable'
    assert applicability['applicable'] is False
    for side in ('left', 'right'):
        assert applicability['bySide'][side]['obligations'] == []

    gated = motion._apply_source_foot_direction_gate(
        _evidence(), applicable=applicability)
    assert gated['gateApplicable'] is False
    assert gated['passed'] is True
    assert gated['measured'] is False
    assert gated['reason'] == (
        'heel_unobserved_toe_or_height_only_no_direction_obligation')


def test_validated_support_orientation_guard_still_owes_observed_direction():
    # A genuinely observed heel/image obligation is measurable; losing its
    # samples must still fail closed even when the guard is required.
    applicability = motion._source_foot_direction_applicability(
        {'available': True,
         'sourceFootHeelImageObservations': [
             {'motionSide': 'left'}, {'motionSide': 'right'}]},
        direction_guard_required=True,
        expected_authority_samples_by_side={'left': 0, 'right': 0})
    assert applicability['status'] == 'applicable'
    assert applicability['applicableSides'] == ['left', 'right']
    gated = motion._apply_source_foot_direction_gate(
        _evidence(), applicable=applicability)
    assert gated['passed'] is False
    assert gated['reason'] == 'source_foot_direction_authority_unavailable'


def test_guard_without_source_heading_provenance_owes_no_direction():
    # A pinned/full_sole contact can require the articulation guard while
    # carrying no heel-to-toe heading evidence at all (synthetic or height-only
    # support). Contact ownership is not a direction obligation, so this must
    # stay not_applicable instead of failing closed on an unmeasurable gate.
    applicability = motion._source_foot_direction_applicability(
        {'available': True}, direction_guard_required=True,
        expected_authority_samples_by_side={'left': 0, 'right': 0})
    assert applicability['status'] == 'not_applicable'
    assert applicability['applicable'] is False
    assert applicability['bySide']['left']['obligations'] == []
    assert applicability['bySide']['right']['obligations'] == []

    gated = motion._apply_source_foot_direction_gate(
        _evidence(), applicable=applicability)
    assert gated['gateApplicable'] is False
    assert gated['passed'] is True
    assert gated['measured'] is False


def test_unknown_provenance_is_unresolved_not_exempted():
    applicability = motion._source_foot_direction_applicability(
        {'available': True,
         'sourceFootRayObservations': [{'motionSide': 'left'}]},
        direction_guard_required=False)
    assert applicability['status'] == 'unresolved'
    gated = motion._apply_source_foot_direction_gate(
        _evidence(), applicable=applicability)
    assert gated['gateApplicable'] is True
    assert gated['passed'] is False
    assert gated['reason'] == 'source_foot_direction_applicability_unresolved'


@pytest.mark.parametrize('binding', [None, {'available': False}])
def test_unobservable_image_direction_does_not_require_clock_binding(binding):
    constraint = {
        'sourceFootRaySideMapping': {'left': 'left'},
        'sourceFootDirectionStateByMotionSide': {
            'left': 'image_observed_3d_unobservable'},
        'sourceFootPitchReferenceSourceByMotionSide': {'left': 'heel_unobserved'},
        'sourceFootRayObservations': [{'motionSide': 'left'}],
    }
    if binding is not None:
        constraint['sourceFootDirectionSourceBindingByMotionSide'] = {
            'left': binding}
    applicability = motion._source_foot_direction_applicability(
        constraint, direction_guard_required=False)
    assert applicability['status'] == 'not_applicable'
    gated = motion._apply_source_foot_direction_gate(
        _evidence(), applicable=applicability)
    assert gated['passed'] is True


def test_legacy_direction_classifier_without_source_mapping_is_unchanged():
    applicability = motion._source_foot_direction_applicability(
        {'sourceFootDirectionStateByMotionSide': {
            'left': 'image_observed_3d_unobservable'}},
        direction_guard_required=False)
    assert applicability['status'] == 'not_applicable'


def test_receipt_calibration_only_both_feet_has_no_direction_obligation():
    # Receipt-derived state: the verified selected-frame clock and full-sole
    # rows support image calibration, while absolute sole pitch is explicitly
    # unavailable and there are no heel trajectories, direction samples, or
    # direction contract. Calibration must not be relabeled as 3D authority.
    constraint = {
        'available': True,
        'sourceFootDirectionStateByMotionSide': {
            'left': 'calibration_only', 'right': 'calibration_only'},
        'sourceFootPitchReferenceSourceByMotionSide': {
            'left': 'relative_stance', 'right': 'relative_stance'},
        'sourceFootHeelCalibrationObservations': [
            {'motionSide': side, 'state': 'full_sole'} for side in ('left', 'right')],
        'sourceFootHeelImageObservations': [],
        'sourceFootHeelTrajectoryObservations': [],
        'sourceFootHeelTrajectoryEvents': [],
        'sourceFootRayObservations': [
            {'motionSide': side} for side in ('left', 'right')],
    }
    applicability = motion._source_foot_direction_applicability(
        constraint, direction_guard_required=True,
        expected_authority_samples_by_side={'left': 0, 'right': 0})
    assert applicability['status'] == 'not_applicable'
    assert applicability['applicable'] is False
    for side in ('left', 'right'):
        assert applicability['bySide'][side]['status'] == 'not_applicable'
        assert applicability['bySide'][side]['sourceDirectionState'] == 'calibration_only'
        assert applicability['bySide'][side]['obligations'] == []
    gated = motion._apply_source_foot_direction_gate(
        _evidence(), applicable=applicability)
    assert gated['passed'] is True
    assert gated['measured'] is False
    assert {
        side: detail['sourceDirectionState']
        for side, detail in gated['applicability']['bySide'].items()
    } == {'left': 'calibration_only', 'right': 'calibration_only'}


def test_unknown_source_direction_state_remains_unresolved():
    applicability = motion._source_foot_direction_applicability(
        {'available': True,
         'sourceFootDirectionStateByMotionSide': {
             'left': 'unknown', 'right': 'calibration_only'},
         'sourceFootPitchReferenceSourceByMotionSide': {
             'left': 'relative_stance', 'right': 'relative_stance'}},
        direction_guard_required=False,
        expected_authority_samples_by_side={'left': 0, 'right': 0})
    assert applicability['status'] == 'unresolved'
    assert applicability['bySide']['left']['status'] == 'unresolved'


def test_calibration_only_does_not_exempt_genuine_one_side_missing_direction():
    applicability = motion._source_foot_direction_applicability(
        {'available': True,
         'sourceFootDirectionStateByMotionSide': {
             'left': 'direction_owed', 'right': 'calibration_only'},
         'sourceFootHeelImageObservations': [{'motionSide': 'left'}],
         'sourceFootPitchReferenceSourceByMotionSide': {
             'left': 'relative_stance', 'right': 'relative_stance'}},
        direction_guard_required=True,
        expected_authority_samples_by_side={'left': 0, 'right': 0})
    assert applicability['status'] == 'applicable'
    assert applicability['applicableSides'] == ['left']
    gated = motion._apply_source_foot_direction_gate(
        _evidence(), applicable=applicability)
    assert gated['passed'] is False
    assert gated['reason'] == 'source_foot_direction_authority_unavailable'
    assert gated['missingSides'] == ['left']


def test_gauge_bias_is_a_constant_of_source_data_only():
    names = ['pelvis', 'right_ankle', 'right_foot']
    frames = [{
        'sourceJoints': {'right_ankle': [0., 0., 0.],
                         'right_foot': [0., 0., .1]},
        'boneSides': {'right_ankle->right_foot': [1., 0., 0.]},
    } for _ in range(4)]
    projection = np.array([[0., 0., 1.], [0., 1., 0.]])
    geometry = {'sides': {'right': {
        'ankleToFootJointLengthMeters': .1,
        'heelFromAnkleLocalMeters': [0., 0., 0.],
        'toeFromAnkleLocalMeters': [.15, 0., 0.]}}}
    ray = np.asarray([np.cos(np.deg2rad(-12.)), np.sin(np.deg2rad(-12.))])
    rays = [{'leftFrame': i, 'rightFrame': i, 'alpha': 0.,
             'targetRay': ray, 'sourceRay': ray} for i in range(4)]
    first = motion._source_material_gauge_bias(
        frames, names, rays, projection, geometry['sides'], 'right', 'right')
    second = motion._source_material_gauge_bias(
        frames, names, rays, projection, geometry['sides'], 'right', 'right')
    assert first == second
    assert first['biasDegrees'] == pytest.approx(12., abs=1e-9)
    assert first['frameSource'] == (
        'exact_solver_input_source_axes_and_source_pose_joints')
    assert first['candidatePoseContributes'] is False


def test_gauge_call_path_does_not_read_candidate_points():
    source = textwrap.dedent(inspect.getsource(
        motion._prepare_source_projection_fit_constraints))
    tree = ast.parse(source)
    calls = [node for node in ast.walk(tree)
             if isinstance(node, ast.Call)
             and isinstance(node.func, ast.Name)
             and node.func.id == '_source_material_gauge_bias']
    assert len(calls) == 1
    argument_names = {arg.id for arg in calls[0].args if isinstance(arg, ast.Name)}
    assert 'frames' in argument_names
    assert 'points' not in argument_names
    assert 'candidate' not in argument_names


def test_source_calibration_provenance_binds_authority_without_candidate():
    payload = {
        'sourcePoseCameraReference': {
            'sourcePose': {'frames': [{'sourceTimeSec': 0.}],
                           'sourceVideoSha256': 'video'},
            'camera': {'cameraRotation': [[1., 0., 0.], [0., 1., 0.],
                                          [0., 0., 1.]],
                       'cameraImageTransform': [1., 0., 0., 0., 1., 0.]},
            'sourceTimelineMapping': {'selectedSegmentSha256': 'seg',
                                      'parentSourceSha256': 'parent'},
        },
        'nativeFootGeometry': {'sides': {'left': {}, 'right': {}}},
    }
    frames = [{'boneSides': {'right_ankle->right_foot': [1., 0., 0.]}}]
    provenance = motion._source_calibration_provenance(
        payload, frames, np.eye(2), {'left': 'left', 'right': 'right'},
        {'right': {'biasDegrees': -3., 'sampleCount': 4,
                   'observationCount': 4, 'dispersionP95Degrees': 1.,
                   'basis': 'source_material_toe_vs_camera_ray_circular_median'}},
        np.asarray([0., .033]))
    assert provenance['status'] == 'source_authority_resolved'
    assert provenance['candidatePoseContributes'] is False
    assert provenance['sourcePoseSha256']
    assert provenance['sourceAxesSha256']
    assert provenance['nativeFootGeometrySha256']
    assert provenance['cameraRotationSha256']
    assert provenance['sourceTimeSha256']
    assert provenance['sideMapping'] == {'left': 'left', 'right': 'right'}
    assert provenance['materialGaugeBySide']['right']['biasDegrees'] == -3.
    serialized = repr(provenance)
    assert 'candidate' not in serialized.lower().replace(
        'candidateposecontributes', '')


def test_no_observed_stance_calibration_maps_to_image_observed_3d_unobservable():
    import numpy as np

    names = [
        'pelvis', 'left_shoulder', 'right_shoulder', 'left_hip', 'right_hip',
        'left_knee', 'right_knee', 'left_ankle', 'left_foot',
        'right_ankle', 'right_foot',
    ]
    base_joints = {
        'pelvis': [0., .95, 0.],
        'left_shoulder': [-.2, 1.4, 0.],
        'right_shoulder': [.2, 1.4, 0.],
        'left_hip': [-.15, 0.95, 0.],
        'right_hip': [.15, 0.95, 0.],
        'left_knee': [-.18, 0.5, 0.05],
        'right_knee': [.18, 0.5, 0.05],
        'left_ankle': [-.2, .05, 0.],
        'left_foot': [-.2, 0., .15],
        'right_ankle': [.2, .05, 0.],
        'right_foot': [.2, 0., .15],
    }
    count = 6
    pts = np.asarray([
        [np.asarray(base_joints[n]) + np.array([i * 0.002, 0., 0.]) for n in names]
        for i in range(count)
    ], dtype=float)
    frames = [
        {
            'timeSec': float(i) * 0.03,
            'sourceTimeSec': float(i) * 0.03,
            'sourceJoints': {n: pts[i, j].tolist() for j, n in enumerate(names)},
            'cameraPlacementReferenceJoints': {n: pts[i, j].tolist() for j, n in enumerate(names)},
            'boneSides': {
                'left_ankle->left_foot': [1., 0., 0.],
                'right_ankle->right_foot': [1., 0., 0.],
            },
        }
        for i in range(count)
    ]
    pinned = np.zeros((count, len(names)), dtype=bool)
    ray_rows = [
        {
            'sourceTimeSec': float(i) * 0.03,
            'ankleToToeImageRay': [0., 0.05],
            'toeImagePoint': [0.5, 0.9],
            'confidence': 0.95,
            'state': 'unknown',
        }
        for i in range(count)
    ]
    heel_rows = [
        {
            'sourceTimeSec': float(i) * 0.03,
            'heelImagePoint': [0.5, 0.85],
            'toeImagePoint': [0.5, 0.9],
            'heelConfidence': 0.95,
            'toeConfidence': 0.95,
            'state': 'unknown',
            'sourceFeature': 'anatomical_heel_to_toe',
        }
        for i in range(count)
    ]
    seg_sha = 'a' * 64
    identity = {
        'selectedSegmentSha256': seg_sha,
        'parentSourceSha256': seg_sha,
        'selectedFrameClockReceiptSha256': 'c' * 64,
        'sourcePosePayloadSha256': 'd' * 64,
    }
    mapping = {
        **identity,
        'schemaVersion': 1,
        'verified': True,
        'mappingKind': 'selected_segment_to_parent_source',
        'selectedStartSeconds': 0.0,
        'selectedOutputFps': 1.0 / 0.03,
        'parentSourceFps': 1.0 / 0.03,
        'selectedFrameCount': count,
        'selectedFrameLineage': [
            {
                'selectedFrameIndex': i,
                'parentSourceFrameIndex': i,
                'selectedFrameTimeSec': float(i) * 0.03,
                'parentSourceTimeSec': float(i) * 0.03,
            }
            for i in range(count)
        ],
    }
    source_pose = {
        'coordinateSpace': 'normalized_image_xy',
        'imageWidth': 1000,
        'imageHeight': 1000,
        'sourceTimeOriginSec': 0.0,
        'sourceVideoSha256': seg_sha,
        '_sourceTimelineMappingApplied': identity,
        'frames': [
            {
                'sourceTimeSec': float(i) * 0.03,
                'joints': {n: [float(pts[i, j, 0] + .5), float(pts[i, j, 1] + .5)]
                           for j, n in enumerate(names)},
                'jointConfidence': {n: 1.0 for n in names},
            }
            for i in range(count)
        ],
    }
    base_payload = {
        'jointNames': names,
        'fps': 30.0,
        'frames': frames,
        'sourcePoseCameraReference': {
            'sourcePose': source_pose,
            'coordinateReference': {
                'frames': [
                    {
                        'timeSec': float(i) * 0.03,
                        'sourceTimeSec': float(i) * 0.03,
                        'joints': {n: pts[i, j].tolist() for j, n in enumerate(names)},
                    }
                    for i in range(count)
                ],
            },
            'camera': {
                'cameraRotation': np.eye(3).tolist(),
                'cameraImageTransform': [1., 0., 0., 0., .5, .5],
                'bilateralAssignment': 'identity',
            },
            'sourceTimelineMapping': mapping,
        },
        'nativeFootGeometry': {
            'version': 1,
            'source': 'named_smpl_rest_heel_and_toe_vertices',
            'modelSha256': '98e65c74ad9b998783132f00880d1025a8d64b158e040e6ef13a557e5098bc42',
            'sides': {
                side: {
                    'ankleToFootJointLengthMeters': 0.135,
                    'heelFromAnkleLocalMeters': [-0.037, -0.02 if side == 'left' else 0.02, -0.057],
                    'toeFromAnkleLocalMeters': [0.181, 0.01 if side == 'left' else -0.01, 0.013],
                    'footProfile': {
                        'version': 4,
                        'widthMeters': 0.108,
                        'widthMethod': 'model_region_lateral_extent_v1',
                        'confidence': 'model-derived',
                    },
                }
                for side in ('left', 'right')
            },
        },
        'sourceFootSupportEvidence': {
            'sourceVideoSha256': seg_sha,
            'footPatchEvidence': {
                'available': True,
                'sourceVideoSha256': seg_sha,
                'groundPitchAuthority': {
                    'available': False,
                    'reason': 'absolute_sole_reference_unavailable',
                },
                'feet': {
                    'left': {
                        'reason': 'no_observed_stance_calibration',
                        'rayObservations': list(ray_rows),
                        'heelImageObservations': [dict(r) for r in heel_rows],
                    },
                    'right': {
                        'reason': 'independent_foot_identity_unverified',
                        'rayObservations': list(ray_rows),
                        'heelImageObservations': [dict(r) for r in heel_rows],
                    },
                },
            },
        },
    }
    constraint = motion._prepare_source_projection_fit_constraints(
        base_payload, frames, names, pts, pinned, 1.0)
    assert constraint['available'] is True
    assert constraint['sourceFootPitchReferenceSourceBySide'] == {
        'left': 'no_observed_stance_calibration',
        'right': 'unknown',
    }
    assert constraint['sourceFootDirectionStateByMotionSide'] == {
        'left': 'image_observed_3d_unobservable',
        'right': 'unknown',
    }
    applicability = motion._source_foot_direction_applicability(
        constraint, direction_guard_required=True)
    assert applicability['bySide']['left']['status'] == 'not_applicable'
    assert applicability['bySide']['right']['status'] == 'unresolved'
    assert applicability['status'] == 'unresolved'


def test_non_foot_support_unobserved_exempts_only_without_expected_direction_samples():
    constraint = {
        'available': True,
        'sourceFootRaySideMapping': {'left': 'left', 'right': 'right'},
        'sourceFootDirectionStateByMotionSide': {
            'left': 'image_observed_3d_unobservable',
            'right': 'non_foot_support_unobserved',
        },
        'sourceFootPitchReferenceSourceByMotionSide': {
            'left': 'heel_unobserved',
            'right': 'unknown',
        },
        'sourceFootDirectionSourceBindingByMotionSide': {
            'left': {'available': True},
            'right': {'available': True},
        },
        'sourceFootRayObservations': [{'motionSide': 'left'}],
    }
    applicability = motion._source_foot_direction_applicability(
        constraint, direction_guard_required=True,
        expected_authority_samples_by_side={'left': 0, 'right': 0},
    )
    assert applicability['status'] == 'not_applicable'
    assert applicability['applicable'] is False
    assert applicability['bySide']['right']['status'] == 'not_applicable'
    assert applicability['bySide']['right']['reason'] == 'non_foot_support_no_foot_direction_obligation'
    gated = motion._apply_source_foot_direction_gate(_evidence(), applicable=applicability)
    assert gated['passed'] is True
    assert gated['gateApplicable'] is False

    # Fail closed if expected direction authority samples exist despite non-foot classification.
    owed = motion._source_foot_direction_applicability(
        constraint, direction_guard_required=True,
        expected_authority_samples_by_side={'left': 0, 'right': 3},
    )
    assert owed['status'] == 'applicable'
    assert owed['bySide']['right']['status'] == 'applicable'
    assert 'expected_direction_authority_samples' in owed['bySide']['right']['obligations']
