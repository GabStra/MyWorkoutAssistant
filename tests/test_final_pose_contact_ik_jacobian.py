"""Focused regression: production contact-IK derivative in the shared Jacobian.

The final-pose height/floor rows read the mapped `sample_rig` pose.  This test
checks the actual retained artifact's final-contract row derivative (production
sample map included) against central and one-sided finite differences, and
guards the shared-Jacobian wiring + multi-episode coupling shape contract.
Skip if the retained v1547 capture is not present.
"""
from __future__ import annotations

import ast
import inspect
import json
import textwrap
from pathlib import Path

import numpy as np
import pytest
from scipy.sparse import csr_matrix

from exercise_motion_pkg import controlled_motion as motion
from exercise_motion_pkg.contact_constraints import (
    HEIGHT_CONTRACT_VERSION_FINAL_POSE_EPISODE,
    height_only_contact_contract,
    height_only_contract_heights,
    height_only_contract_residuals,
    height_only_contract_sample_residuals,
)
from exercise_motion_pkg.contact_interpolation import (
    ContactFootIKUnreachable,
    sample_contact_foot_tracks,
)
from exercise_motion_pkg.foot_geometry import foot_scale_from_pose
from exercise_motion_pkg.rig_playback import (
    _native_sampling_rig,
    decode_rig,
    final_pose_contract_state,
    sample_rig_coordinates,
)

ROOT = Path(__file__).resolve().parents[1]
CAPTURE = ROOT / '.scratch/v1547-hhmx-captured-fit/fit-run/rejected-candidates/rejected-001-fc416aa3392483f7.json'
NEEDS_CAPTURE = pytest.mark.skipif(
    not CAPTURE.exists(), reason='retained v1547 capture is unavailable')
CAPTURE_V1557 = (
    ROOT / '.scratch/v1557-coupled-cached-fit/fit-run/rejected-candidates/'
    'rejected-002-400bb8991670708e.json')
NEEDS_CAPTURE_V1557 = pytest.mark.skipif(
    not CAPTURE_V1557.exists(), reason='retained v1557 capture is unavailable')


def _retained_contract():
    cand = json.loads(CAPTURE.read_text(encoding='utf-8'))['candidatePayload']
    names = list(cand['jointNames'])
    coords = np.asarray(cand['fixedRig']['coordinates'], dtype=float)
    tracks = cand['fixedRig']['contactFootTracks']
    cyclic = bool((cand.get('loop') or {}).get('enabled'))
    rig = _native_sampling_rig(cand)
    points = np.asarray([[frame['joints'][n] for n in names]
                         for frame in cand['frames']], dtype=float)
    contract = height_only_contact_contract(
        points,
        {**cand['sourceFootSupportEvidence'],
         '_nativeFootMaterialTracks': tracks,
         'nativeFootGeometry': cand.get('nativeFootGeometry')},
        names, floor=cand.get('renderFloorY'), native_tracks=tracks)
    assert contract['version'] == HEIGHT_CONTRACT_VERSION_FINAL_POSE_EPISODE
    return cand, names, coords, tracks, cyclic, rig, points, contract


@NEEDS_CAPTURE
def test_retained_final_pose_rows_use_the_contact_ik_map_derivative():
    cand, names, coords, tracks, cyclic, rig, points, contract = _retained_contract()
    count, joints = coords.shape[0], len(names)
    interval_count = count if cyclic else count - 1
    cursors = (np.arange(interval_count)[:, None] + np.array([.25, .5, .75])).ravel()
    base_coords = sample_rig_coordinates(
        {**rig, 'coordinates': coords}, cursors, wrap=cyclic)
    base_raw = decode_rig({**rig, 'coordinates': coords}, base_coords)
    frig = motion.FixedRig(points, names)
    frig.initial[:] = coords
    frig.offsets[:] = np.asarray(cand['fixedRig']['offsets'], dtype=float)
    frig.native_foot_geometry_for_sampling = cand.get('nativeFootGeometry')
    frig.native_foot_scale_for_sampling = float(foot_scale_from_pose(points[0], names))
    frig.material_frames = cand['fixedRig'].get('materialFrames')
    sampling = motion._sampling_payload(frig, coords)
    sampling['_canonicalExecutionForSampling'] = dict(cand.get('canonicalExecution') or {})
    sampling['contactFootTracks'] = tracks

    def sample_map(sample_points):
        try:
            mapped, axes = sample_contact_foot_tracks(
                sampling, cursors, sample_points, wrap=cyclic, return_side_axes=True,
                native_foot_geometry=sampling.get('_nativeFootGeometryForSampling'),
                foot_scale=sampling.get('_nativeFootScaleForSampling'))
        except ContactFootIKUnreachable:
            return sample_points, None
        return mapped, axes

    ankle = names.index('right_ankle')
    base_final, _ = sample_map(base_raw)
    assert np.max(np.abs(base_final - final_pose_contract_state(
        rig, coords, contract, cyclic=cyclic)['subframePoints'])) < 1e-12

    # Local derivative of the production map: d(final ankle y)/d(raw point).
    map_correction = {}
    map_step = 1e-6
    for side in ('left', 'right'):
        for part in ('hip', 'knee', 'ankle', 'foot'):
            joint = names.index(f'{side}_{part}')
            for component in range(3):
                probe = base_raw.copy()
                probe[:, joint, component] += map_step
                mapped, _ = sample_map(probe)
                deriv = (mapped[:, ankle, 1] - base_final[:, ankle, 1]) / map_step
                if joint == ankle and component == 1:
                    deriv = deriv - 1.0  # identity is already in the raw chain
                for sample in np.flatnonzero(np.abs(deriv) > 1e-9):
                    map_correction[(int(sample), joint, component)] = deriv[sample]
    assert map_correction, 'retained contact-IK map must move the right ankle'

    base_state = final_pose_contract_state(rig, coords, contract, cyclic=cyclic)
    key_slice = {}
    for episode in contract['episodes']:
        if not episode.get('measurable'):
            continue
        start, end, joint = episode['startFrame'], episode['endFrame'], episode['jointIndex']
        active = (base_state['subframeRelativeActive'][:, joint]
                  & (base_state['subframeEpisodeIds'][:, joint] == episode['episodeIndex']))
        key_slice[episode['episodeIndex']] = (start, end, joint, active)

    def rows(state):
        key_residual = height_only_contract_residuals(
            state['keyframePoints'], contract, heights=state['heights'])
        sub_residual = height_only_contract_sample_residuals(
            state['subframePoints'], contract, state['heights'],
            episode_ids=state['subframeEpisodeIds'],
            active=state['subframeRelativeActive'])
        out = []
        for start, end, joint, active in key_slice.values():
            out.append(key_residual[start:end + 1, joint])
            out.append(sub_residual[active, joint])
        return np.concatenate(out)

    def analytic(frame, include_map):
        step = 1e-6
        probe = coords.copy()
        probe[frame, 1] += step
        key_dy = np.zeros(count)
        key_dy[frame] = 1.0
        dsub = (sample_rig_coordinates({**rig, 'coordinates': probe}, cursors, wrap=cyclic)
                - base_coords) / step
        fk_sub = frig.fk_jacobian(base_coords)
        dp_dq = np.asarray(fk_sub @ dsub.reshape(-1, 1)).reshape(-1, joints, 3)
        map_term = np.zeros(len(cursors))
        if include_map:
            for (sample, joint, component), value in map_correction.items():
                map_term[sample] += value * dp_dq[sample, joint, component]
        out = []
        for start, end, joint, active in key_slice.values():
            n = end - start + 1
            dh = key_dy[start:end + 1].sum() / n
            out.append(key_dy[start:end + 1] - dh)
            sub_dy = dp_dq[active, joint, 1]
            if joint == ankle:
                sub_dy = sub_dy + map_term[active]
            out.append(sub_dy - dh)
        return np.concatenate(out)

    base_rows = rows(base_state)
    step = 1e-6
    smooth_control, affected = 34, (39, 40, 59, 60)
    for frame in (smooth_control,) + affected:
        plus = coords.copy(); plus[frame, 1] += step
        minus = coords.copy(); minus[frame, 1] -= step
        plus_state = final_pose_contract_state(rig, plus, contract, cyclic=cyclic)
        minus_state = final_pose_contract_state(rig, minus, contract, cyclic=cyclic)
        forward = (rows(plus_state) - base_rows) / step
        backward = (base_rows - rows(minus_state)) / step
        central = (rows(plus_state) - rows(minus_state)) / (2.0 * step)
        fixed = analytic(frame, include_map=True)
        missing = analytic(frame, include_map=False)
        assert np.abs(fixed - forward).max() < 5e-5
        assert np.abs(fixed - central).max() < 5e-5
        # Active but smooth: the one-sided branches agree, so this is not an
        # active-set kink and the omission is a genuine smooth derivative.
        assert np.abs(forward - backward).max() < 5e-5
        if frame == smooth_control:
            assert np.abs(missing - forward).max() < 1e-6
        else:
            assert np.abs(missing - forward).max() > 0.2


def test_episode_coupling_blocks_are_summed_not_stacked():
    first = csr_matrix(np.array([[1.0, 0.0], [0.0, 0.0]]))
    second = csr_matrix(np.array([[0.0, 0.0], [0.0, 2.0]]))
    total = motion._sum_disjoint_episode_corrections([first, second])
    assert total.shape == first.shape
    np.testing.assert_array_equal(total.toarray(), (first + second).toarray())


def test_hybrid_jacobian_maps_probe_points_through_the_production_sampler():
    source = textwrap.dedent(inspect.getsource(motion._fit_controlled_motion_impl))
    tree = ast.parse(source)
    calls = [node for node in ast.walk(tree)
             if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)]
    assert any(call.func.id == 'sample_contact_foot_tracks' for call in calls)
    subframe_calls = [call for call in calls if call.func.id == 'subframe_point_rows']
    assert subframe_calls
    for call in subframe_calls:
        keywords = {keyword.arg for keyword in call.keywords}
        assert {'height_points', 'floor_points', 'floor_side_axes'} <= keywords
    assert 'vstack(key_correction_parts' not in source
    assert 'vstack(sub_correction_parts' not in source



@NEEDS_CAPTURE_V1557
def test_v1557_frame40_rotation_height_rows_match_production_derivative():
    """The remaining height residual has no proven rotation-column Jv omission.

    Reproduce the production height-row derivative on the exact serialized
    v1557 rig: keyframe rows read raw decoded keys with fixed h_E, subframe
    rows read the production contact-IK-mapped quarterframes, and the episode
    mean derivative is added through the same h_E coupling. Compare that Jv to
    central and one-sided finite differences only on the right-foot episode
    rows, including frame 40.
    """
    cand = json.loads(CAPTURE_V1557.read_text(encoding='utf-8'))['candidatePayload']
    names = list(cand['jointNames'])
    coords = np.asarray(cand['fixedRig']['coordinates'], dtype=float)
    tracks = cand['fixedRig']['contactFootTracks']
    cyclic = bool((cand.get('loop') or {}).get('enabled'))
    rig = _native_sampling_rig(cand)
    points = np.asarray([[frame['joints'][n] for n in names]
                         for frame in cand['frames']], dtype=float)
    contract = height_only_contact_contract(
        points,
        {**cand['sourceFootSupportEvidence'],
         '_nativeFootMaterialTracks': tracks,
         'nativeFootGeometry': cand.get('nativeFootGeometry')},
        names, floor=cand.get('renderFloorY'), native_tracks=tracks)
    state = final_pose_contract_state(rig, coords, contract, cyclic=cyclic)
    episode = [episode for episode in contract['episodes']
               if episode.get('measurable') and episode.get('side') == 'right'][0]
    start, end, joint = episode['startFrame'], episode['endFrame'], episode['jointIndex']
    active = (state['subframeRelativeActive'][:, joint]
              & (state['subframeEpisodeIds'][:, joint] == episode['episodeIndex']))

    def full_rows(current_state):
        keys = height_only_contract_residuals(
            current_state['keyframePoints'], contract,
            heights=current_state['heights'])[start:end + 1, joint]
        samples = height_only_contract_sample_residuals(
            current_state['subframePoints'], contract, current_state['heights'],
            episode_ids=current_state['subframeEpisodeIds'],
            active=current_state['subframeRelativeActive'])[active, joint]
        return np.r_[keys, samples]

    def production_jv(current_coords):
        # Keyframes: raw decoded points with the fixed episode scalar.
        # Quarterframes: the production contact-IK map. The episode scalar's
        # derivative is the keyframe mean, exactly as height_episode_coupling.
        current_state = final_pose_contract_state(
            rig, current_coords, contract, cyclic=cyclic)
        raw_keys = decode_rig(rig, current_coords)
        heights = height_only_contract_heights(raw_keys, contract)
        keys = height_only_contract_residuals(
            raw_keys, contract, heights=heights)[start:end + 1, joint]
        samples = height_only_contract_sample_residuals(
            current_state['subframePoints'], contract, heights,
            episode_ids=current_state['subframeEpisodeIds'],
            active=current_state['subframeRelativeActive'])[active, joint]
        return np.r_[keys, samples]

    base = full_rows(state)
    step = 1e-6
    rotation_names = list(cand['fixedRig']['rotationJointNames'])
    for name in ('right_knee', 'right_ankle', 'right_foot'):
        rotation = rotation_names.index(name)
        for component in range(3):
            column = 3 + 3 * rotation + component
            plus = coords.copy(); plus[40, column] += step
            minus = coords.copy(); minus[40, column] -= step
            plus_state = final_pose_contract_state(rig, plus, contract, cyclic=cyclic)
            minus_state = final_pose_contract_state(rig, minus, contract, cyclic=cyclic)
            forward = (full_rows(plus_state) - base) / step
            backward = (base - full_rows(minus_state)) / step
            central = (full_rows(plus_state) - full_rows(minus_state)) / (2. * step)
            jv = (production_jv(plus) - production_jv(minus)) / (2. * step)
            assert np.max(np.abs(jv - central)) < 5e-5, (name, component)
            assert np.max(np.abs(forward - backward)) < 5e-5, (name, component)
            assert np.max(np.abs(jv - forward)) < 5e-5, (name, component)
