"""Bounded support-relative trajectory proposals with explicit source authority.

This module creates a candidate only; source validity, collision and production
playback checks remain the caller's responsibility.
"""

import numpy as np


def preserve_support_relative_axis(reference, stabilized, *, root_index,
                                   support_indices, chains, axis, max_shift,
                                   supported_mask=None, source_confidence=None,
                                   boundary_frames=0, confidence_threshold=1.0):
    """Restore an explicitly chosen support-relative axis while keeping anchors fixed.

    ``chains`` contains (proximal, bend, distal) two-link chains ending at a
    supplied support. The reference and candidate must share one verified clock
    and coordinate frame. A constant reference offset is ignored so the result
    preserves the candidate's initial placement. Unreachable or excessive
    proposals fail rather than changing supports or stretching bones.
    """
    ref = np.asarray(reference, dtype=float)
    pose = np.asarray(stabilized, dtype=float)
    if ref.ndim != 3 or ref.shape != pose.shape or ref.shape[-1] != 3 or not len(ref):
        raise ValueError('reference and candidate must share a nonempty frame/joint clock')
    if not np.isfinite(ref).all() or not np.isfinite(pose).all():
        raise ValueError('motion coordinates must be finite')
    direction = np.asarray(axis, dtype=float)
    if direction.shape != (3,) or not np.isfinite(direction).all() or np.linalg.norm(direction) < 1e-12:
        raise ValueError('axis must be a finite nonzero 3-vector')
    direction = direction / np.linalg.norm(direction)
    n = pose.shape[1]
    supports = tuple(int(i) for i in support_indices)
    links = tuple(tuple(int(i) for i in chain) for chain in chains)
    if not supports or len(set(supports)) != len(supports) or not 0 <= root_index < n:
        raise ValueError('root and distinct support indices are required')
    if any(i < 0 or i >= n for i in supports) or root_index in supports:
        raise ValueError('support indices must be valid and distinct from root')
    if not links or any(len(c) != 3 or len(set(c)) != 3 or any(i < 0 or i >= n for i in c)
                        or c[2] not in supports or c[0] in supports or c[1] in supports for c in links):
        raise ValueError('each two-link chain must terminate at an explicit support')
    if not np.isfinite(max_shift) or max_shift < 0:
        raise ValueError('max_shift must be finite and nonnegative')
    if boundary_frames < 0 or int(boundary_frames) != boundary_frames:
        raise ValueError('boundary_frames must be a nonnegative integer')
    if not 0 <= confidence_threshold <= 1:
        raise ValueError('confidence_threshold must be in [0, 1]')
    active = (np.ones(len(pose), dtype=bool) if supported_mask is None
              else np.asarray(supported_mask, dtype=bool))
    confidence = (np.ones(len(pose), dtype=float) if source_confidence is None
                  else np.asarray(source_confidence, dtype=float))
    if active.shape != (len(pose),) or confidence.shape != (len(pose),):
        raise ValueError('support and confidence must match the frame clock')
    if not np.isfinite(confidence).all() or np.any((confidence < 0) | (confidence > 1)):
        raise ValueError('source confidence must be finite and in [0, 1]')
    if np.any(active & (confidence < confidence_threshold)):
        raise ValueError('supported interval lacks required source confidence')
    if not np.any(active):
        raise ValueError('no supported frames were explicitly identified')
    ref_path = (ref[:, root_index] - ref[:, supports].mean(axis=1)) @ direction
    current_path = (pose[:, root_index] - pose[:, supports].mean(axis=1)) @ direction
    difference = ref_path - current_path
    correction = np.zeros(len(pose), dtype=float)
    edges = np.diff(np.r_[False, active, False].astype(int))
    starts, ends = np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)
    # Each support episode has its own placement. Changes before a plant, or
    # during a preceding plant, must not become corrections to the next one.
    for start, end in zip(starts, ends):
        correction[start:end] = difference[start:end] - difference[start]
    # Taper correction at the edge of each explicit support episode. This
    # avoids a discontinuity without treating unsupported frames as anchors.
    if boundary_frames:
        for start, end in zip(starts, ends):
            width = min(int(boundary_frames), end - start)
            if width:
                # The first/last active sample must be exactly unchanged so
                # the proposal joins inactive frames without a position jump.
                # Smoothstep also gives a zero correction slope at the edge.
                phase = np.linspace(0.0, 1.0, width) if width > 1 else np.zeros(1)
                taper = phase * phase * (3 - 2 * phase)
                correction[start:start + width] *= taper
                correction[end - width:end] *= taper[::-1]
    if np.max(np.abs(correction)) > max_shift + 1e-12:
        raise ValueError('required axis correction exceeds the authorized bound')
    result = pose + correction[:, None, None] * direction
    result[:, supports] = pose[:, supports]
    for proximal, bend, distal in links:
        # Unchanged frames need no IK and may legitimately be fully extended.
        changed = np.abs(correction) > 1e-12
        if not np.any(changed):
            break
        a, b, c = pose[changed, proximal], pose[changed, bend], pose[changed, distal]
        new_a = result[changed, proximal]
        l1 = np.linalg.norm(b - a, axis=1)
        l2 = np.linalg.norm(c - b, axis=1)
        delta = c - new_a
        distance = np.linalg.norm(delta, axis=1)
        if np.any((distance < 1e-12) | (distance >= l1 + l2) | (distance <= np.abs(l1 - l2))):
            raise ValueError('support-relative correction makes a limb unreachable')
        unit = delta / distance[:, None]
        axial = (l1*l1 - l2*l2 + distance*distance) / (2*distance)
        center = new_a + axial[:, None]*unit
        radial = b - center
        radial -= np.sum(radial*unit, axis=1)[:, None]*unit
        radial_length = np.linalg.norm(radial, axis=1)
        if np.any(radial_length < 1e-12):
            raise ValueError('support-relative correction has an ambiguous bend plane')
        height = np.sqrt(np.maximum(l1*l1 - axial*axial, 0.0))
        result[changed, bend] = center + radial * (height / radial_length)[:, None]
    return result, {'maxShift': float(np.max(np.abs(correction))),
                    'startShift': float(correction[0]),
                    'endShift': float(correction[-1]),
                    'referenceRange': float(np.ptp(ref_path)),
                    'beforeRange': float(np.ptp(current_path)),
                    'afterRange': float(np.ptp((result[:, root_index] - result[:, supports].mean(axis=1)) @ direction)),
                    'activeFrames': int(active.sum()),
                    'sourceConfidenceMinimum': float(confidence[active].min())}


def support_relative_excursion_metrics(reference, candidate, *, root_index,
                                       support_indices, axis, supported_mask):
    """Measure preservation of the full sampled excursion on explicit episodes.

    This is deliberately a diagnostic metric, not a contact or acceptance gate.
    It reports excursion amplitude and the candidate/reference phase error at
    each original sample, avoiding peak-index-only comparisons that can jump
    between near-tied extrema.
    """
    ref = np.asarray(reference, dtype=float)
    pose = np.asarray(candidate, dtype=float)
    active = np.asarray(supported_mask, dtype=bool)
    direction = np.asarray(axis, dtype=float)
    supports = tuple(int(i) for i in support_indices)
    if (ref.ndim != 3 or ref.shape != pose.shape or ref.shape[-1] != 3
            or active.shape != (len(ref),) or not np.isfinite(ref).all()
            or not np.isfinite(pose).all() or not np.isfinite(direction).all()
            or direction.shape != (3,) or np.linalg.norm(direction) < 1e-12
            or not supports or any(i < 0 or i >= ref.shape[1] for i in supports)
            or not 0 <= root_index < ref.shape[1]):
        raise ValueError('finite motions, axis, supports and mask must share a valid clock')
    direction = direction / np.linalg.norm(direction)
    ref_path = (ref[:, root_index] - ref[:, supports].mean(axis=1)) @ direction
    pose_path = (pose[:, root_index] - pose[:, supports].mean(axis=1)) @ direction
    edges = np.diff(np.r_[False, active, False].astype(int))
    starts, ends = np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)
    episodes = []
    for start, end in zip(starts, ends):
        source = ref_path[start:end]
        result = pose_path[start:end]
        episodes.append({
            'startFrame': int(start),
            'endFrameExclusive': int(end),
            'referenceRange': float(np.ptp(source)),
            'candidateRange': float(np.ptp(result)),
            'rangeError': float(np.ptp(result) - np.ptp(source)),
            'maxSameFrameError': float(np.max(np.abs(result - source))),
        })
    return {'episodes': episodes,
            'maxSameFrameError': max((e['maxSameFrameError'] for e in episodes), default=0.0)}
