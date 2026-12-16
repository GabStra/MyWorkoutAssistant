"""Focused regressions for fail-closed fit progress on numeric failed gates."""
from __future__ import annotations

from copy import deepcopy

import numpy as np
import pytest

from exercise_motion_pkg import controlled_motion as motion
from exercise_motion_pkg.rig_playback import (
    PLAYBACK_CONTACT_LIMIT_METERS,
    PLAYBACK_FLOOR_LIMIT_METERS,
)


def test_restoration_sampling_uses_validation_binding_and_fails_closed(monkeypatch):
    coordinates = np.zeros((2, 3))
    sampling = {'coordinates': coordinates.copy(), 'contactFootTracks': {'version': 2}}
    refreshed = {'version': 2, 'candidate': 'refreshed'}
    monkeypatch.setattr(motion, 'establish_native_playback_contact_binding',
                        lambda *args, **kwargs: (refreshed, refreshed, None))
    bound = motion.rebound_native_playback_sampling_rig(
        sampling, object(), coordinates, {}, immutable=False)
    assert bound['contactFootTracks'] is refreshed
    assert sampling['contactFootTracks'] != refreshed
    with pytest.raises(ValueError, match='coordinates differ'):
        motion.rebound_native_playback_sampling_rig(
            sampling, object(), coordinates + 1., {}, immutable=False)
    monkeypatch.setattr(motion, 'establish_native_playback_contact_binding',
                        lambda *args, **kwargs: (None, None, 'refresh failed'))
    with pytest.raises(ValueError, match='refresh failed'):
        motion.rebound_native_playback_sampling_rig(
            sampling, object(), coordinates, {}, immutable=False)


def _passing_playback(**overrides):
    playback = {
        'passed': True,
        'velocityContinuous': True,
        'physicalReasons': [],
        'physicalEvents': [],
        'maximumSamplePoseMismatchMeters': 0.,
        'maximumContactErrorMeters': PLAYBACK_CONTACT_LIMIT_METERS * .5,
        'maximumStoredFrameContactErrorMeters': PLAYBACK_CONTACT_LIMIT_METERS * .5,
        'maximumHeelContactErrorMeters': PLAYBACK_CONTACT_LIMIT_METERS * .5,
        'maximumHeightOnlyContactErrorMeters': PLAYBACK_FLOOR_LIMIT_METERS * .5,
        'maximumStoredFrameHeightOnlyContactErrorMeters': (
            PLAYBACK_FLOOR_LIMIT_METERS * .5),
        'maximumFloorPenetrationMeters': PLAYBACK_FLOOR_LIMIT_METERS * .5,
        'equipment': {'passed': True},
        'bodySupport': {'passed': True},
        'supportContactReadiness': {'passed': True},
        'shoeOrientation': {'passed': True},
        'materialShoes': {
            'passed': True,
            'maximumSurfacePenetrationMeters': PLAYBACK_FLOOR_LIMIT_METERS * .5,
            'maximumFullSoleContactErrorMeters': PLAYBACK_CONTACT_LIMIT_METERS * .5,
        },
        'canonicalShoeCalibration': {'passed': True},
        'canonicalMaterialShoes': {
            'passed': True,
            'toleranceMeters': .003,
            'maximumReflectedVertexErrorMeters': .001,
        },
        'supportAlignment': {'passed': True},
        'mirroredArms': {'passed': True},
    }
    playback.update(overrides)
    return playback


def test_inferred_support_progress_preserves_passing_material_rows():
    def report(clearance, distance):
        frames = [
            {'frameIndex': 0, 'active': True, 'minimumSignedDistance': .001,
             'minimumTorsoClearance': .001, 'contactWithinFiniteFootprint': True,
             'clearancePassed': True},
            {'frameIndex': 1, 'active': True, 'minimumSignedDistance': distance,
             'minimumTorsoClearance': clearance, 'contactWithinFiniteFootprint': False,
             'clearancePassed': False},
        ]
        return {'applied': False, 'checks': {'inferredBodySupportGeometry': False},
                'inferredBodySupportGeometry': {'passed': False, 'surfaces': [{
                    'surfaceId': 'bench', 'nativeTorsoSurface': {'frames': frames}}]}}

    before = report(-.01, -.01)
    improved = report(-.006, -.006)
    progress = motion.fit_report_acceptance_progress(before, improved)
    assert progress['improved'] is True
    assert progress['violationMetricsAfter']['inferredBodySupportGeometry']['nativeClearanceExcess'] == pytest.approx(2.)

    regressed = deepcopy(improved)
    regressed['inferredBodySupportGeometry']['surfaces'][0]['nativeTorsoSurface']['frames'][0]['clearancePassed'] = False
    assert not motion.fit_report_preserves_passed_checks(before, regressed)
    hidden = deepcopy(improved)
    hidden['inferredBodySupportGeometry']['surfaces'][0]['nativeTorsoSurface']['frames'][0]['active'] = False
    assert not motion.fit_report_preserves_passed_checks(before, hidden)
    missing = deepcopy(improved)
    missing['inferredBodySupportGeometry']['surfaces'][0]['nativeTorsoSurface']['frames'].pop()
    assert not motion.fit_report_preserves_passed_checks(before, missing)


def _failed_jerk_playback_report(jerk_ratio=1.05, toe_ratio=1.1):
    limit = 2.1e-4
    toe_tolerance = 5e-4
    return {
        'applied': False,
        'checks': {
            'jerk': False,
            'playback': False,
            'sourceKneeEnvelope': True,
        },
        'jerkAfter': limit * jerk_ratio,
        'jerkFailureEvidence': {
            'acceptanceLimitRms': limit,
            'globalOutputRms': limit * jerk_ratio,
        },
        'playback': _passing_playback(
            passed=False,
            canonicalExecutionPolicy={
                'required': True,
                'passed': False,
                'posePolicy': {'required': False, 'passed': True},
                'stationaryBilateralStance': {
                    'required': True,
                    'passed': False,
                    'fitContactMaskAvailable': True,
                    'bothToePivotsPinnedByFitPolicy': True,
                    'compatibility': {'passed': True},
                    'toePivots': {
                        'left': {
                            'toleranceMeters': toe_tolerance,
                            'maximumDriftMeters': toe_tolerance * .9,
                            'maximumToeFloorErrorMeters': (
                                toe_tolerance * toe_ratio),
                        },
                        'right': {
                            'toleranceMeters': toe_tolerance,
                            'maximumDriftMeters': toe_tolerance * .8,
                            'maximumToeFloorErrorMeters': toe_tolerance * .7,
                        },
                    },
                },
            },
        ),
    }


def test_source_support_near_miss_contract_is_preserved():
    previous = {
        'applied': False,
        'checks': {
            'sourceSupportTrajectory': False,
            'contacts': True,
            'playback': True,
        },
        'sourceSupportTrajectory': {
            'relativePathRmsBodyRatio': .123,
            'maximumRmsBodyRatio': .12,
            'minimumRelevantTravelRetentionRatio': .9,
            'minimumTravelRetentionRatio': .8,
        },
        'playback': {'passed': True},
    }
    improved = deepcopy(previous)
    improved['sourceSupportTrajectory']['relativePathRmsBodyRatio'] = .1201

    progress = motion.fit_report_acceptance_progress(previous, improved)
    assert progress['improved'] is True
    assert progress['reason'] == 'normalized_failed_gate_violation_reduced'
    assert progress['improvedChecks'] == ['sourceSupportTrajectory']
    assert progress['violationMetricsBefore']['sourceSupportTrajectory'] == {
        'relativePathRmsBodyRatio': .123 / .12 - 1.,
        'minimumTravelRetentionRatio': 0.,
    }
    assert not motion.fit_report_improves_acceptance(previous, previous)


def _failed_source_foot_heading_report(right_heading_degrees):
    tolerance = 15.
    return {
        'applied': False,
        'checks': {
            'sourceFootContactArticulation': False,
            'sourceKneeEnvelope': True,
        },
        'sourceFootContactArticulation': {
            'available': True,
            'cameraHeading': {
                'gateApplied': True,
                'headingToleranceDegrees': tolerance,
                'absoluteAngularResidualP95Degrees': right_heading_degrees,
                'bySide': {
                    'left': {
                        'available': True,
                        'observationCount': 6,
                        'degenerateObservationCount': 0,
                        'absoluteAngularResidualP95Degrees': 12.,
                    },
                    'right': {
                        'available': True,
                        'observationCount': 6,
                        'degenerateObservationCount': 0,
                        'absoluteAngularResidualP95Degrees': right_heading_degrees,
                    },
                },
            },
            'nativeHeelPhase': {'available': False, 'passed': True},
            'sourceFootDirection': {'available': False, 'passed': True},
            'materialHeelTrajectory': {'available': False, 'passed': True},
        },
    }


def test_source_foot_heading_progress_advances_but_passed_gate_regression_fails():
    before = _failed_source_foot_heading_report(35.)
    after = _failed_source_foot_heading_report(20.)

    progress = motion.fit_report_acceptance_progress(before, after)
    assert progress['improved'] is True
    assert progress['reason'] == 'normalized_failed_gate_violation_reduced'
    assert progress['improvedChecks'] == ['sourceFootContactArticulation']
    assert progress['violationMetricsAfter']['sourceFootContactArticulation'][
        'cameraHeadingP95_right'] < progress['violationMetricsBefore'][
            'sourceFootContactArticulation']['cameraHeadingP95_right']

    regressed = deepcopy(after)
    regressed['checks']['sourceKneeEnvelope'] = False
    rejected = motion.fit_report_acceptance_progress(before, regressed)
    assert rejected['improved'] is False
    assert rejected['reason'] == 'previously_passed_gate_regressed'


def test_source_foot_progress_fails_closed_for_unmeasured_failed_subgate():
    before = _failed_source_foot_heading_report(35.)
    after = _failed_source_foot_heading_report(20.)
    after['sourceFootContactArticulation']['sourceFootDirection'] = {
        'available': False,
        'passed': False,
    }

    progress = motion.fit_report_acceptance_progress(before, after)
    assert progress['improved'] is False
    assert progress['reason'] == 'unmeasured_failed_gate_preservation'
    assert 'sourceFootContactArticulation' not in progress['violationMetricsAfter']


def test_jerk_and_playback_progress_uses_producer_stored_limits():
    before = _failed_jerk_playback_report(jerk_ratio=1.12, toe_ratio=1.2)
    after = _failed_jerk_playback_report(jerk_ratio=1.05, toe_ratio=1.1)
    assert set(motion.failed_check_names(after['checks'])) == {
        'jerk', 'playback'}

    metrics = motion.fit_report_check_violation_metrics(after)
    assert metrics['jerk']['jerkAfterRms'] == pytest.approx(1.05 - 1.)
    assert metrics['playback'][
        'canonicalStanceLeftMaximumToeFloorErrorMeters'] == pytest.approx(
            after['playback']['canonicalExecutionPolicy'][
                'stationaryBilateralStance']['toePivots']['left'][
                    'maximumToeFloorErrorMeters'] / 5e-4 - 1.)

    progress = motion.fit_report_acceptance_progress(before, after)
    assert progress['improved'] is True
    assert progress['reason'] == 'normalized_failed_gate_violation_reduced'
    assert progress['improvedChecks'] == ['jerk', 'playback']
    assert after['applied'] is False


@pytest.mark.parametrize('mutation', ['nested_passed', 'unknown_continuous',
                                      'physical_events'])
def test_hidden_playback_subfailure_blocks_numeric_progress(mutation):
    before = _failed_jerk_playback_report(jerk_ratio=1.12, toe_ratio=1.2)
    after = _failed_jerk_playback_report(jerk_ratio=1.05, toe_ratio=1.1)
    assert motion.fit_report_acceptance_progress(before, after)['improved']

    hidden = deepcopy(after)
    if mutation == 'nested_passed':
        hidden['playback']['newNestedGate'] = {'passed': False}
    elif mutation == 'unknown_continuous':
        hidden['playback']['newVelocityContinuous'] = False
    else:
        hidden['playback']['physicalEvents'] = [{'reason': 'new_contact_event'}]

    progress = motion.fit_report_acceptance_progress(before, hidden)
    assert progress['improved'] is False
    expected_reasons = {'unmeasured_failed_gate_preservation'}
    if mutation == 'physical_events':
        # A previously-empty physical event list is itself a passed subcheck.
        expected_reasons.add('previously_passed_gate_regressed')
    assert progress['reason'] in expected_reasons
    assert 'playback' not in progress['violationMetricsAfter']


def test_cleared_gate_does_not_hide_unmeasured_remaining_playback_failure():
    before = _failed_jerk_playback_report(jerk_ratio=1.12, toe_ratio=1.2)
    after = deepcopy(before)
    after['checks']['jerk'] = True
    after['playback']['newNestedGate'] = {'passed': False}
    progress = motion.fit_report_acceptance_progress(before, after)
    assert progress['improved'] is False
    assert progress['reason'] == 'unmeasured_failed_gate_preservation'
    assert progress['improvedChecks'] == []


def test_cleared_gate_progress_preserves_measured_remaining_gate():
    before = _failed_jerk_playback_report(jerk_ratio=1.12, toe_ratio=1.2)
    after = deepcopy(before)
    after['checks']['jerk'] = True
    progress = motion.fit_report_acceptance_progress(before, after)
    assert progress['improved'] is True
    assert progress['reason'] == 'failed_gate_cleared'
    assert progress['improvedChecks'] == ['jerk']


def test_unmeasured_simultaneous_failure_does_not_advance_progress():
    before = _failed_jerk_playback_report(jerk_ratio=1.12, toe_ratio=1.2)
    after = _failed_jerk_playback_report(jerk_ratio=1.05, toe_ratio=1.1)
    execution = after['playback']['canonicalExecutionPolicy']
    execution['reason'] = 'unrepresented_boolean_gate'

    progress = motion.fit_report_acceptance_progress(before, after)
    assert progress['improved'] is False
    assert progress['reason'] == 'unmeasured_failed_gate_preservation'
    assert 'playback' not in progress['violationMetricsAfter']


def test_passing_gate_regression_stays_rejected():
    previous = _failed_jerk_playback_report()
    regressed = deepcopy(previous)
    regressed['checks']['sourceKneeEnvelope'] = False
    regressed['jerkAfter'] *= .9
    regressed['jerkFailureEvidence']['globalOutputRms'] = regressed['jerkAfter']

    progress = motion.fit_report_acceptance_progress(previous, regressed)
    assert progress['improved'] is False
    assert progress['reason'] == 'previously_passed_gate_regressed'

    passing = copy_with_all_checks_passing(previous)
    passing['checks']['sourceKneeEnvelope'] = False
    progress = motion.fit_report_acceptance_progress(previous, passing)
    assert progress['improved'] is False
    assert progress['reason'] == 'previously_passed_gate_regressed'


def copy_with_all_checks_passing(report):
    candidate = deepcopy(report)
    candidate['checks'] = {name: True for name in candidate['checks']}
    candidate['applied'] = False
    candidate['playback']['passed'] = True
    candidate['playback']['canonicalExecutionPolicy']['passed'] = True
    candidate['playback']['canonicalExecutionPolicy'][
        'stationaryBilateralStance']['passed'] = True
    return candidate

def test_height_only_violation_metrics_report_true_meters_and_explicit_ratio():
    """The Meters-named key must carry the real displacement, never the ratio.

    ``PLAYBACK_FLOOR_LIMIT_METERS``=2 mm; a 13.43 mm residual is exactly the
    ``5.7144`` over-limit ratio seen on the rejected v1547 candidate. The
    report must expose the 13.43 mm metres value and keep the dimensionless
    ratio under an explicit ``OverLimitRatio`` sibling so a normalized progress
    number can never again be read as a 5.7 m displacement.
    """
    limit = PLAYBACK_FLOOR_LIMIT_METERS
    meter_value = limit * 6.714399478124966
    playback_value = limit * 5.385343853641201
    report = {
        'checks': {'heightOnlyContacts': False},
        'maximumHeightOnlyContactErrorMeters': meter_value,
        'maximumPlaybackHeightOnlyContactErrorMeters': playback_value,
    }

    metrics = motion.fit_report_check_violation_metrics(report)['heightOnlyContacts']

    assert metrics['maximumHeightOnlyContactErrorMeters'] == pytest.approx(meter_value)
    assert metrics['maximumPlaybackHeightOnlyContactErrorMeters'] == pytest.approx(
        playback_value)
    assert metrics['maximumHeightOnlyContactErrorOverLimitRatio'] == pytest.approx(
        6.714399478124966 - 1.)
    assert metrics['maximumPlaybackHeightOnlyContactErrorOverLimitRatio'] == pytest.approx(
        5.385343853641201 - 1.)

    # Progress still advances when the ratio decreases (monotonic in metres).
    better = deepcopy(report)
    better['maximumHeightOnlyContactErrorMeters'] = meter_value * .9
    better['maximumPlaybackHeightOnlyContactErrorMeters'] = playback_value * .9
    progress = motion.fit_report_acceptance_progress(report, better)
    assert progress['improved'] is True
    assert progress['reason'] == 'normalized_failed_gate_violation_reduced'
    assert progress['improvedChecks'] == ['heightOnlyContacts']


def _knee_report(left, right, *, failed=('sourceKneeEnvelope',)):
    envelope = {
        'available': True, 'passed': False,
        'maximumPreventedExcessLimitDegrees': 5.0,
        'sourceEnvelopes': {
            'left_knee': {'maximumPreventedExcessDegrees': left},
            'right_knee': {'maximumPreventedExcessDegrees': right}},
    }
    checks = {'contacts': True, 'sourceKneeEnvelope': False}
    checks.update({name: False for name in failed})
    return {'applied': False, 'checks': checks, 'sourceKneeEnvelope': envelope,
            'playback': {'passed': True}}


def test_source_knee_envelope_progress_is_measured_and_fails_closed():
    before = _knee_report(7.5, 6.0)
    assert motion.fit_report_check_violation_metrics(before)['sourceKneeEnvelope'] == {
        'left_knee': pytest.approx(0.5), 'right_knee': pytest.approx(0.2)}
    better = motion.fit_report_acceptance_progress(before, _knee_report(6.0, 6.0))
    assert better['improved'] and better['reason'] == 'normalized_failed_gate_violation_reduced'
    worse = motion.fit_report_acceptance_progress(before, _knee_report(7.5, 6.5))
    assert not worse['improved'] and worse['reason'] == 'failed_gate_violation_regressed'
    same = motion.fit_report_acceptance_progress(before, deepcopy(before))
    assert not same['improved'] and same['reason'] == 'no_measured_acceptance_progress'


def test_restoration_owner_runs_first_only_for_gates_it_owns_and_solver_cannot_measure():
    assert motion.restoration_owner_precedes_solver_continuation(_knee_report(5.4, 1.0))
    # A measured or solver-owned gate keeps the solver block first.
    assert not motion.restoration_owner_precedes_solver_continuation(
        _knee_report(5.4, 1.0, failed=('jerk',)))
    assert not motion.restoration_owner_precedes_solver_continuation(
        _knee_report(5.4, 1.0, failed=('playback',)))
    applied = _knee_report(5.4, 1.0)
    applied['applied'] = True
    assert not motion.restoration_owner_precedes_solver_continuation(applied)
