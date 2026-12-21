"""Measure source-relative articulation changes during support initialization."""
from __future__ import annotations

import numpy as np

from ...anatomy_constraints import ARTICULATIONS, angles
from ...contracts.articulation_limits import SUPPORT_ARTICULATION_MINIMUM_PRESERVED_RATIO
from ..anatomy.frame_basis import frame_basis
from ..anatomy.motion_geometry import body_orientation_axes
from .foot_observations import _source_foot_ray_fit_evidence


def support_foot_direction_changes(reference, candidate, names, direction_authority=None,
                                   heading_authority=None):
    """Body-local source foot-direction differences with constituent authority.

    ``heading_authority`` optionally narrows the heading component only. A
    reconstructed ankle-to-foot heading does not independently observe yaw, so
    frames whose heading is owned by observed camera rays keep their measured
    ray constraint instead of also being scored against the reconstructed 3D
    direction. Pitch authority is unchanged.
    """
    source, corrected = np.asarray(reference), np.asarray(candidate)
    result = {}
    for side in ('left', 'right'):
        ankle, foot = side+'_ankle', side+'_foot'
        if ankle not in names or foot not in names:
            continue
        source_axes = body_orientation_axes(source, names)
        corrected_axes = body_orientation_axes(corrected, names)
        if source_axes.shape != corrected_axes.shape or source_axes.shape[1] < 2:
            continue
        source_basis = frame_basis(source_axes[:, 1], source_axes[:, 0])
        corrected_basis = frame_basis(corrected_axes[:, 1], corrected_axes[:, 0])
        source_vector = source[:, names.index(foot)]-source[:, names.index(ankle)]
        corrected_vector = corrected[:, names.index(foot)]-corrected[:, names.index(ankle)]
        source_local = np.einsum('fji,fj->fi', source_basis, source_vector)
        corrected_local = np.einsum('fji,fj->fi', corrected_basis, corrected_vector)
        qualified = (np.ones(len(source), dtype=bool) if direction_authority is None else
                     np.all(np.asarray(direction_authority)[:, [names.index(ankle), names.index(foot)]], axis=1))
        heading_qualified = qualified
        if heading_authority is not None:
            mask = np.asarray((heading_authority or {}).get(
                side, np.zeros(len(source), dtype=bool)), dtype=bool)
            if mask.shape != qualified.shape:
                raise ValueError(f'{side} heading authority mask must match frames')
            heading_qualified = qualified & mask
        source_heading = np.arctan2(source_local[:, 2], source_local[:, 0])
        corrected_heading = np.arctan2(corrected_local[:, 2], corrected_local[:, 0])
        heading = np.abs(np.arctan2(np.sin(corrected_heading-source_heading),
                                    np.cos(corrected_heading-source_heading)))
        source_pitch = np.arctan2(source_local[:, 1], np.linalg.norm(source_local[:, [0, 2]], axis=1))
        corrected_pitch = np.arctan2(corrected_local[:, 1], np.linalg.norm(corrected_local[:, [0, 2]], axis=1))
        result[side] = {'headingDeltaRadians': heading,
                        'pitchDeltaRadians': np.abs(corrected_pitch-source_pitch),
                        'qualifiedMask': qualified,
                        'headingQualifiedMask': heading_qualified}
    return result


def support_initialization_articulation_regressions(
        reference, candidate, names, *, fps=30., ankle_excursion_masks=None,
        ankle_evidence_masks=None, direction_authority=None,
        foot_pitch_authority_mask_by_side=None, source_projection_constraint=None):
    """Reject support initialization that changes qualified leg/foot evidence.

    Ankle-to-foot world vectors from reconstructed joints do not independently
    observe yaw. Use the retained camera projection for heading, and only use
    source-conditioned pitch rows on their qualified observation mask.
    """
    source = np.asarray(reference, dtype=float)
    corrected = np.asarray(candidate, dtype=float)
    if source.shape != corrected.shape or source.ndim != 3 or source.shape[1:] != (len(names), 3):
        return [{'feature': 'shape', 'reason': 'incompatible_support_articulation'}]
    if not np.isfinite(source).all() or not np.isfinite(corrected).all():
        return [{'feature': 'coordinates', 'reason': 'nonfinite_support_articulation'}]

    regressions = []
    for label, a, b, c, tolerance in ARTICULATIONS:
        if not label.endswith(('_knee', '_ankle')) or not {a, b, c}.issubset(names):
            continue
        indices = [names.index(joint) for joint in (a, b, c)]
        delta = np.abs(angles(*(corrected[:, index] for index in indices))
                       - angles(*(source[:, index] for index in indices)))
        if label.endswith('_ankle') and foot_pitch_authority_mask_by_side is not None:
            # Reconstructed ankle-to-foot vectors do not observe the foot
            # direction (see docstring); the ankle angle is source evidence only
            # on rows where the foot direction is actually observed.
            side_name = label.split('_', 1)[0]
            observed = np.asarray(
                (foot_pitch_authority_mask_by_side or {}).get(side_name, np.zeros(len(source))),
                dtype=bool)
            if observed.shape == delta.shape:
                delta = delta[observed]
        percentile = float(np.percentile(np.rad2deg(delta), 95)) if delta.size else 0.
        if percentile > tolerance:
            regressions.append({
                'feature': label, 'p95ChangeDegrees': percentile,
                'toleranceDegrees': float(tolerance),
            })
        source_angles = angles(*(source[:, index] for index in indices))
        corrected_angles = angles(*(corrected[:, index] for index in indices))
        side = label.split('_', 1)[0]
        episode_mask = (ankle_excursion_masks or {}).get(side) if label.endswith('_ankle') else None
        if episode_mask is not None:
            episode_mask = np.asarray(episode_mask, dtype=bool)
            evidence_mask = np.asarray(
                (ankle_evidence_masks or {}).get(side, np.ones(len(source), dtype=bool)),
                dtype=bool)
            if episode_mask.shape != (len(source),):
                regressions.append({
                    'feature': f'{label}_excursion',
                    'reason': 'incompatible_full_sole_excursion_mask',
                })
                continue
            if evidence_mask.shape != (len(source),):
                regressions.append({
                    'feature': f'{label}_excursion',
                    'reason': 'incompatible_source_evidence_mask',
                })
                continue
            for authority, intervals in (
                    ('full_sole', episode_mask & evidence_mask),
                    ('raw_contact_state', ~episode_mask & evidence_mask)):
                edges = np.diff(np.r_[False, intervals, False].astype(np.int8))
                for start, stop in zip(np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)):
                    source_range = float(np.ptp(source_angles[start:stop]))
                    if source_range <= np.deg2rad(20.):
                        continue
                    range_ratio = float(np.ptp(corrected_angles[start:stop]) / source_range)
                    if not support_joint_range_preserved({label: range_ratio}):
                        regressions.append({
                            'feature': f'{label}_{authority}_episode_excursion',
                            'startFrame': int(start), 'endFrame': int(stop - 1),
                            'preservedRatio': range_ratio,
                            'minimumPreservedRatio': SUPPORT_ARTICULATION_MINIMUM_PRESERVED_RATIO,
                        })
        else:
            source_range = float(np.ptp(source_angles))
            if source_range > np.deg2rad(20.):
                range_ratio = float(np.ptp(corrected_angles) / source_range)
                if not support_joint_range_preserved({label: range_ratio}):
                    regressions.append({
                        'feature': f'{label}_excursion',
                        'preservedRatio': range_ratio,
                        'minimumPreservedRatio': SUPPORT_ARTICULATION_MINIMUM_PRESERVED_RATIO,
                    })

    from ...anatomy_constraints import hinge_direction_events
    regressions.extend(
        {**event, 'feature': event['joint'] + '_bend_direction'}
        for event in hinge_direction_events(corrected, names, source, fps=fps, direction_authority=direction_authority)
        if event['joint'].endswith('_knee'))

    for side, changes in support_foot_direction_changes(
            source, corrected, names, direction_authority).items():
        pitch_authority = np.asarray(
            (foot_pitch_authority_mask_by_side or {}).get(side, np.zeros(len(source))),
            dtype=bool)
        if pitch_authority.shape != (len(source),):
            regressions.append({
                'feature': f'{side}_heel_pitch',
                'reason': 'incompatible_qualified_pitch_authority',
            })
            continue
        tolerance = next(tolerance for label, _, _, _, tolerance in ARTICULATIONS
                         if label == side+'_ankle')
        if np.any(pitch_authority):
            change = float(np.percentile(
                np.rad2deg(changes['pitchDeltaRadians'][pitch_authority]), 95))
            if change > tolerance:
                regressions.append({'feature': side+'_heel_pitch', 'p95ChangeDegrees': change,
                                    'toleranceDegrees': float(tolerance)})
    if source_projection_constraint is not None:
        camera_heading = _source_foot_ray_fit_evidence(corrected, source_projection_constraint)
        regressions.extend(_source_foot_ray_heading_regressions(camera_heading))
    return regressions


def support_joint_range_preserved(articulation_ratios):
    """Under body support, jointRange is articulation excursion only.

    World-space spans also encode torso placement/orientation that observed
    support is allowed to correct, so they must not AND with articulation.
    """
    return (all(ratio >= SUPPORT_ARTICULATION_MINIMUM_PRESERVED_RATIO
                for ratio in articulation_ratios.values())
            if articulation_ratios else True)


def _source_foot_ray_heading_regressions(evidence):
    """Return only failures from observed, source-clock camera-ray heading rows."""
    if (not isinstance(evidence, dict) or not evidence.get('gateApplied')
            or evidence.get('passed') is not False):
        return []
    regressions = list(evidence.get('regressions') or [])
    if regressions:
        return regressions
    return [{'feature': 'source_camera_foot_heading',
             'reason': evidence.get('reason') or 'observed_camera_heading_unresolved'}]
