"""Refresh serialized native foot tracks against the current rig coordinates."""


def _refresh_native_foot_contact_tracks(rig, coordinates, tracks, evidence):
    """Serialize the same episode-bound material axes used by support checks."""
    from ...surface_binding import _native_side_axes_for_coordinates
    bound_evidence = {**(evidence or {}), '_nativeFootMaterialTracks': tracks}
    side_axes = _native_side_axes_for_coordinates(rig, coordinates, bound_evidence)
    expected_sides = {side for side in ('left', 'right') if side in tracks}
    if side_axes is None or not expected_sides.issubset(side_axes):
        raise ValueError('native material side-axis binding is unavailable')
    from ...contact_interpolation import refresh_contact_foot_tracks
    return refresh_contact_foot_tracks(
        rig, rig.decode(coordinates), tracks, side_axes=side_axes)
