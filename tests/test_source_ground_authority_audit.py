import numpy as np
import pytest

from scripts.audit_source_ground_authority import intersect_orthographic_plane


def test_ray_plane_roundtrip_and_measured_sensitivities_preserve_relocation():
    projection = np.array([[1., 0., 0.], [0., -.98, -.2]])
    offset = np.array([.3, .4])
    point = np.array([.2, -.8, .5])
    image = projection @ point + offset
    result = intersect_orthographic_plane(projection, offset, image, [0., 1., 0.], -.8)
    np.testing.assert_allclose(result["point"], point)
    delta = np.array([.03, -.04])
    moved = intersect_orthographic_plane(projection, offset, image + delta, [0., 1., 0.], -.8)
    np.testing.assert_allclose(moved["point"] - point, result["imageJacobian"] @ delta)
    assert np.linalg.norm(moved["point"] - point) > .1
    raised = intersect_orthographic_plane(projection, offset, image, [0., 1., 0.], -.79)
    np.testing.assert_allclose(raised["point"] - point, .01 * result["planeJacobian"])


def test_parallel_ray_has_no_unique_ground_intersection():
    with pytest.raises(ValueError, match="parallel"):
        intersect_orthographic_plane([[1., 0., 0.], [0., 1., 0.]],
                                     [0., 0.], [0., 0.], [0., 1., 0.], 0.)


def test_unreachable_initial_playback_is_not_ready_and_retains_typed_evidence():
    from exercise_motion_pkg.controlled_motion import _initial_native_height_playback_metrics
    from exercise_motion_pkg.contact_interpolation import ContactFootIKUnreachable

    error = ContactFootIKUnreachable(
        "left", np.array([0]), np.array([[0., 0., 0.]]),
        np.array([[0., 2., 0.]]), np.array([0.]), np.array([1.]), np.array([2.]))

    def unreachable():
        raise error

    report = {}
    _, metrics = _initial_native_height_playback_metrics(unreachable, report)
    assert metrics["sampleCount"] == 0
    assert metrics["available"] is False
    assert report["nativeHeightPlaybackInitializationFailure"] == error.evidence()
    assert "checks" not in report  # Initialization must not forge final validation.
    measured = (None, {"sampleCount": 10, "maximumErrorMeters": .02})
    assert _initial_native_height_playback_metrics(lambda: measured, {}) is measured
    with pytest.raises(ValueError, match="malformed"):
        _initial_native_height_playback_metrics(
            lambda: (_ for _ in ()).throw(ValueError("malformed")), {})
