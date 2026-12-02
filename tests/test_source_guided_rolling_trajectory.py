"""Moving source-region proposals are not stationary mesh observations."""
import copy
import os

import numpy as np
import pytest

from exercise_motion_pkg.contact_constraints import infer_source_guided_material_trajectory


def test_trajectory_keeps_release_and_depth_without_endpoint_gauge_jump():
    times = np.arange(9) / 30.
    prior = np.column_stack((np.r_[np.zeros(4), np.full(5, .15)],
                             [0., 0., 0., 0., 0., .02, .04, .06, .08],
                             np.linspace(0., .03, 9)))
    measured = {
        'sourceVideoSha256': 'source', 'reference': 'registered_scene',
        'referenceFrame': 10, 'regionRole': 'forefoot',
        'sourceTimesSec': times.tolist(),
        'positionsPixels': np.column_stack((np.linspace(0., 3., 9),
                                            prior[:, 1] * 100.)).tolist(),
        'uncertaintyRadiusPixels': [.1] * 9,
        'supportStates': ['toe_only'] * 5 + ['unknown', 'airborne', 'airborne', 'unknown'],
    }
    original = copy.deepcopy(measured)
    result = infer_source_guided_material_trajectory(
        measured, prior, [[100., 0., 0.], [0., 100., 0.]],
        source_video_sha256='source', surface_normal=[0., 1., 0.], plane_offset=0.)
    target = np.asarray(result['targetWorld'])
    assert measured == original
    assert target[-1, 0] == pytest.approx(.03, abs=.003)
    assert target[-1, 1] > .07  # The release is not pulled back to the floor.
    np.testing.assert_allclose(target[:, 2], prior[:, 2], atol=1e-6)
    assert np.abs(np.diff(target[:, 0])).max() < .01
    assert result['grounded'] == [True] * 5 + [False] * 4
    assert result['admitted'] is False
    assert result['stationarityClaimed'] is False
    assert result['worldXyzObserved'] is False
    elevated = prior + [0., .5, 0.]
    unresolved = infer_source_guided_material_trajectory(
        measured, elevated, [[100., 0., 0.], [0., 100., 0.]],
        source_video_sha256='source')
    assert unresolved['heightAuthority'] == 'unresolved'
    assert unresolved['grounded'] == [False] * 9
    assert np.asarray(unresolved['targetWorld'])[:, 1].min() > .49
    with pytest.raises(ValueError, match='identity'):
        infer_source_guided_material_trajectory(
            measured, prior, [[100., 0., 0.], [0., 100., 0.]],
            source_video_sha256='other', surface_normal=[0., 1., 0.], plane_offset=0.)


def test_trajectory_residual_scores_stored_key_and_does_not_extrapolate():
    import json
    from pathlib import Path
    from exercise_motion_pkg.contact_interpolation import (
        _native_material_points_at_poses, source_guided_material_trajectory_residuals)
    geometry = json.loads((Path(__file__).parent / 'fixtures' /
                           'native_foot_geometry_v1.json').read_text())['reference']
    names = ['left_ankle', 'left_foot']
    points = np.tile([[[0., 0., 0.], [.134302, 0., 0.]]], (5, 1, 1))
    axes = {'left': np.tile([0., 0., 1.], (5, 1))}
    episode = {'triangleIndex': 0, 'barycentric': [1., 0., 0.]}
    material = _native_material_points_at_poses(
        points[:, 0], points[:, 1], axes['left'], [episode] * 5,
        geometry['sides']['left'], 1.)
    trajectory = {
        'kind': 'inferred_source_guided_material_trajectory', 'sourceVideoSha256': 'source',
        'worldXyzObserved': False, 'stationarityClaimed': False,
        'sourceTimesSec': [1., 2., 3.], 'targetWorld': material[1:4].tolist(),
    }
    points[2, :, 0] += .1
    residual = source_guided_material_trajectory_residuals(
        points, names, axes, np.arange(5), trajectory, episode, side='left',
        native_geometry=geometry, foot_scale=1., source_video_sha256='source')
    np.testing.assert_allclose(residual[2], [.1, 0., 0.], atol=1e-12)
    np.testing.assert_array_equal(residual[[0, 4]], np.zeros((2, 3)))


@pytest.mark.parametrize('irregular', [False, True])
def test_hidden_depth_jump_is_regularized_without_freezing_depth(irregular):
    # The same images admit both reconstructions. The hidden step must not
    # become authoritative, while a genuine smooth depth trend remains free.
    times = np.arange(19) / 30.
    if irregular:
        times = np.cumsum(np.resize([.02, .04, .03], 19))
        times -= times[0]
    prior = np.column_stack((times * .03, np.zeros(19), times * .08))
    stepped = prior.copy()
    stepped[8:, 2] += .07
    measurement = {
        'sourceVideoSha256': 'source', 'reference': 'registered_scene',
        'regionRole': 'forefoot', 'sourceTimesSec': times.tolist(),
        'positionsPixels': (prior[:, :2] * 100.).tolist(),
        'uncertaintyRadiusPixels': [.1] * 19,
        'supportStates': ['toe_only'] * 19,
    }
    results = [
        infer_source_guided_material_trajectory(
            measurement, value, [[100., 0., 0.], [0., 100., 0.]],
            source_video_sha256='source', surface_normal=[0., 1., 0.],
            plane_offset=0.)
        for value in (prior, stepped)
    ]
    smooth, repaired = [np.asarray(row['targetWorld']) for row in results]
    np.testing.assert_allclose(smooth[:, 2], prior[:, 2], atol=1e-6)
    dt = np.diff(times)
    depth_acceleration = np.diff(np.diff(repaired[:, 2]) / dt) / (
        (dt[:-1] + dt[1:]) / 2.)
    assert np.abs(depth_acceleration).max() < .9  # m/s², including irregular times
    assert repaired[-1, 2] - repaired[0, 2] > .04
    np.testing.assert_allclose(repaired[:, :2], smooth[:, :2], atol=1e-6)
    for row in results:
        assert row['provenance']['depthAuthority'] == (
            'temporally_regularized_inference_not_observed')
        assert row['worldXyzObserved'] is False
        assert row['admitted'] is False
        assert row['maximumImageUncertaintyExcessPixels'] >= 0.


@pytest.mark.skipif(not os.environ.get('SOURCE_GUIDED_ROLLING_REPLAY'),
                    reason='explicit retained source/candidate comparison only')
@pytest.mark.parametrize('name,side,start,end', [
    ('wood', 'right', 21, 39), ('lunge', 'left', 50, 60)])
def test_retained_source_trajectory_alternatives(name, side, start, end, tmp_path):
    import hashlib
    import json
    from pathlib import Path
    from time import perf_counter
    from exercise_motion_pkg.source_support_tracking import observe_foot_material_episodes
    from exercise_motion_pkg.contact_interpolation import (
        _native_material_points_at_poses, native_material_playback_residuals,
        source_guided_material_trajectory_residuals)
    from exercise_motion_pkg.foot_geometry import shoe_vertices, foot_scale_from_pose
    from exercise_motion_pkg.pose_fidelity import materialized_camera_placement_transform
    from exercise_motion_pkg.rig_playback import sample_rig

    started = perf_counter()
    lunge = Path('.scratch/source-return-45797465-review/initializer-performance')
    source_path = (Path('.scratch/wood-fix-region/candidate_payload.json') if name == 'wood'
                   else lunge / 'transition-candidate-plane-owned-final-floor.json')
    original = json.loads(source_path.read_text())
    payload = original.get('export_payload', original)
    evidence = payload['sourceFootSupportEvidence']
    digest = evidence['sourceVideoSha256']
    if name == 'wood':
        observations_paths = list(Path('.scratch/goal-contact-continuation/'
                                       'wood-ltqb5-rep-g-55').glob(f'**/{digest}*.v3.json'))
    else:
        observations_paths = list((lunge.parent / 'tail-cycle/input/foot_landmarks').glob(
            f'{digest}*.v3.json'))
    assert len(observations_paths) == 1
    observations_path = observations_paths[0]
    observations = json.loads(observations_path.read_text())
    video = observations_path.parent.parent / 'selected_segment.mp4'
    assert hashlib.sha256(video.read_bytes()).hexdigest() == digest
    patch = evidence['footPatchEvidence']
    gauge_probe = bool(os.environ.get('SOURCE_GUIDED_GAUGE_PROBE'))
    retained_dir = Path('.scratch/source-guided-rolling-coupled-v1997') / (
        'test_retained_source_trajector0' if name == 'wood' else
        'test_retained_source_trajector1')
    if gauge_probe:
        retained_report = json.loads((retained_dir / 'comparison.json').read_text())
        assert retained_report['inputSha256'] == hashlib.sha256(source_path.read_bytes()).hexdigest()
        assert retained_report['sourceVideoSha256'] == digest
    measurement = (json.loads((retained_dir / 'source-measurement.json').read_text())
                   if gauge_probe else observe_foot_material_episodes(
        video, observations, patch, [{
            'episodeId': f'{side}:{start}:{end}', 'side': side, 'contactState': 'toe_only',
            'startFrame': start, 'endFrame': end,
            # Does not govern motion acceptance; only the separate stationary hypothesis.
            'maximumDisplacementPixels': 1.,
        }], cache_dir=tmp_path / 'measurement-cache'))
    (tmp_path / 'source-measurement.json').write_text(json.dumps(measurement, indent=2))
    row = (measurement.get('episodes') or [{}])[0]
    motion = row.get('regionMotionTrajectory')
    report = {
        'diagnosticOnly': True, 'accepted': False, 'input': str(source_path),
        'inputSha256': hashlib.sha256(source_path.read_bytes()).hexdigest(),
        'sourceVideoSha256': digest, 'sourceVideo': str(video),
        'sourceMeasurementStatus': row.get('status'),
        'sourceMeasurementReason': row.get('reason') or measurement.get('reason'),
        'sourceWindow': [start, end], 'alternatives': {},
    }
    fixed = copy.deepcopy(payload['fixedRig'])
    names = fixed['jointNames']
    geometry = fixed.get('_nativeFootGeometryForSampling', payload.get('nativeFootGeometry'))
    scale = fixed.get('_nativeFootScaleForSampling')
    if scale is None:
        scale = foot_scale_from_pose(
            np.asarray([payload['frames'][0]['joints'][joint] for joint in names]), names)
    fixed['_nativeFootGeometryForSampling'] = geometry
    fixed['_nativeFootScaleForSampling'] = scale
    episode = next(e for e in fixed['contactFootTracks'][side]['episodes']
                   if e['startFrame'] <= start <= e['endFrame'])
    placement = materialized_camera_placement_transform(payload['sourcePoseReference'], payload)
    assert placement['available']
    camera = payload['sourcePoseCameraReference']['camera']
    rotation = np.asarray(camera['cameraRotation']) @ placement['orientation'] / placement['scale']
    a, b, *_ = camera['cameraImageTransform']
    projection = np.asarray([a * rotation[0] - b * rotation[1],
                             b * rotation[0] + a * rotation[1]])
    projection *= np.asarray([patch['imageWidth'], patch['imageHeight']])[:, None]
    trajectory = None
    if motion is not None:
        points, axes = sample_rig(fixed, np.arange(start, end + 1),
                                  wrap=True, return_side_axes=True)
        prior = _native_material_points_at_poses(
            points[:, names.index(f'{side}_ankle')], points[:, names.index(f'{side}_foot')],
            axes[side], [episode] * len(points), geometry['sides'][side], scale)
        trajectory = (json.loads((retained_dir / 'inferred-trajectory.json').read_text())
                      if gauge_probe else infer_source_guided_material_trajectory(
            motion, prior, projection, source_video_sha256=digest,
            surface_normal=[0., 1., 0.], plane_offset=payload['renderFloorY']))
        trajectory['materialBinding'] = {
            key: episode[key] for key in ('triangleIndex', 'barycentric', 'regionRole')}
        trajectory['proposalScope'] = 'diagnostic_only_not_replacement_contact_evidence'
        (tmp_path / 'inferred-trajectory.json').write_text(json.dumps(trajectory, indent=2))
        report['proposalMaximumImageResidualPixels'] = trajectory['maximumImageResidualPixels']
    alternatives = [('unchanged', source_path)]
    coupled = list(Path('.scratch/coupled-rolling-gap-replay-v1993-fixed').glob(
        f'test_bounded_coupled_gap_geome[0-9]/{name}-coupled-gap-candidate.json'))
    if coupled:
        alternatives.append(('retained-coupled', coupled[0]))
    if name == 'lunge':
        alternatives.append(('retained-foot-interpolation',
                             lunge / 'transition-candidate-gap-foot-orientation.json'))
    retained_probe = Path('.scratch/source-guided-rolling-coupled-v1997') / (
        'test_retained_source_trajector0' if name == 'wood' else
        'test_retained_source_trajector1') / 'source-guided-coupled-probe.json'
    if retained_probe.is_file() and not os.environ.get('SOURCE_GUIDED_COUPLED_PROBE'):
        alternatives.append(('retained-source-guided-probe', retained_probe))
    if trajectory is not None and (os.environ.get('SOURCE_GUIDED_COUPLED_PROBE') or gauge_probe):
        from scipy.optimize import least_squares
        from exercise_motion_pkg.contact_interpolation import refresh_contact_foot_tracks
        from exercise_motion_pkg.native_material_frames import material_axes
        from exercise_motion_pkg.rig_playback import decode_rig

        # One bounded whole-trajectory probe, with no anchor rewriting. Three
        # smooth temporal basis functions couple the complete interval instead
        # of independently optimizing the bad key or repairing interpolation.
        q0 = np.asarray(fixed['coordinates'])
        count = len(q0)
        phase = np.clip((np.arange(count) - start) / (end - start), 0., 1.)
        basis = np.column_stack([np.sin(np.pi * phase) ** 2 * (2*phase - 1.) ** k
                                 for k in range(3)])
        basis[(np.arange(count) <= start) | (np.arange(count) >= end)] = 0.
        if gauge_probe:
            # Periodic whole-cycle variables can move both endpoints and the
            # seam together. Unlike the prior interval bubble they do not
            # silently impose two immutable endpoint world gauges.
            phase = np.arange(count) * (2. * np.pi / count)
            basis = np.column_stack(
                [np.ones(count)] + [f(k * phase) for k in range(1, 4)
                                   for f in (np.sin, np.cos)])
        slots = list(range(3))
        for foot_side in ('left', 'right'):
            for joint in ('knee', 'ankle', 'foot'):
                slot = 3 + 3*fixed['rotationJointNames'].index(f'{foot_side}_{joint}')
                slots.extend(range(slot, slot + 3))
        scales = np.array([.015]*3 + [.08]*(len(slots) - 3))
        base_tracks = copy.deepcopy(fixed['contactFootTracks'])
        fit_clock = np.arange(count*4) / 4.
        fit_times = np.interp(fit_clock, np.arange(count), patch['sourceTimesSec'])
        base_second = (np.roll(q0[:, :3], -1, axis=0) - 2*q0[:, :3]
                       + np.roll(q0[:, :3], 1, axis=0))
        before_points, _ = sample_rig(fixed, fit_clock, wrap=True, return_side_axes=True)
        base_leg_second = (np.roll(before_points, -1, axis=0) - 2*before_points
                           + np.roll(before_points, 1, axis=0))
        gauge_episodes = []
        if gauge_probe:
            # These exact retained artifacts were traced to
            # build_native_foot_contact_tracks/_bind_native_material_episode:
            # source support is observed, but triangle and targetWorld are
            # pose-derived. This explicit diagnostic audit is NOT a generic
            # rule that an absent provenance field authorizes target changes.
            for foot_side in ('left', 'right'):
                for index, entry in enumerate(base_tracks[foot_side]['episodes']):
                    if entry.get('mode') == 'stationary':
                        gauge_episodes.append((foot_side, index))
        pose_size = basis.shape[1] * len(slots)
        gauge_limit = float(np.linalg.norm(prior - np.asarray(trajectory['targetWorld']),
                                          axis=1).max())
        best = [float('inf'), np.zeros(pose_size + 2 * len(gauge_episodes))]

        def candidate_rig(value):
            rig = copy.deepcopy(fixed)
            q = q0.copy()
            q[:, slots] += basis @ (value[:pose_size].reshape(basis.shape[1], -1) * scales)
            rig['coordinates'] = q.tolist()
            keys = decode_rig(rig, q)
            axes = material_axes(rig, np.arange(count), wrap=True)
            rig['contactFootTracks'] = refresh_contact_foot_tracks(
                rig, keys, base_tracks, side_axes=axes)
            for (foot_side, index), delta in zip(
                    gauge_episodes, value[pose_size:].reshape(-1, 2)):
                entry = rig['contactFootTracks'][foot_side]['episodes'][index]
                # Preserve native material identity, normal/height, activity,
                # source release and support role. Only inferred plane-tangent
                # world placement participates in this controlled alternative.
                normal = np.asarray(entry['surfaceNormal'], dtype=float)
                normal /= np.linalg.norm(normal)
                _, _, vectors = np.linalg.svd(normal[None])
                tangent = vectors[1:]
                entry['targetWorld'] = (np.asarray(entry['targetWorld'])
                                        + delta @ tangent * gauge_limit).tolist()
            return rig, q

        def objective(value):
            rig, q = candidate_rig(value)
            points, axes = sample_rig(rig, fit_clock, wrap=True, return_side_axes=True)
            contacts = native_material_playback_residuals(
                points, names, np.asarray(rig['offsets']), rig['contactFootTracks'], fit_clock,
                wrap=True, key_side_axes=axes, fractional_side_axes=axes,
                native_geometry=geometry, foot_scale=scale)
            moving = source_guided_material_trajectory_residuals(
                points, names, axes, fit_times, trajectory, episode, side=side,
                native_geometry=geometry, foot_scale=scale, source_video_sha256=digest)
            clearance = []
            for foot_side in ('left', 'right'):
                vertices = shoe_vertices(
                    points[:, names.index(f'{foot_side}_ankle')],
                    points[:, names.index(f'{foot_side}_foot')], axes[foot_side], None, scale,
                    native_geometry=geometry['sides'][foot_side])
                clearance.append(np.minimum(vertices[:, :, 1].min(axis=1)
                                             - payload['renderFloorY'], 0.))
            second = (np.roll(q[:, :3], -1, axis=0) - 2*q[:, :3]
                      + np.roll(q[:, :3], 1, axis=0))
            leg_second = (np.roll(points, -1, axis=0) - 2*points
                          + np.roll(points, 1, axis=0))
            rows = np.concatenate((
                contacts.ravel()*1000., moving.ravel()*200.,
                np.concatenate(clearance)*2000.,
                (second - base_second).ravel()*2000.,
                (leg_second - base_leg_second).ravel()*500.,
                (points - before_points).ravel()*5., value*.1))
            cost = float(rows @ rows)
            if cost < best[0]:
                best[:] = cost, value.copy()
            return rows

        probe_start = perf_counter()
        solved = least_squares(objective, best[1].copy(), bounds=(-1., 1.),
                               max_nfev=5 if gauge_probe else 3, diff_step=.001)
        rig, q = candidate_rig(best[1])
        candidate = copy.deepcopy(payload)
        candidate['fixedRig'] = rig
        for frame, positions in zip(candidate['frames'], decode_rig(rig, q)):
            frame['joints'] = dict(zip(names, positions.tolist()))
        path = tmp_path / 'source-guided-coupled-probe.json'
        path.write_text(json.dumps(candidate))
        alternatives.append(('source-guided-coupled-probe', path))
        report['coupledProbe'] = {
            'seconds': perf_counter() - probe_start, 'functionEvaluations': solved.nfev,
            'stopReason': solved.message, 'contactEvidenceChanged': False,
            'anchorTargetsChanged': False, 'accepted': False,
            'scope': 'three smooth interval basis functions; both legs and root; full-loop objective',
        }
        if gauge_probe:
            report['coupledProbe'].update({
                'anchorTargetsChanged': True,
                'scope': 'one periodic whole-cycle pose and inferred tangential-gauge solve',
                'gaugeAuthority': 'diagnostic audit of exact retained native binding producer',
                'observedWorldTargetsFound': False,
                'materialIdentitiesAndSupportPlanesChanged': False,
                'objectiveWeightsChanged': False,
                'limitations': [
                    'Prior camera and camera-nullspace trajectory are retained, not jointly estimated.',
                    'Inherited acceleration residual preserves baseline acceleration rather than removing its glitches.',
                    'Periodic low-frequency corrections cannot independently cancel a sharp stored-key defect.',
                    'No heading variable or end-to-end production admission is included.',
                    'Episode gauges remain separate where legacy anchor ids have inconsistent targets.',
                ],
                'gaugeBoundMeters': gauge_limit,
                'gaugeChanges': [
                    {'side': s, 'episodeIndex': i,
                     'before': base_tracks[s]['episodes'][i]['targetWorld'],
                     'after': rig['contactFootTracks'][s]['episodes'][i]['targetWorld']}
                    for s, i in gauge_episodes],
            })
            assert candidate['sourceFootSupportEvidence'] == payload['sourceFootSupportEvidence']
            for foot_side in ('left', 'right'):
                actual = rig['contactFootTracks'][foot_side]
                expected = base_tracks[foot_side]
                assert actual['active'] == expected['active']
                assert actual['anchorIds'] == expected['anchorIds']
                for actual_episode, expected_episode in zip(actual['episodes'], expected['episodes']):
                    assert ({k: v for k, v in actual_episode.items() if k != 'targetWorld'}
                            == {k: v for k, v in expected_episode.items() if k != 'targetWorld'})
    for label, path in alternatives:
        artifact = json.loads(path.read_text())
        candidate = artifact.get('export_payload', artifact)
        rig = copy.deepcopy(candidate['fixedRig'])
        rig['_nativeFootGeometryForSampling'] = geometry
        rig['_nativeFootScaleForSampling'] = scale
        count = len(rig['coordinates'])
        clock = np.arange(count * 16) / 16.
        points, axes = sample_rig(rig, clock, wrap=True, return_side_axes=True)
        _, contacts = native_material_playback_residuals(
            points, names, np.asarray(rig['offsets']), rig['contactFootTracks'], clock,
            wrap=True, return_metrics=True, key_side_axes=axes, fractional_side_axes=axes,
            native_geometry=geometry, foot_scale=scale)
        penetration = {}
        for foot_side in ('left', 'right'):
            vertices = shoe_vertices(
                points[:, names.index(f'{foot_side}_ankle')],
                points[:, names.index(f'{foot_side}_foot')], axes[foot_side], None, scale,
                native_geometry=geometry['sides'][foot_side])
            penetration[foot_side] = max(0., float(
                candidate['renderFloorY'] - vertices[:, :, 1].min()))
        q = np.asarray(rig['coordinates'])
        # Cyclic differences include the seam and use identical clocks.
        root_second = np.roll(q[:, :3], -1, axis=0) - 2*q[:, :3] + np.roll(q[:, :3], 1, axis=0)
        leg_indices = [names.index(f'{s}_{j}') for s in ('left', 'right')
                       for j in ('hip', 'knee', 'ankle', 'foot')]
        leg_second = (np.roll(points[:, leg_indices], -1, axis=0)
                      - 2*points[:, leg_indices] + np.roll(points[:, leg_indices], 1, axis=0))
        metrics = {
            'candidate': str(path), 'candidateSha256': hashlib.sha256(path.read_bytes()).hexdigest(),
            'fullLoopContacts': contacts, 'fullShoePenetrationMeters': penetration,
            'cyclicRootSecondDifferenceMeters': float(np.linalg.norm(root_second, axis=1).max()),
            'cyclicDenseLegSecondDifferenceMeters': float(np.linalg.norm(leg_second, axis=2).max()),
            'sourceTrajectoryAvailable': trajectory is not None,
        }
        if trajectory is not None:
            times = np.asarray(patch['sourceTimesSec'])
            query_times = np.interp(clock, np.arange(len(times)), times)
            residual = source_guided_material_trajectory_residuals(
                points, names, axes, query_times, trajectory, episode, side=side,
                native_geometry=geometry, foot_scale=scale, source_video_sha256=digest)
            metrics['inferredTrajectoryMaximumErrorMeters'] = float(
                np.linalg.norm(residual, axis=1).max())
            keys = np.arange(start, end + 1)
            material = _native_material_points_at_poses(
                points[keys*16, names.index(f'{side}_ankle')],
                points[keys*16, names.index(f'{side}_foot')], axes[side][keys*16],
                [episode] * len(keys), geometry['sides'][side], scale)
            observed_delta = np.asarray(motion['positionsPixels']) - motion['positionsPixels'][0]
            camera_error = (material - material[0]) @ projection.T - observed_delta
            metrics['sourceRegionDeltaMismatchPixels'] = float(
                np.linalg.norm(camera_error, axis=1).max())
            metrics['fixedMaterialTravelMeters'] = float(
                np.linalg.norm(np.diff(material, axis=0), axis=1).sum())
        report['alternatives'][label] = metrics
    report['seconds'] = perf_counter() - started
    report['remainingAdmission'] = (
        'Moving target is a proposal only. No replacement anchor or corrected pose was promoted; '
        'coupled optimization and full-loop render/source/anatomy admission remain required.')
    (tmp_path / 'comparison.json').write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
