import numpy as np
import pytest

from exercise_motion_pkg.coupled_foot_clearance import (
    CoupledSolveStopped,
    build_jacobian_sparsity,
    interpolate_pose,
    solve_coupled_foot_clearance,
)


def test_interpolation_includes_both_endpoints_and_preserves_frozen_values():
    source = np.zeros((9, 5))
    result = interpolate_pose(source, np.array([[1.0], [3.0], [5.0]]), [2], keys_per_knot=4)
    np.testing.assert_array_equal(result[:, 2], [1, 1.5, 2, 2.5, 3, 3.5, 4, 4.5, 5])
    np.testing.assert_array_equal(result[:, [0, 1, 3, 4]], 0)


def test_sparse_pattern_includes_sampled_neighbor_knots_excursion_and_regularizers():
    pattern = build_jacobian_sparsity(
        9, 2, keys_per_knot=4, floor_clocks=[0, 4, 8], ankle_rows=18,
        ray_clocks=[2.5], hinge_rows=18, excursion_keys=(0, 8),
    )
    assert pattern.shape == (3 + 18 + 1 + 18 + 1 + 6 + 2, 6)
    assert pattern.nnz > 0
    # First floor row includes the first two knot blocks.
    assert pattern[0, :4].toarray().all()
    # Final regularizer row touches the final three knot blocks.
    assert pattern[-1, -6:].toarray().all()


def test_two_stage_solver_uses_source_callback_and_returns_finite_candidate():
    source = np.zeros((9, 3))
    ray_clock = np.array([2.0, 6.0])

    def measure(coords, density):
        assert density == 4
        ankle = coords[:, 0]
        floor = {"free": np.repeat(ankle, 4)[: (len(ankle) - 1) * 4 + 1] - .01}
        ray = np.zeros(len(ray_clock))
        return floor, ray, ankle

    measure.ray_clocks = ray_clock
    measure.free_side = "free"

    def hinge(coords):
        return np.full(len(coords), .2)

    result = solve_coupled_foot_clearance(
        source, [0], measure, hinge, ankle_reference=np.zeros(9),
        free_ray_mask=np.array([True, False]),
    )
    assert result.stop_reason == "completed"
    assert result.coordinates.shape == source.shape
    assert np.isfinite(result.coordinates).all()
    assert result.stage_a.nfev <= 10
    assert result.stage_b.nfev <= 8
    assert np.max(result.coordinates[:, 0]) > 0


def test_missing_source_and_expired_deadline_fail_closed():
    with pytest.raises(ValueError):
        solve_coupled_foot_clearance(None, [0], lambda *_: None, lambda *_: None,
                                     ankle_reference=np.zeros(5), free_ray_mask=[True])
    now = iter([1.0, 1.0, 1.0])
    with pytest.raises(CoupledSolveStopped):
        solve_coupled_foot_clearance(
            np.zeros((5, 1)), [0], lambda *_: None, lambda *_: None,
            ankle_reference=np.zeros(5), free_ray_mask=[True], deadline=2.0,
            clock=lambda: next(now),
        )


def test_sparsity_contains_dependencies_for_perturbed_interior_knots():
    frames, step, knots, width = 17, 4, 5, 3
    clocks = np.array([1.25, 4.5, 8.75, 12.0, 15.5])
    pattern = build_jacobian_sparsity(
        frames, width, keys_per_knot=step,
        floor_clocks=clocks, ankle_rows=frames, ray_clocks=clocks,
    )
    # Probe actual interpolated-coordinate dependencies at four independent
    # knot perturbations, including an interior and the final interval.
    source = np.zeros((frames, knots * width))
    for knot_index in (1, 2, 3, 4):
        offsets = np.zeros((knots, knots * width))
        offsets[knot_index, knot_index * width + 1] = 1.
        pose = interpolate_pose(
            source, offsets, np.arange(knots * width), keys_per_knot=step)
        changed = np.flatnonzero(np.any(pose != source, axis=1))
        for frame in changed:
            row = len(clocks) + frame
            assert pattern[row, knot_index * width + 1]


def test_captured_post_root_fixture_coupled_owner_postchecks():
    """CPU replay of the retained real owner input; never loads saved output."""
    import hashlib
    import pickle
    from pathlib import Path
    from time import monotonic

    from exercise_motion_pkg import joint_plant_initialization as owner
    from exercise_motion_pkg.physical_validation import (
        angles, articulation_repair_margins, hinge_direction_events,
    )
    from exercise_motion_pkg.controlled_motion import (
        _material_foot_ray_observations, _sampling_payload,
    )
    from exercise_motion_pkg.native_foot_observations import (
        SourceFootMarkerSampler, foot_markers_from_pose, projected_foot_vectors,
    )
    from exercise_motion_pkg.rig_playback import sample_rig

    fixture = Path(".scratch/v2589-clearance-result/post_root.pkl")
    if not fixture.exists():
        pytest.skip("local captured owner fixture is unavailable")
    raw = fixture.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == (
        "01e4129b9bbf198bb2811b01b99610c0d4b77e1a56bc1a0e76bd10056982efc8"
    )
    capture = pickle.loads(raw)
    operands = capture["operands"]
    rig, source = operands["rig"], operands["encoded"].copy()
    result, report = owner._free_foot_playback_clearance(
        **operands,
        source_projection_constraint=capture["source_projection_constraint"],
        articulation_reference=capture["articulation_reference"],
        fps=capture["fps"], deadline=monotonic() + 60.,
    )
    assert report["coupledApplied"]
    np.testing.assert_array_equal(operands["encoded"], source)
    decoded = rig.decode(result)
    right = [i for i, name in enumerate(rig.names) if name.startswith("right_")]
    np.testing.assert_array_equal(decoded[:, right], rig.decode(source)[:, right])
    chain = [rig.names.index(f"left_{joint}") for joint in ("knee", "ankle", "foot")]
    frozen = np.ones(source.shape[1], dtype=bool)
    for index in chain:
        slot = rig.slots[index]
        frozen[slot:slot + 3] = False
    np.testing.assert_array_equal(result[:, frozen], source[:, frozen])
    clocks, floor = owner._native_playback_sole_clearance(
        rig, result, operands["native_foot_tracks"],
        operands["native_foot_geometry"], operands["foot_scale"],
        operands["floor_y"], operands["rest_pitch_radians"], False,
        subdivisions=32,
    )
    assert len(clocks) == 7681
    assert min(floor["left"]) >= -operands["limit"]
    assert not hinge_direction_events(
        decoded, rig.names, capture["articulation_reference"], fps=capture["fps"],
        direction_authority=rig.source_direction_authority)
    assert all(np.isfinite(value).all() and np.min(value) >= 0
               for value in articulation_repair_margins(
                   decoded, rig.names, capture["articulation_reference"]).values())
    ankle = angles(*(decoded[:, index] for index in chain))
    ref = angles(*(capture["articulation_reference"][:, index] for index in chain))
    assert np.rad2deg(np.percentile(np.abs(ankle - ref), 95)) <= 2.5
    assert np.ptp(ankle) / np.ptp(ref) >= .94
    geometry, tracks = operands["native_foot_geometry"], operands["native_foot_tracks"]
    payload = _sampling_payload(rig, source)
    payload.update(contactFootTracks=tracks,
                   _nativeFootGeometryForSampling=geometry,
                   _nativeFootScaleForSampling=operands["foot_scale"])
    observations = _material_foot_ray_observations(
        capture["source_projection_constraint"]["sourceFootRayObservations"])
    ray_clocks = SourceFootMarkerSampler(
        payload, observations, geometry, build_pattern=False).cursors
    sampled, axes = sample_rig(
        dict(payload, coordinates=result), np.r_[clocks, ray_clocks],
        return_side_axes=True)
    original, original_axes = sample_rig(payload, clocks, return_side_axes=True)
    n = len(clocks)
    np.testing.assert_allclose(sampled[:n, right], original[:, right],
                               rtol=0, atol=1e-10)
    np.testing.assert_allclose(axes["right"][:n], original_axes["right"],
                               rtol=0, atol=1e-10)
    markers = foot_markers_from_pose(
        sampled[n:], rig.names,
        {side: value[n:] for side, value in axes.items()},
        observations, geometry)
    vectors = projected_foot_vectors(
        markers, capture["source_projection_constraint"]["projection"])[:, 0]
    target = np.asarray([row["targetRay"] for row in observations])
    ray_error = np.abs(np.rad2deg(np.arctan2(
        target[:, 0] * vectors[:, 1] - target[:, 1] * vectors[:, 0],
        np.sum(target * vectors, axis=1))))
    free = np.asarray([row["motionSide"] == "left" for row in observations])
    assert np.percentile(ray_error[free], 95) <= 3.
    assert np.percentile(ray_error[~free], 95) <= 15.
