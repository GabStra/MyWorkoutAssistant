"""Recompute required native material coverage on retained key and playback clocks."""
from __future__ import annotations

import math
import numpy as np

from ...contracts.articulation_limits import KEYFRAME_CONTACT_LIMIT_METERS
from ...kinematic_policy import PLAYBACK_FLOOR_LIMIT_METERS
from ...rig_coordinates import PLAYBACK_CONTACT_LIMIT_METERS
from ...rig_interpolation import INTERPOLATION


def native_material_contact_verdict(metrics, required=None, required_by_side=None):
    """Typed native material contact verdict by measurement clock and mode.

    Stationary material XYZ is a keyframe anchor (``KEYFRAME_CONTACT_LIMIT_METERS``
    = 0.5 mm). Height-only material is an observed plane on both clocks
    (``PLAYBACK_FLOOR_LIMIT_METERS`` = 2 mm). Dense playback of stationary or
    mixed material follows the playback contact contract
    (``PLAYBACK_CONTACT_LIMIT_METERS`` = 3 mm). A component is required exactly
    when it has samples or a required count; an active mode with missing
    required proof fails closed instead of passing an empty mask.

    ``required_by_side`` optionally carries per-side expected dense playback
    sample counts derived from the retained track episodes and the exact
    playback cursors. When supplied, a missing side row or an under-sampled
    side fails closed instead of being hidden by an aggregate total.
    """
    metrics = dict(metrics or {})
    required = dict(required or {})
    required_by_side = dict(required_by_side or {})

    def measure(value):
        try:
            value = float(value)
        except (TypeError, ValueError, OverflowError):
            return None
        return value if np.isfinite(value) else None

    def sample_count(value):
        try:
            return int(value or 0)
        except (TypeError, ValueError, OverflowError):
            return 0

    components = []

    def add(label, error_key, count_key, limit, *, strict, required_count=0):
        count = sample_count(metrics.get(count_key))
        error = measure(metrics.get(error_key))
        needed = max(count, int(required_count or 0))
        missing = needed > 0 and count < int(required_count or 0)
        within = (error is not None
                  and ((error < limit) if strict else (error <= limit)))
        components.append({
            'feature': label,
            'sampleCount': count,
            'requiredSampleCount': int(required_count or 0),
            'maximumErrorMeters': error,
            'limitMeters': float(limit),
            'strict': bool(strict),
            'missingProof': bool(missing),
            'passed': bool(needed <= 0 or (not missing and within)),
            'applicable': bool(needed > 0),
        })

    add('keyframe_stationary_material_xyz',
        'keyframeStationaryMaximumErrorMeters',
        'keyframeStationarySampleCount', KEYFRAME_CONTACT_LIMIT_METERS,
        strict=True,
        required_count=int(required.get('keyframeStationarySampleCount') or 0))
    add('keyframe_height_material_plane',
        'keyframeHeightMaximumErrorMeters',
        'keyframeHeightSampleCount', PLAYBACK_FLOOR_LIMIT_METERS,
        strict=False,
        required_count=int(required.get('keyframeHeightSampleCount') or 0))
    add('playback_stationary_material_xyz',
        'playbackStationaryMaximumErrorMeters',
        'playbackStationarySampleCount', PLAYBACK_CONTACT_LIMIT_METERS,
        strict=True,
        required_count=int(required.get('playbackStationarySampleCount') or 0))
    add('playback_height_material_plane',
        'playbackHeightMaximumErrorMeters',
        'playbackHeightSampleCount', PLAYBACK_FLOOR_LIMIT_METERS,
        strict=False,
        required_count=int(required.get('playbackHeightSampleCount') or 0))

    # The aggregate sample count must cover the expected dense playback
    # samples. This keeps an internally inconsistent report from satisfying
    # every per-mode row while still declaring ``sampleCount`` zero.
    required_playback_samples = (
        int(required.get('playbackStationarySampleCount') or 0)
        + int(required.get('playbackHeightSampleCount') or 0))
    if required_playback_samples > 0:
        reported = sample_count(metrics.get('sampleCount'))
        components.append({
            'feature': 'native_material_sample_count',
            'sampleCount': reported,
            'requiredSampleCount': required_playback_samples,
            'maximumErrorMeters': None,
            'limitMeters': None,
            'strict': False,
            'missingProof': reported < required_playback_samples,
            'passed': reported >= required_playback_samples,
            'applicable': True,
        })

    reported_by_side = metrics.get('bySide')
    reported_by_side = reported_by_side if isinstance(reported_by_side, dict) else {}
    keyframe_by_side = metrics.get('keyframeBySide')
    keyframe_by_side = keyframe_by_side if isinstance(keyframe_by_side, dict) else reported_by_side
    side_modes = (
        ('keyframe', 'stationary_xyz', 'keyframeStationarySampleCount',
         'keyframeStationaryMaximumErrorMeters', KEYFRAME_CONTACT_LIMIT_METERS,
         True),
        ('keyframe', 'height_plane', 'keyframeHeightSampleCount',
         'keyframeHeightMaximumErrorMeters', PLAYBACK_FLOOR_LIMIT_METERS,
         False),
        ('playback', 'stationary_xyz', 'playbackStationarySampleCount',
         'playbackStationaryMaximumErrorMeters', PLAYBACK_CONTACT_LIMIT_METERS,
         True),
        ('playback', 'height_plane', 'playbackHeightSampleCount',
         'playbackHeightMaximumErrorMeters', PLAYBACK_FLOOR_LIMIT_METERS,
         False),
    )
    for side in ('left', 'right'):
        expected = required_by_side.get(side)
        if not isinstance(expected, dict):
            continue
        for clock, label, count_key, error_key, limit, strict in side_modes:
            needed = sample_count(expected.get(count_key))
            if needed <= 0:
                continue
            row = (keyframe_by_side if clock == 'keyframe' else reported_by_side).get(side)
            row = row if isinstance(row, dict) else {}
            count = sample_count(row.get(count_key))
            error = measure(row.get(error_key))
            missing = count < needed
            within = (error is not None
                      and ((error < limit) if strict else (error <= limit)))
            components.append({
                'feature': (f'{side}_{label}' if clock == 'playback'
                            else f'{side}_{clock}_{label}'),
                'sampleCount': count,
                'requiredSampleCount': needed,
                'maximumErrorMeters': error,
                'limitMeters': float(limit),
                'strict': bool(strict),
                'missingProof': bool(missing),
                'passed': bool(not missing and within),
                'applicable': True,
            })
    failed = [row for row in components if not row['passed']]
    return {
        'available': True,
        'passed': not failed,
        'reason': (None if not failed else
                   'native_material_required_proof_missing'
                   if any(row['missingProof'] for row in failed) else
                   'native_material_typed_contact_exceeded'),
        'components': components,
    }


def native_height_material_reuse_proof(payload):
    """Require calibrated key/dense material proof for native height-only fits.

    The gate is selective: only native ``verticalOnly`` contact tracks (or the
    producer signals specific to them) are checked. Non-native and stationary
    or full-sole caches keep their previous admission behavior. Legacy payloads
    that carry the aggregate height-only flag but not the actual measured
    key/dense material proof fail closed.
    """
    try:
        report = payload.get('controlledMotionFit')
        report = report if isinstance(report, dict) else {}
        constraint = report.get('heightOnlyContactConstraint')
        constraint = constraint if isinstance(constraint, dict) else {}
        tracks = (payload.get('fixedRig') or {}).get('contactFootTracks')
        raw_material = (report.get('playback') or {}).get(
            'nativeHeightOnlyMaterialShoes')
        material = raw_material if isinstance(raw_material, dict) else {}

        def sample_count(value):
            try:
                return int(value or 0)
            except (TypeError, ValueError, OverflowError):
                return None

        def finite_number(value):
            try:
                number = float(value)
            except (TypeError, ValueError, OverflowError):
                return None
            return number if math.isfinite(number) else None

        vertical_only = bool(
            isinstance(tracks, dict) and tracks.get('version') == 2
            and any(
                str(episode.get('mode')) == 'verticalOnly'
                for side in ('left', 'right')
                for episode in ((tracks.get(side) or {}).get('episodes') or [])
                if isinstance(episode, dict)))
        native_frame_count = sample_count(
            constraint.get('nativeMaterialFrameCount'))
        applicable = bool(
            vertical_only
            or (native_frame_count is not None and native_frame_count > 0)
            or material.get('applicable') is True)
        if not applicable:
            return True
        if raw_material is not None and not isinstance(raw_material, dict):
            return False

        key_samples = sample_count(constraint.get('nativeMaterialKeySampleCount'))
        playback_samples = sample_count(
            constraint.get('nativeMaterialPlaybackSampleCount'))
        stored_samples = sample_count(material.get('storedFrameSampleCount'))
        dense_samples = sample_count(material.get('sampleCount'))
        key_error = finite_number(
            constraint.get('nativeMaterialKeyMaximumErrorMeters'))
        playback_error = finite_number(
            constraint.get('nativeMaterialPlaybackMaximumErrorMeters'))
        stored_error = finite_number(
            material.get('storedFrameMaximumErrorMeters'))
        dense_error = finite_number(material.get('maximumErrorMeters'))
        counts = (key_samples, playback_samples, stored_samples, dense_samples)
        if any(value is None for value in counts):
            return False
        return bool(
            constraint.get('nativeMaterialMeasured') is True
            and constraint.get('nativeMaterialPassed') is True
            and key_samples > 0
            and playback_samples > 0
            and stored_samples > 0
            and dense_samples > 0
            and key_error is not None
            and key_error <= PLAYBACK_FLOOR_LIMIT_METERS
            and playback_error is not None
            and playback_error <= PLAYBACK_FLOOR_LIMIT_METERS
            and stored_error is not None
            and stored_error <= PLAYBACK_FLOOR_LIMIT_METERS
            and dense_error is not None
            and dense_error <= PLAYBACK_FLOOR_LIMIT_METERS
            and material.get('available') is True
            and material.get('passed') is True)
    except Exception:
        return False


def native_typed_material_reuse_proof(payload):
    """Require persisted typed key and rendered proof before native-v2 reuse.

    Complements ``native_height_material_reuse_proof`` (heightOnly planes). The
    gate is selective on active native-v2 material: non-native caches keep
    their previous admission behavior. Any active native track requires both
    its persisted key/dense typed metrics and the rendered final-pose proof;
    green caches without that evidence fail closed and are revalidated rather
    than replaying raw-only measurements. Keyframe and rendered coverage are
    recomputed from the retained episodes instead of trusting self-attested
    counts, and the raw key proof must itself be available with per-side and
    per-mode coverage. Single-frame native tracks are rejected: the playback
    sampler cannot render them, so raw-only evidence cannot prove a usable
    artifact.
    """
    try:
        tracks = (payload.get('fixedRig') or {}).get('contactFootTracks')
        if not (isinstance(tracks, dict) and tracks.get('version') == 2):
            return True
        # Mirror the renderer's native-v2 schema validation before deriving
        # requirements: a truthy-but-non-int version or an extra top-level
        # field would fail at playback, so it must not be reused.
        if type(tracks.get('version')) is not int:
            return False
        from ...contact_sampling import validate_native_track_options
        validate_native_track_options(tracks)
        from ...contact_tracks import _validated_native_side_track
        from ...contact_interpolation import native_material_key_sample_requirements
        # A present-but-unreadable native-v2 side track must not collapse into
        # an empty key demand (which would read as "no coverage required" and
        # silently admit the cache). The shared validator owns track semantics:
        # malformed/non-finite stationary targets and invalid height-only
        # planes fail closed before required counts are derived.
        for side in ('left', 'right'):
            side_track = tracks.get(side)
            if side_track is None:
                continue
            active = side_track.get('active') if isinstance(side_track, dict) else None
            if not isinstance(active, (list, tuple)):
                return False
            try:
                _validated_native_side_track(side_track, len(active), side)
            except (KeyError, TypeError, ValueError, IndexError):
                return False
        if not native_material_tracks_active(tracks):
            return True
        required = native_material_key_sample_requirements(tracks)
        if sum(int(value or 0) for value in required.values()) <= 0:
            return False
        required_by_side = native_material_key_sample_requirements_by_side(
            tracks)
        if not required_by_side:
            return False
        for key, total in required.items():
            if sum(int(row.get(key) or 0)
                   for row in required_by_side.values()) != int(total or 0):
                return False
        report = payload.get('controlledMotionFit')
        report = report if isinstance(report, dict) else {}
        evidence = report.get('contactConstraintEvidence')
        if not isinstance(evidence, dict):
            return False
        if (evidence.get('nativeMaterialActive') is not True
                or evidence.get('nativeMaterialEvaluated') is not True):
            return False
        metrics = evidence.get('nativeMaterialPlayback')
        if not isinstance(metrics, dict):
            return False
        if metrics.get('available') is not True:
            return False
        # Recompute the verdict from persisted metrics against the required key
        # sample counts of the retained tracks, including per-side coverage; a
        # stale, aggregate-only or empty-mask proof cannot self-attest.
        verdict = native_material_contact_verdict(
            metrics, required=required, required_by_side=required_by_side)
        if not (verdict['available'] is True and verdict['passed'] is True):
            return False
        # Reconstruct the same quarter-frame playback clock the renderer and
        # the fresh fit consume, then derive expected dense coverage from the
        # retained episodes per mode and side. A malformed report with
        # available=True/sampleCount=0 cannot pass an empty requirement.
        frame_count = native_material_track_frame_count(tracks)
        if frame_count is None or frame_count < 2:
            return False
        # The retained side-track clock must match every serialized clock the
        # renderer compares against: fixedRig.coordinates, top-level frames and
        # materialFrames.referenceCoordinates. This makes reuse admit only
        # payloads that playback can actually sample.
        clock_lengths = native_material_serialized_clock_lengths(payload)
        if clock_lengths is None or any(
                length != frame_count for length in clock_lengths):
            return False
        # Playback interprets the loop flag with ``bool``; reuse must use the
        # same semantics (e.g. ``enabled=1`` is cyclic) or it validates a
        # different clock than the renderer.
        cyclic = bool((payload.get('loop') or {}).get('enabled'))
        cursors = native_material_dense_playback_cursors(
            frame_count, cyclic=cyclic)
        if cursors is None or cursors.size == 0:
            return False
        playback_required, playback_by_side = (
            native_material_playback_sample_requirements(
                tracks, cursors, cyclic=cyclic))
        if sum(int(value or 0) for value in playback_required.values()) <= 0:
            return False
        # Dense active native material requires the rendered final-pose proof
        # on reuse. A legacy report that carries only the raw pre-contact-IK
        # measurement must fail closed and be revalidated; the marker is not an
        # opt-in escape hatch.
        rendered = evidence.get('nativeMaterialRenderedPlayback')
        if (evidence.get('nativeMaterialRenderedEvaluated') is not True
                or not isinstance(rendered, dict)
                or rendered.get('available') is not True):
            return False
        rendered_verdict = native_material_contact_verdict(
            rendered, required=playback_required,
            required_by_side=playback_by_side)
        return bool(rendered_verdict['available'] is True
                    and rendered_verdict['passed'] is True)
    except Exception:
        return False


def native_material_tracks_active(tracks):
    return bool(isinstance(tracks, dict) and tracks.get('version') == 2
                and any(np.any((tracks.get(side) or {}).get('active', ()))
                        for side in ('left', 'right')))


def native_material_playback_sample_requirements(tracks, cursors, *, cyclic):
    """Expected dense playback samples by material mode and side.

    The rendered-pose proof owns the quarter-frame playback clock, and its
    required coverage depends on where episodes are active in that clock. This
    asks the production residual sampler for the exact query selection
    (episode boundaries, contact identity, interpolation envelope and exact-key
    exclusion) using neutral geometry, so expected counts cannot drift from
    the metrics they validate. Neutral points only avoid material-frame
    degeneracy; the returned counts do not depend on their values.
    """
    required = {'playbackStationarySampleCount': 0,
                'playbackHeightSampleCount': 0}
    by_side = {}
    if not (isinstance(tracks, dict) and tracks.get('version') == 2):
        return required, by_side
    positions = np.asarray(cursors, dtype=float).reshape(-1)
    if positions.size == 0:
        return required, by_side
    if not np.isfinite(positions).all():
        raise ValueError('native material playback cursors are malformed')
    sides = [side for side in ('left', 'right') if side in tracks]
    if not sides:
        return required, by_side
    names = [f'{side}_{part}' for side in sides for part in ('ankle', 'foot')]
    offsets = np.zeros((len(names), 3), dtype=float)
    points = np.zeros((len(positions), len(names), 3), dtype=float)
    for index in range(0, len(names), 2):
        offsets[index + 1] = [0., 0., .1]
        points[:, index + 1] = [.1, 0., 0.]
    from ...contact_interpolation import native_material_playback_residuals
    _, metrics = native_material_playback_residuals(
        points, names, offsets, tracks, positions, wrap=cyclic,
        interpolation=INTERPOLATION, return_metrics=True)
    for key in required:
        required[key] = int(metrics.get(key) or 0)
    for side, row in (metrics.get('bySide') or {}).items():
        if not isinstance(row, dict):
            continue
        by_side[side] = {key: int(row.get(key) or 0) for key in required}
    return required, by_side


def native_material_dense_playback_cursors(frame_count, *, cyclic):
    """Renderer quarter-frame clock, or ``None`` when playback cannot sample.

    The native contact sampler rejects rigs with fewer than two frames, so a
    single-frame native material track has no supported dense playback clock
    at all (cyclic or not). Callers must fail closed instead of measuring an
    empty or unsupported clock.
    """
    if int(frame_count) < 2:
        return None
    interval_count = int(frame_count) if cyclic else int(frame_count) - 1
    return (np.arange(interval_count)[:, None]
            + np.array([.25, .5, .75])).ravel()


def native_material_track_frame_count(tracks):
    """Shared native-v2 side-track frame count, or ``None`` when inconsistent."""
    counts = {
        side: len((tracks.get(side) or {}).get('active') or ())
        for side in ('left', 'right')
        if isinstance(tracks.get(side), dict)}
    if not counts:
        return None
    unique = set(counts.values())
    if len(unique) != 1:
        return None
    return next(iter(unique))


def native_material_serialized_clock_lengths(payload):
    """Serialized frame clocks a native-v2 artifact must share, or ``None``.

    Playback validates a native side track against ``fixedRig.coordinates`` and
    rejects a payload whose ``frames`` or ``materialFrames`` clock differs. Reuse
    must enforce the same identities from the real artifact instead of deriving
    the clock only from the side-track ``active`` lengths, otherwise a corrupt
    cache can be admitted and then crash the renderer. Missing optional clocks
    are skipped, but a present malformed or empty clock yields ``None`` so the
    caller fails closed rather than bypassing the proof.
    """
    if not isinstance(payload, dict):
        return None
    clock_types = (list, tuple, np.ndarray)
    lengths = []
    fixed_rig = payload.get('fixedRig')
    if isinstance(fixed_rig, dict):
        if 'coordinates' in fixed_rig:
            coordinates = fixed_rig.get('coordinates')
            if not isinstance(coordinates, clock_types):
                return None
            lengths.append(len(coordinates))
        if 'materialFrames' in fixed_rig:
            material = fixed_rig.get('materialFrames')
            if not isinstance(material, dict) or 'referenceCoordinates' not in material:
                return None
            reference = material.get('referenceCoordinates')
            if not isinstance(reference, clock_types):
                return None
            lengths.append(len(reference))
    if 'frames' in payload:
        frames = payload.get('frames')
        if not isinstance(frames, clock_types):
            return None
        lengths.append(len(frames))
    return lengths


def native_material_key_sample_requirements_by_side(tracks):
    """Per-side exact-key counts using the shared episode-key ownership.

    ``native_material_key_sample_requirements`` owns the aggregate contract;
    this walks the same validated tracks and episode map so per-side coverage
    cannot drift from the aggregate demand it is checked against.
    """
    required_by_side = {}
    if not (isinstance(tracks, dict) and tracks.get('version') == 2):
        return required_by_side
    from ...contact_sampling import _native_episode_by_frame
    from ...contact_tracks import _validated_native_side_track
    for side in ('left', 'right'):
        track = tracks.get(side)
        if not isinstance(track, dict):
            continue
        try:
            active, _, _, _ = _validated_native_side_track(
                track, len(track.get('active', ())), side)
        except (KeyError, TypeError, ValueError, IndexError):
            continue
        episode_by_frame = _native_episode_by_frame(track)
        counts = {'keyframeStationarySampleCount': 0,
                  'keyframeHeightSampleCount': 0}
        for frame in np.flatnonzero(active):
            episode = episode_by_frame.get(int(frame))
            if episode is None:
                continue
            mode = str(episode.get('mode'))
            if mode == 'stationary':
                counts['keyframeStationarySampleCount'] += 1
            elif mode == 'verticalOnly':
                counts['keyframeHeightSampleCount'] += 1
        required_by_side[side] = counts
    return required_by_side
