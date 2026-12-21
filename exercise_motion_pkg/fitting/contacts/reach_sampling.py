"""Pre-repair reach measurement on the native playback geometry."""
from __future__ import annotations

import numpy as np

from ...rig_coordinates import decode_rig
from ...rig_sampling import sample_rig_pose_coordinates


def sample_contact_reach_margins(rig, cursors, *, wrap=False):
    """Signed pre-repair reach distances and coverage of native unprotected IK.

    Use the same socket-projected FK, material interpolation and contact target
    as playback. Uncovered rows (keys, release, protected chains) are not a
    reach certificate and must retain their normal production checks.
    """
    from ...contact_sampling import _sample_native_material_contact_tracks

    cursors = np.asarray(cursors, dtype=float)
    if (rig.get('contactFootTracks') or {}).get('version') != 2:
        return (np.zeros((len(cursors), 2, 2)),
                np.zeros((len(cursors), 2), dtype=bool))
    coordinates = sample_rig_pose_coordinates(rig, cursors, wrap=wrap)
    return _sample_native_material_contact_tracks(
        rig, cursors, decode_rig(rig, coordinates), wrap=wrap, preserve_keys=True,
        native_foot_geometry=rig.get('_nativeFootGeometryForSampling'),
        foot_scale=rig.get('_nativeFootScaleForSampling'),
        measure_unprotected_reach=True, signed_reach_margins=True,
        sampled_coordinates=coordinates)
