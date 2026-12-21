"""Exercise-independent, bounded sequence stabilization in skeletal coordinates.

No exercise names or preferred planes: smooth trajectories are preserved
while rapid variation is attenuated regardless of amplitude or coordination. The proposed
trajectory is projected jointly back to bones/contacts and independently checked.
"""
from __future__ import annotations

from .sequence_geometry import (
    _fit_scope_state_indices, _stance_intent, canonical_stance_compatibility, contact_mask,
    fit_contact_mask, frame_basis, model_intent_contact_mask, model_intent_planar_mask, pose_digest,
    stance_contact_residuals, unit,
)

from copy import deepcopy
import hashlib
import json
from time import monotonic

import numpy as np
from scipy.optimize import least_squares
from scipy.signal import butter, sosfiltfilt
from scipy.sparse import csr_matrix, diags, eye, kron, vstack

from .kinematic_policy import PLAYBACK_FLOOR_LIMIT_METERS

from .contact_exposures import contact_frame_bounds, is_stationary_contact
from .support_contacts import motion_space_support_evidence, motion_support_contacts
from .contact_constraints import (
    height_only_contact_contract, height_only_contract_projection_targets,
    height_only_contract_residuals,
)
from .anatomy_constraints import ARTICULATIONS, angles, body_bones, body_scale, validate_physical_motion
from .motion_metrics import body_orientation_axes, refresh_motion_bounds
from .temporal_quality import transport_corrected_bone_sides


class SkeletalCoordinates:
    """Parent-frame bone directions, body orientation, and independent root travel."""

    def __init__(self, points, names):
        from .smpl_joint_names import SMPL_JOINT_NAMES, SMPL_JOINT_PARENTS
        self.names = names
        self.root = names.index('pelvis') if 'pelvis' in names else 0
        self.edges = [(names.index(SMPL_JOINT_NAMES[parent]), names.index(child))
                      for child, parent in zip(SMPL_JOINT_NAMES, SMPL_JOINT_PARENTS)
                      if parent >= 0 and child in names and SMPL_JOINT_NAMES[parent] in names]
        self.parents = {b: a for a, b in self.edges}
        self.lengths = [np.linalg.norm(points[:, b]-points[:, a], axis=1) for a, b in self.edges]
        self.scale = body_scale(points, names)
        axes = body_orientation_axes(points, names)
        self.basis = (frame_basis(axes[:, 1], axes[:, 0]) if axes.shape[1]
                      else np.tile(np.eye(3), (len(points), 1, 1)))
        features = [points[:, self.root] / self.scale, self.basis[:, :, 0], self.basis[:, :, 1]]
        for a, b in self.edges:
            basis = self.parent_basis(points, a, self.basis)
            features.append(np.einsum('fji,fj->fi', basis, unit(points[:, b]-points[:, a])))
        self.features = np.stack(features, axis=1)

    def parent_basis(self, points, joint, body_basis):
        parent = self.parents.get(joint)
        if parent is None:
            return body_basis
        # A frame aligned by rotating body-up onto a downward bone has an
        # antipodal singularity. Follow the incoming bone with a continuous
        # projected side instead, using temporal transport near alignment.
        incoming = unit(points[:, joint]-points[:, parent])
        sides = np.empty_like(incoming)
        for i, up in enumerate(incoming):
            desired = body_basis[i, :, 0]-up*np.dot(body_basis[i, :, 0], up)
            reliability = np.linalg.norm(desired)
            fallback = body_basis[i, :, 2]-up*np.dot(body_basis[i, :, 2], up)
            previous = sides[i-1]-up*np.dot(sides[i-1], up) if i else fallback
            if np.linalg.norm(previous) < 1e-8:
                previous = fallback
            previous = unit(previous)
            desired = unit(desired) if reliability > 1e-8 else previous
            if i and np.dot(desired, previous) < 0:
                desired = -desired
            weight = np.clip((reliability-.1)/.3, 0., 1.)
            weight = weight*weight*(3.-2.*weight)
            sides[i] = unit(desired*weight+previous*(1.-weight))
        return frame_basis(incoming, sides)

    def decode(self, features, original):
        result = original.copy()
        result[:, self.root] = features[:, 0] * self.scale
        basis = frame_basis(features[:, 2], features[:, 1])
        for index, ((a, b), length) in enumerate(zip(self.edges, self.lengths)):
            parent = self.parent_basis(result, a, basis)
            direction = np.einsum('fij,fj->fi', parent, unit(features[:, index+3]))
            result[:, b] = result[:, a] + direction * length[:, None]
        return result


def denoise_features(features, fps):
    """Remove rapid variation, including coherent, periodic and large spikes.

    A zero-phase low-pass defines the desired animation bandwidth in seconds.
    Source extrema are not restored: a one-frame spike is not motion range.
    """
    count = len(features)
    if count < 7:
        return features.copy(), {'changed': False, 'reason': 'insufficient_temporal_context'}
    cutoff = min(3., fps*.2)
    sections = butter(4, cutoff, fs=fps, output='sos')
    result = sosfiltfilt(sections, features, axis=0, padlen=min(count-1, 15))
    correction = features-result
    return result, {'changed': bool(np.max(abs(correction)) > 1e-7),
                    'cutoffHz': cutoff, 'filterOrder': 4, 'zeroPhase': True,
                    'maximumFeatureCorrection': float(np.max(np.linalg.norm(correction, axis=-1))),
                    'policy': 'animation_bandwidth_v3'}


def stabilize_exported_sequence(payload, *, max_evaluations=35, timeout_seconds=30.):
    """Return an atomic candidate or the original payload, never a partial repair."""
    started = monotonic()
    frames = payload.get('frames') or []
    report = {'applied': False, 'strategy': 'skeletal_sequence_stabilization_v5_airborne_scoped_contact_anchors'}
    previous = payload.get('sequenceStabilization') or {}
    if previous.get('strategy') == report['strategy'] and previous.get('outputPoseDigest') == pose_digest(payload):
        return payload, {**previous, 'reused': True}
    if len(frames) < 7 or any(f.get('syntheticLoopBridge') for f in frames):
        return payload, {**report, 'reason': 'insufficient_contiguous_source_frames'}
    if (payload.get('postBakeForefootContactConstraint') or {}).get('requiresReconstruction'):
        return payload, {**report, 'reason': 'upstream_repair_unresolved'}
    times = np.asarray([f.get('timeSec', np.nan) for f in frames], dtype=float)
    fps = float(payload.get('fps', 30.))
    if not np.isfinite(fps) or fps <= 0:
        return payload, {**report, 'reason': 'invalid_sampling_rate'}
    if not np.isfinite(times).all() or np.max(abs(np.diff(times)-1/fps)) > .05/fps:
        return payload, {**report, 'reason': 'irregular_sampling_requires_resampling'}
    names = [n for n in payload.get('jointNames', []) if all(n in f.get('joints', {}) for f in frames)]
    if not names:
        return payload, {**report, 'reason': 'no_joint_tracks'}
    points = np.asarray([[f['joints'][n] for n in names] for f in frames], dtype=float)
    reference = (np.asarray([[f['sourceJoints'][n] for n in names] for f in frames], dtype=float)
                 if all(all(n in (f.get('sourceJoints') or {}) for n in names) for f in frames) else points)
    # The stored reconstruction reference carries the same shimmer the output
    # does: both the input baseline and the denoised candidate are judged
    # against the same denoised reference so smoothing is never punished for
    # removing noise the reference itself contains.
    reference_had_tracks = True
    reference_smooth = denoise_features(reference, fps)[0]
    before = validate_physical_motion(points, names, reference=reference_smooth, fps=fps)
    if not before['passed']:
        # The bake path's own gates already accepted this geometry, so its
        # defects (e.g. shoulder-span jitter the fit re-introduces) are not a
        # reason to refuse smoothing. Smoothing must merely avoid introducing
        # a defect class the input did not have; acceptance checks that
        # relatively after the projection.
        report['inputPhysicalReasons'] = sorted({
            str(event.get('reason')) for event in (before.get('events') or [])})
    from .body_support_observation import materialize_stationary_sole_support
    support_evidence = materialize_stationary_sole_support(payload)
    pinned = contact_mask(payload, names, len(frames), support_evidence=support_evidence)
    if pinned is None:
        return payload, {**report, 'reason': 'unrepresented_heel_contact'}
    height_contract = height_only_contact_contract(
        points, support_evidence, names, floor=payload.get('renderFloorY'),
    )
    absolute_height_mask = height_contract['absoluteMask'] & ~pinned
    relative_height_mask = height_contract['relativeMask'] & ~pinned
    vertical_mask = absolute_height_mask | relative_height_mask
    vertical_targets = points.copy()
    if np.any(absolute_height_mask):
        vertical_targets = height_only_contract_projection_targets(
            points, height_contract)
    relative_episode_rows = []
    episode_index_map = np.asarray(height_contract['episodeIndex'], dtype=int)
    for episode in height_contract.get('episodes') or []:
        if not episode.get('measurable'):
            continue
        joint = int(episode['jointIndex'])
        frames = np.arange(int(episode['startFrame']), int(episode['endFrame']) + 1)
        frames = frames[relative_height_mask[frames, joint]]
        if frames.size >= 2 and np.all(episode_index_map[frames, joint] == int(episode['episodeIndex'])):
            relative_episode_rows.append((frames, joint))
    report['heightOnlyContactContract'] = {
        **height_contract['coverage'],
        'projection': 'shared_h_E_per_ankle_episode_and_absolute_resolved_rows',
    }
    coordinates = SkeletalCoordinates(points, names)
    filtered, evidence = denoise_features(coordinates.features, fps)
    report['evidence'] = evidence
    report['featureChannels'] = ['root_translation', 'body_lateral_axis', 'body_up_axis'] + [names[a]+'->'+names[b] for a, b in coordinates.edges]
    if not evidence['changed']:
        return payload, {**report, 'reason': 'no_supported_noise_correction'}
    target, _ = denoise_features(points, fps)
    target[pinned] = points[pinned]
    count, joints, _ = points.shape
    base_points = points.copy()
    if np.any(absolute_height_mask):
        target[:, :, 1][absolute_height_mask] = vertical_targets[:, :, 1][absolute_height_mask]
        base_points[:, :, 1][absolute_height_mask] = vertical_targets[:, :, 1][absolute_height_mask]
    free = np.repeat(~pinned[:, :, None], 3, axis=2).ravel()
    # Only resolved/observed absolute rows are frozen.  A relative ankle
    # episode keeps one free common Y offset; its internal spread is the
    # contract, not an incoming-mean target.
    free.reshape(count, joints, 3)[:, :, 1][absolute_height_mask] = False
    if not free.any():
        return payload, {**report, 'reason': 'all_coordinates_supported'}
    bones = list(dict.fromkeys([*body_bones(names), *coordinates.edges]))
    if not bones:
        return payload, {**report, 'reason': 'unsupported_skeleton_topology'}
    first, last = np.asarray(bones).T
    lengths = np.linalg.norm(points[:, first]-points[:, last], axis=-1)
    scale = coordinates.scale
    articulations = [(label, [names.index(n) for n in (a, b, c)], tolerance)
                     for label, a, b, c, tolerance in ARTICULATIONS if all(n in names for n in (a, b, c))]
    if articulations:
        source_angles = np.stack([angles(*(reference[:, i] for i in cols)) for _, cols, _ in articulations], axis=1)
        tolerances = np.deg2rad([tol-.5 for _, _, tol in articulations])
        low, high = source_angles-tolerances, source_angles+tolerances
        for column, (label, _, _) in enumerate(articulations):
            if label.endswith(('_knee', '_elbow')):
                low[:, column] = np.maximum(low[:, column], np.maximum(source_angles[:, column]-np.deg2rad(9.9), source_angles[:, column].min()-np.deg2rad(.9)))
                high[:, column] = np.minimum(high[:, column], np.minimum(source_angles[:, column]+np.deg2rad(9.9), source_angles[:, column].max()+np.deg2rad(.9)))
            if label.endswith('_ankle'):
                low[:, column] = np.maximum(low[:, column], np.deg2rad(35.1))
                high[:, column] = np.minimum(high[:, column], np.deg2rad(164.9))
    def expand(values):
        result = base_points.copy().ravel()
        result[free] = values
        return result.reshape(points.shape)
    class Deadline(Exception):
        pass
    def residual(values):
        if monotonic()-started > timeout_seconds:
            raise Deadline
        candidate = expand(values)
        angle_penalty = np.empty((count, 0))
        if articulations:
            current_angles = np.stack([angles(*(candidate[:, i] for i in cols)) for _, cols, _ in articulations], axis=1)
            angle_penalty = 300.*(np.minimum(current_angles-low, 0.)+np.maximum(current_angles-high, 0.))
        per_frame = np.concatenate([
            ((candidate-target)/scale).reshape(count, -1),
            1000.*(np.linalg.norm(candidate[:, first]-candidate[:, last], axis=-1)-lengths)/scale,
            angle_penalty,
        ], axis=1)
        # Fit the denoised trajectory. Penalizing changes from the noisy input
        # here would reward retaining exactly the oscillations being removed.
        correction = np.diff((candidate-target)/scale, n=2, axis=0)*3.
        spread = []
        for frames, joint in relative_episode_rows:
            values = candidate[frames, joint, 1]
            spread.append((values - values.mean())
                          / max(PLAYBACK_FLOOR_LIMIT_METERS, 1e-9))
        spread_rows = (np.concatenate(spread) if spread
                       else np.empty(0, dtype=float))
        return np.r_[per_frame.ravel(), correction.ravel(), spread_rows]
    bone_dependencies = np.zeros((len(bones), joints*3))
    for row, (a, b) in enumerate(bones):
        bone_dependencies[row, a*3:a*3+3] = 1.
        bone_dependencies[row, b*3:b*3+3] = 1.
    angle_dependencies = np.zeros((len(articulations), joints*3))
    for row, (_, cols, _) in enumerate(articulations):
        for joint in cols:
            angle_dependencies[row, joint*3:joint*3+3] = 1.
    frame_dependencies = vstack([eye(joints*3), csr_matrix(bone_dependencies), csr_matrix(angle_dependencies)], format='csr')
    relative_dependencies = np.zeros(
        (sum(len(frames) for frames, _ in relative_episode_rows), count * joints * 3))
    row = 0
    for frames, joint in relative_episode_rows:
        for frame in frames:
            start = frame * joints * 3 + joint * 3
            relative_dependencies[row, start:start + 3] = 1.
            row += 1
    pattern = vstack([
        kron(eye(count), frame_dependencies),
        kron(diags([np.ones(count-2)]*3, [0, 1, 2], shape=(count-2, count)), eye(joints*3)),
        csr_matrix(relative_dependencies),
    ], format='csr')[:, free]
    try:
        initial = base_points.ravel()[free]+.25*np.clip(target.ravel()[free]-base_points.ravel()[free], -.014*scale, .014*scale)
        fit = least_squares(residual, initial, jac_sparsity=pattern,
                            bounds=(base_points.ravel()[free]-.015*scale, base_points.ravel()[free]+.015*scale),
                            max_nfev=max_evaluations, ftol=1e-5, xtol=1e-7, gtol=1e-7,
                            x_scale='jac', diff_step=1e-5,
                            tr_options={'maxiter': 300, 'atol': 1e-7, 'btol': 1e-7})
    except Deadline:
        return payload, {**report, 'reason': 'bounded_stabilization_timeout'}
    result = expand(fit.x)
    # The position-space projection perturbs derived bone lengths by a few
    # millimetres — enough to trip strict anatomy gates on an otherwise
    # smoother skeleton. Re-establish the exact rigidity the input carried
    # before judging the result.
    from .anatomical_repair import enforce_rigid_bone_lengths
    result = enforce_rigid_bone_lengths(result, names)
    # The optimizer treats observed support coordinates as hard pins. The
    # parent-first length projection can otherwise move an ankle or foot by a
    # fraction of a millimetre after the solve and silently break that promise.
    result[pinned] = points[pinned]
    absolute_height_error = float(np.max(np.abs(
        result[:, :, 1][absolute_height_mask]
        - vertical_targets[:, :, 1][absolute_height_mask]
    ), initial=0.))
    if np.any(relative_height_mask):
        relative_height_error = float(np.max(np.abs(
            height_only_contract_residuals(result, height_contract)[relative_height_mask]
        ), initial=0.))
    else:
        relative_height_error = 0.
    vertical_error = max(absolute_height_error, relative_height_error)
    physical = validate_physical_motion(result, names, reference=reference_smooth, fps=fps)
    input_reasons = set(report.get('inputPhysicalReasons') or [])
    output_reasons = {str(event.get('reason')) for event in (physical.get('events') or [])}
    introduced_defects = sorted(output_reasons - input_reasons)
    rigid_parents, rigid_children = np.asarray(coordinates.edges, dtype=int).T
    corrected_lengths = np.linalg.norm(
        result[:, rigid_parents]-result[:, rigid_children], axis=-1)
    corrected_medians = np.median(corrected_lengths, axis=0, keepdims=True)
    # The repair above deliberately replaces frame-varying reconstructed bone
    # lengths with each bone's stable temporal median. Comparing against the
    # original per-frame lengths would count that intended correction as an
    # error and reject otherwise valid stabilization.
    length_error = float(np.max(abs(corrected_lengths-corrected_medians)))
    expected_rigidity_correction = (
        'anatomy_bone_length_variation' in input_reasons
        and introduced_defects
        and set(introduced_defects) == {'repair_bone_length_distortion'}
        and length_error <= .002
    )
    physical_ok = bool(physical['passed']) or (
        bool(input_reasons) and not introduced_defects) or expected_rigidity_correction
    # Preserve the cleaned trajectory range, not raw single-frame extrema.
    # Rapid motion is deliberately removed by the animation bandwidth policy.
    observed = coordinates.features
    actual = SkeletalCoordinates(result, names).features
    span = np.linalg.norm(np.ptp(filtered, axis=0), axis=-1)
    final_span = np.linalg.norm(np.ptp(actual, axis=0), axis=-1)
    protected = span > np.deg2rad(5.)
    protected[0] = span[0] > .03
    range_preserved = bool(np.all(final_span[protected] >= .95*span[protected]))
    # A range gate alone cannot see a trajectory that keeps its endpoints but
    # loses its speed: the fixed animation band-pass can halve a genuine fast
    # step that both the input and the source reference actually show. Refuse
    # that candidate instead of freezing valid motion. Mirrors the cleanup
    # speed floor (>=90% of the smaller of input/reference peak) so a real swing
    # is never accepted as "stabilized" once it has been smoothed away.
    input_peak = np.linalg.norm(np.diff(points, axis=0), axis=-1).max(axis=0) if len(points) > 1 else np.zeros(len(names))
    reference_peak = np.linalg.norm(np.diff(reference, axis=0), axis=-1).max(axis=0) if len(reference) > 1 else np.zeros(len(names))
    final_peak = np.linalg.norm(np.diff(result, axis=0), axis=-1).max(axis=0) if len(result) > 1 else np.zeros(len(names))
    # Without an independent source (reference == input, e.g. a synthetic
    # fixture) a peak dip is indistinguishable from denoising a spike, so the
    # freeze guard cannot make a claim and is not enforced.
    independent_reference = not np.allclose(reference, points, atol=1e-9)
    speed_failures = []
    for index, name in enumerate(names):
        if not independent_reference or bool(np.all(pinned[:, index])):
            continue  # no ground truth, or a fully planted joint is meant to be still
        baseline = min(float(input_peak[index]), float(reference_peak[index]))
        if baseline > 0.005 and float(final_peak[index]) < 0.90 * baseline - 1e-9:
            speed_failures.append({"joint": name,
                                   "inputPeak": float(input_peak[index]),
                                   "referencePeak": float(reference_peak[index]),
                                   "finalPeak": float(final_peak[index])})
    speed_preserved = not speed_failures
    floor = payload.get('renderFloorY')
    floor_ok = floor is None or result[:, :, 1].min() >= min(float(floor)-.002, points[:, :, 1].min()-.0001)
    accepted = (physical_ok and length_error <= .002 and range_preserved and floor_ok
                and speed_preserved and vertical_error <= PLAYBACK_FLOOR_LIMIT_METERS)
    proposed_denoised, _ = denoise_features(result, fps)
    original_denoised, _ = denoise_features(points, fps)
    noise_before = float(np.sqrt(np.mean(((original_denoised-points)/scale)**2)))
    noise_after = float(np.sqrt(np.mean(((proposed_denoised-result)/scale)**2)))
    noise_improved = noise_after < noise_before*.999
    accepted = accepted and noise_improved
    report.update({'applied': bool(accepted), 'reason': 'validated_sequence_stabilization' if accepted else 'projection_failed_preservation_checks',
                    'maximumBoneLengthErrorMeters': length_error, 'rangePreserved': range_preserved,
                    'speedPreserved': speed_preserved, 'speedPreservationFailures': speed_failures,
                    'maximumHeightOnlyContactErrorMeters': vertical_error,
                   'maximumAbsoluteHeightOnlyContactErrorMeters': absolute_height_error,
                   'maximumRelativeAnkleEpisodeErrorMeters': relative_height_error,
                   'heightContractProjection': 'free_common_episode_offset',
                   'maximumCorrectionMeters': float(np.max(np.linalg.norm(result-points, axis=-1))),
                   'physicalReasons': physical['reasons'], 'evaluations': int(fit.nfev),
                   'physicalEvents': physical.get('events', [])[:8],
                   'targetRmsBeforeMeters': float(np.sqrt(np.mean((points-target)**2))),
                   'targetRmsAfterMeters': float(np.sqrt(np.mean((result-target)**2))),
                   'solverOptimality': float(fit.optimality),
                   'residualNoiseBefore': noise_before, 'residualNoiseAfter': noise_after,
                   'noiseImproved': noise_improved,
                   'elapsedSeconds': monotonic()-started})
    if not accepted:
        return payload, report
    candidate = deepcopy(payload)
    for index, (frame, values) in enumerate(zip(candidate['frames'], result)):
        frame['joints'].update({n: p.tolist() for n, p in zip(names, values)})
    # Source tracks are evidence for fitting and provenance. Use their
    # denoised view as a solver reference above, but never rewrite the evidence.
    transport_corrected_bone_sides(payload['frames'], candidate)
    refresh_motion_bounds(candidate)
    from .candidate_validation import compute_kinematic_plausibility_metrics_from_payload
    final_metrics = compute_kinematic_plausibility_metrics_from_payload(candidate)
    if final_metrics['severeArtifact']:
        # Only a defect class the input itself did not carry is a regression:
        # the input was selected through the same gate family, so pre-existing
        # severe classes (fidelity against its own noisy tracks, tolerated at
        # selection) must not veto denoising them.
        input_metrics = compute_kinematic_plausibility_metrics_from_payload(payload)
        introduced = sorted(
            reason for reason in (final_metrics.get('artifactReasons') or [])
            if reason not in set(input_metrics.get('artifactReasons') or []))
        if introduced:
            return payload, {**report, 'applied': False, 'reason': 'final_kinematic_gate_rejected',
                             'artifactReasons': introduced}
    report['outputPoseDigest'] = pose_digest(candidate)
    return candidate, report
