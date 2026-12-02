"""Regression and opt-in retained-objective audit; never run a full fit."""
import copy
import inspect
import json
import os
from pathlib import Path
from time import perf_counter

import numpy as np
import pytest
from scipy.optimize import least_squares
from scipy.optimize import _numdiff
from scipy.sparse import vstack

from exercise_motion_pkg import controlled_motion as motion


def _full_color_reference(monkeypatch, constraint, rig, coordinates):
    """Keep the former global-hinge coloring with the same probe assembler."""
    pattern = motion._source_physical_foot_layout(
        constraint, rig, coordinates)['pattern']
    original = _numdiff.group_columns

    def global_colors(matrix, *args, **kwargs):
        return original(pattern if matrix.shape == pattern.shape else matrix,
                        *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(_numdiff, 'group_columns', global_colors)
        return motion._source_physical_foot_jacobian(constraint, rig, coordinates)


@pytest.mark.parametrize("heading", [
    0.,
    motion._source_foot_ray_heading_tolerance_radians()
    - motion.SOURCE_FOOT_RAY_FIT_MARGIN_RADIANS,
    .7,
])
def test_percentile_probe_reconstruction_preserves_ties_and_activation(monkeypatch, heading):
    from test_native_foot_observations import fixture
    data, geometry, _ = fixture()
    q = np.tile(data['coordinates'][:1], (12, 1))
    data['materialFrames']['referenceCoordinates'] = q.copy()
    for key in data['materialFrames']['referenceBoneSides']:
        data['materialFrames']['referenceBoneSides'][key] *= 3
        data['materialFrames']['referenceBoneSides'][key] = (
            data['materialFrames']['referenceBoneSides'][key][:len(q)])
    rig = motion.FixedRig.__new__(motion.FixedRig)
    rig.names, rig.parents, rig.order = data['jointNames'], data['parents'], data['order']
    rig.offsets = np.asarray(data['offsets'])
    rig.active = list(range(len(rig.names)))
    rig.slots = {j: 3 + 3*j for j in rig.active}
    rig.width, rig.root = q.shape[1], 0
    rig.initial, rig.material_frames = q.copy(), data['materialFrames']
    rig.native_foot_geometry_for_sampling = geometry
    rig.native_foot_scale_for_sampling = .2
    projection = np.array([[.6, .1, -.2], [0., -.7, .05]])
    rays = [
        dict(leftFrame=i, rightFrame=(i+1) % len(q), alpha=.3,
             motionSide=side, sourceSide=side, sourceTime=float(i),
             ankleJointIndex=rig.names.index(side+'_ankle'),
             footJointIndex=rig.names.index(side+'_foot'),
             targetRay=np.array([1., 0.]), sourceRay=np.array([1., 0.]),
             confidenceWeight=.9)
        for side in ('left', 'right') for i in range(len(q))
    ]
    constraint = dict(available=True, projection=projection, offset=np.zeros(2),
                      normalization=1., weight=2., observations=[],
                      sourceFootRayObservations=rays, nativeMarkerGeometry=geometry,
                      _nativeFootObservationWrap=True)
    bound = motion._source_foot_pose_constraint(
        constraint, sampling_rig={**motion._sampling_payload(rig, q),
                                 '_observationWrap': True})
    vectors = motion._source_physical_foot_vectors(bound, rays)[:, 0]
    rotation = np.array([[np.cos(heading), -np.sin(heading)],
                         [np.sin(heading), np.cos(heading)]])
    for row, vector in zip(rays, vectors):
        row['targetRay'] = rotation @ vector / np.linalg.norm(vector)
        row['sourceRay'] = row['targetRay'].copy()
    vector_owner = motion._source_physical_foot_vectors
    probe_calls = []
    def counted_vectors(*args, **kwargs):
        probe_calls.append(1)
        return vector_owner(*args, **kwargs)
    monkeypatch.setattr(motion, '_source_physical_foot_vectors', counted_vectors)
    fast = motion._source_physical_foot_jacobian(constraint, rig, q)
    fast_calls = len(probe_calls)
    probe_calls.clear()
    reference = _full_color_reference(monkeypatch, constraint, rig, q)
    assert fast_calls < len(probe_calls)
    np.testing.assert_allclose(fast.toarray(), reference.toarray(), atol=1e-8, rtol=1e-7)
    # Compare complete rows, including zeros, to independent single-column
    # residual probes at tied percentiles and an inactive/active hinge.
    def residual(values):
        values = values.reshape(q.shape)
        return motion._source_projection_fit_rows(
            rig.decode(values), constraint,
            native_sampling_rig={**motion._sampling_payload(rig, values),
                                 '_observationWrap': True})
    for frame in (0, 5, 11):
        column = frame * rig.width + rig.slots[rig.names.index('right_foot')]
        plus, minus = q.ravel().copy(), q.ravel().copy()
        plus[column] += 1e-6
        minus[column] -= 1e-6
        direct = (residual(plus)-residual(minus)) / 2e-6
        np.testing.assert_allclose(fast[:, column].toarray().ravel(), direct,
                                   atol=1e-8, rtol=1e-7)


def test_retained_lunge_objective_jacobian_audit(monkeypatch):
    path = os.environ.get('LUNGE_JACOBIAN_AUDIT_INPUT')
    if not path:
        pytest.skip('opt-in retained production objective audit')
    from exercise_motion_pkg import joint_plant_initialization as plant
    retained = json.loads(Path(path).read_text(encoding='utf-8'))
    captured = {}

    class Captured(BaseException):
        pass

    def capture(residual, initial, pattern, max_evaluations, **options):
        captured.update(residual=residual, initial=initial.copy(),
                        pattern=pattern, **options)
        raise Captured()

    def initializer(rig, *args, **kwargs):
        saved = retained['initializer']
        fixed = saved['fixedRig']
        assert list(rig.names) == fixed['jointNames']
        np.testing.assert_allclose(rig.offsets, fixed['offsets'], atol=1e-12, rtol=0)
        return (np.asarray(fixed['coordinates']).copy(),
                copy.deepcopy(saved['controlledMotionFit']['supportInitializationSolver']))

    with monkeypatch.context() as patch:
        patch.setattr(plant, 'initialize_joint_plant_coordinates', initializer)
        patch.setattr(motion, 'solve_trajectory', capture)
        with pytest.raises(Captured):
            motion.fit_controlled_motion(copy.deepcopy(retained['solverInput']),
                                         timeout_seconds=1000., max_evaluations=1)
    q = captured['initial']
    local = captured['local_jacobian']
    context = inspect.getclosurevars(local).nonlocals
    rig = context['rig']
    assert q.size // rig.width == 90
    constraint = {**context['source_projection_constraint'],
                  '_nativeFootObservationWrap': context['cyclic']}
    pattern = motion._source_physical_foot_layout(constraint, rig, q)['pattern']
    original_group = _numdiff.group_columns
    counts = []

    def count_groups(matrix, *args, **kwargs):
        groups = original_group(matrix, *args, **kwargs)
        if matrix.shape == pattern.shape:
            counts.append(int(groups.max()) + 1)
        return groups

    timings = {}
    def measured(name, call):
        started = perf_counter()
        result = call()
        timings[name] = perf_counter() - started
        return result

    residual_before = measured('residualBefore', lambda: captured['residual'](q))
    with monkeypatch.context() as patch:
        patch.setattr(_numdiff, 'group_columns', count_groups)
        source_fast = measured('sourceFast', lambda: motion._source_physical_foot_jacobian(
            constraint, rig, q))
    source_reference = measured('sourceGlobalColorReference',
        lambda: _full_color_reference(monkeypatch, constraint, rig, q))
    difference = source_fast - source_reference
    source_max = float(np.max(np.abs(difference.data), initial=0.))
    assert source_max < 1e-7
    fast = measured('localFast', lambda: local(q))
    source_owner = motion._source_physical_foot_jacobian
    def reference_owner(constraint, rig, values):
        # _full_color_reference calls the live owner; temporarily restore it.
        with monkeypatch.context() as patch:
            patch.setattr(motion, '_source_physical_foot_jacobian', source_owner)
            return _full_color_reference(monkeypatch, constraint, rig, values)
    with monkeypatch.context() as patch:
        patch.setattr(motion, '_source_physical_foot_jacobian', reference_owner)
        baseline = measured('localGlobalColorReference', lambda: local(q))
    full_difference = fast - baseline
    full_max = float(np.max(np.abs(full_difference.data), initial=0.))
    assert full_max < 1e-7
    tail = measured('tail', lambda: captured['tail_jacobian'](q))
    combined = vstack([fast, tail], format='csr')
    assert combined.shape == captured['pattern'].shape
    residual_after = measured('residualAfter', lambda: captured['residual'](q))
    np.testing.assert_array_equal(residual_before, residual_after)
    # Real installed SciPy convention: jac(x), not jac(x, residual). One
    # evaluation validates the boundary without launching another fit.
    solved = least_squares(captured['residual'], q,
                           jac=lambda values: combined, max_nfev=1)
    assert solved.njev == solved.nfev == 1
    np.testing.assert_array_equal(solved.x, q)
    print(json.dumps(dict(timings=timings, colors=counts,
                         globalColors=int(original_group(pattern).max())+1,
                         sourceDerivativeMaxDifference=source_max,
                         localDerivativeMaxDifference=full_max,
                         residualMaxDifference=0., shape=combined.shape,
                         scipyNjev=solved.njev), indent=2))
