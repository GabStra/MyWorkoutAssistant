"""Construct the shoe shell and measure its motion relative to the floor."""
from __future__ import annotations

import numpy as np

from .shoe_surface import _native_shoe_vertices, material_foot_points, shoe_vertices


# The visible foot shell is a display decision independent of the stored
# physical profile version. Older valid profiles keep their own cage (sole
# contact and material bindings), but they render the approved shared shell.
DISPLAY_FOOT_PROFILE_VERSION = 4


# How far the visible foot seat sits above (or below) the fixed skeletal ankle
# centre, as a fraction of the shared ankle-joint radius. The shin end stops
# 0.40r above the centre. A small negative lift parks the flat instep facet just
# below the joint equator so the shared ball reads as a rounded ankle on top of
# the foot instead of a narrow sliver, while the body still rises from the sole
# to a fuller low-poly volume (not the old 0.40r-below blade).
_FOOT_CROWN_ANKLE_RADIUS_LIFT = .15

_SHELL_FRACTIONS = (.30, .65, 1., 1.32, 1.65, 2., 2.35, 2.7, 3.)


def _catmull_rom(p0, p1, p2, p3, t):
    t2 = t * t
    t3 = t2 * t
    return .5 * (2. * p1 + (-p0 + p2) * t
                 + (2. * p0 - 5. * p1 + 4. * p2 - p3) * t2
                 + (-p0 + 3. * p1 - 3. * p2 + p3) * t3)


def _blunt_shell_cap(ring):
    """Chamfer a sampled ring's upper facets while keeping the sole broad."""
    center = np.mean(ring, axis=-2, keepdims=True)
    cap = center + (ring - center) * .82
    cap[..., 5, :] = ring[..., 5, :]
    cap[..., 6, :] = ring[..., 6, :]
    return cap


def display_foot_profile_version(profile):
    """Version used only for the visible shell.

    A valid native geometry without a stored profile uses the approved display
    shell too: absence of producer width metadata is not permission to show the
    old upper. Reading a valid older profile never migrates it either: the
    physical cage keeps its stored version so sole contact and material
    bindings stay unchanged, while the display volume uses the approved shell.
    An explicitly invalid profile keeps the legacy display safely.
    """
    if profile is None:
        return DISPLAY_FOOT_PROFILE_VERSION
    version = profile.get('version') if isinstance(profile, dict) else None
    if type(version) is not int or version < 1:
        return 0
    return max(version, DISPLAY_FOOT_PROFILE_VERSION)


def native_foot_shell_vertices(ankle, toe, side, foot_scale, native_geometry,
                               ankle_radius=None):
    """Renderer shell: the displayed bare-foot volume, decoupled from contact.

    The physical 26-vertex cage (``_native_shoe_vertices``) remains the sole
    contact and material-binding authority. For profile v4, and for valid
    native geometry without a stored profile, the display volume is rebuilt
    with its own rounded/faceted stations: a wide rounded heel, a domed instep
    with one flat top facet and a blunt toe. Only vertices 5/6 of each display
    station sit on the measured contact polyline, so the displayed sole stays
    on the physical contact line while the visible shape is free.
    """
    cage = _native_shoe_vertices(ankle, toe, side, foot_scale, native_geometry)
    profile = (native_geometry or {}).get('footProfile')
    if display_foot_profile_version(profile) < DISPLAY_FOOT_PROFILE_VERSION:
        return _catmull_foot_shell(cage)
    ankle = np.asarray(ankle, dtype=float)
    toe = np.asarray(toe, dtype=float)
    side = np.asarray(side, dtype=float)
    rings = (cage[0:8], cage[8:16], cage[16:24])
    centers = np.stack([(ring[5] + ring[6]) * .5 for ring in rings])
    sole_vector = centers[2] - centers[0]
    sole_length = np.linalg.norm(sole_vector)
    sole_forward = sole_vector / max(sole_length, 1e-12)
    bone = toe - ankle
    foot_forward = bone / max(np.linalg.norm(bone), 1e-12)
    foot_lateral = side - foot_forward * np.dot(side, foot_forward)
    foot_lateral /= max(np.linalg.norm(foot_lateral), 1e-12)
    foot_up = np.cross(foot_lateral, foot_forward)
    # Mirror the JS/Kotlin frame: the displayed side is the already-projected
    # foot lateral re-projected onto the measured sole direction.
    sole_side = foot_lateral - sole_forward * np.dot(foot_lateral, sole_forward)
    sole_side /= max(np.linalg.norm(sole_side), 1e-12)
    sole_up = np.cross(sole_side, sole_forward)
    if np.dot(sole_up, foot_up) < 0.:
        sole_up = -sole_up
    ankle_height = max(0.001, float(np.dot(ankle - centers[0], sole_up)))
    ankle_lateral = float(np.dot(ankle - centers[0], sole_side))
    factor = np.linalg.norm(bone) / float(native_geometry['ankleToFootJointLengthMeters'])
    half_width = (factor * .5 * float(profile['widthMeters'])
                  if profile else max(np.linalg.norm(bone) * .26, foot_scale * .15))
    radius = (float(ankle_radius) if ankle_radius is not None
              else half_width * .72)
    ankle_fraction = float(np.dot(ankle - centers[0], sole_forward)) / sole_length
    # One outward upper profile; the ankle intersects its rear slope directly.
    # Constrain the profile's scale, never carve a local joint depression.
    def crown_profile(fraction):
        # A broader rear arc retains heel volume behind the ankle without
        # introducing a concave socket or changing the measured sole.
        arc_length = .95 if fraction < .60 else .64
        return max(.08, 1. - .75 * ((fraction - .60) / arc_length) ** 2)

    crown_height = min(max(sole_length * .30, half_width * 1.65),
                       (ankle_height + radius * .15) / crown_profile(ankle_fraction))
    # Sample the convex crown at the joint and apex as well as width stations.
    # Sole vertices 5/6 remain on the measured contact polyline.
    stations = ((0.00, .85), (.10, .94), (.28, .97), (.48, .99),
                (.66, 1.0), (.82, .96), (.94, .80), (1.00, .55))
    for sample_fraction in (ankle_fraction, .60):
        if 0.0 < sample_fraction < 1.0 and all(abs(s[0] - sample_fraction) > 1e-6 for s in stations):
            width_at = float(np.interp(
                sample_fraction, [s[0] for s in stations], [s[1] for s in stations]))
            stations = sorted((*stations, (sample_fraction, width_at)))
    # Twelve-point rounded cross-section in one consistent perimeter loop, with
    # indices 5/6 the authoritative sole contact pair. A single broad top facet
    # replaces the former twin peaks that read as a jagged upper.
    section = ((-.22, 1.0), (-.55, .94), (-.82, .78), (-1., .50),
               (-.94, .20), (-.45, 0.), (.45, 0.), (.94, .20),
               (1., .50), (.82, .78), (.55, .94), (.22, 1.0))
    sole_left = np.stack([ring[5] for ring in rings])
    sole_right = np.stack([ring[6] for ring in rings])
    sole_floor = min(sole_left[:, 1].min(), sole_right[:, 1].min())

    def knot(values, fraction):
        if fraction <= .6:
            return values[0] + (values[1] - values[0]) * (fraction / .6)
        return values[1] + (values[2] - values[1]) * ((fraction - .6) / .4)

    display = []
    for fraction, width_scale in stations:
        center = knot(centers, fraction) + sole_side * ankle_lateral
        # The contact edge must stay inside the upper outline. Otherwise a
        # narrow terminal ring leaves a pointed sole corner poking out.
        left = knot(sole_left, fraction)
        right = knot(sole_right, fraction)
        sole_extent = max(abs(float(np.dot(point - center, sole_side)))
                          for point in (left, right))
        width = max(half_width * width_scale, sole_extent / .9)
        # Longitudinal volume and transverse rounding are independent.
        top = max(.008, crown_height * crown_profile(fraction))
        ring = []
        for lateral, vertical in section:
            transverse = lateral * width
            height = vertical * top
            ring.append(center + sole_side * transverse
                        + sole_up * max(0., height))
        ring = np.stack(ring)
        # A wider display upper must not introduce support below the calibrated
        # sole. Keep its bevel above that support envelope; the two contact
        # vertices below are restored exactly, not projected or regenerated.
        # Minimum-distance projection along the envelope normal is bounded
        # even when the shoe-up direction is nearly horizontal. Preserve the
        # existing applicability: an inverted sole is not a support envelope.
        if sole_up[1] > 1e-6:
            ring[:, 1] = np.maximum(ring[:, 1], sole_floor + .05 * radius)
        ring[5] = left
        ring[6] = right
        display.append(ring)
    return display, display[0].mean(axis=0), display[-1].mean(axis=0)


def _catmull_foot_shell(cage):
    """Legacy v3 Catmull-Rom shell through the measured cage rings."""
    rings = (cage[0:8], cage[8:16], cage[16:24])
    rear_tip, toe_tip = cage[24], cage[25]
    sampled = np.zeros((len(_SHELL_FRACTIONS),) + np.shape(rings[0]))
    for corner in range(8):
        track = np.stack([rear_tip, rings[0][corner], rings[1][corner],
                          rings[2][corner], toe_tip])
        for ring_index, t in enumerate(_SHELL_FRACTIONS):
            base = int(min(max(np.floor(t), 0.), 3.))
            sampled[ring_index, corner] = _catmull_rom(
                track[max(base - 1, 0)], track[base], track[base + 1],
                track[min(base + 2, 4)], t - base)
    return sampled, rear_tip, toe_tip


def native_shoe_material_motion(ankle, foot, side, ankle_rate, foot_rate, side_rate,
                                *, foot_scale, native_geometry):
    """Return production heel, toe and cage vertices with rates for rigid FK.

    The clip-bound scale and bone length are fixed during playback. Rates are
    evaluated on the current material basis, not on whichever vertex happens
    to be lowest. The caller must supply the actual side-axis derivative.
    """
    from ...native_foot_geometry import native_foot_bone_frame

    forward, lateral, up, length = native_foot_bone_frame(ankle, foot, side)
    bone_rate = foot_rate - ankle_rate
    axial_rate = np.sum(forward * bone_rate, axis=-1, keepdims=True)
    if not np.allclose(axial_rate, 0., atol=1e-9, rtol=0.):
        raise ValueError('native shoe motion requires a fixed FK link length')
    forward_rate = (bone_rate - forward * axial_rate) / length
    projection = np.sum(side * forward, axis=-1, keepdims=True)
    lateral_rate = (side_rate - forward_rate * projection
                    - forward * np.sum(side_rate * forward + side * forward_rate,
                                       axis=-1, keepdims=True))
    lateral_rate -= lateral * np.sum(lateral * lateral_rate, axis=-1, keepdims=True)
    lateral_rate /= np.linalg.norm(side - projection * forward, axis=-1, keepdims=True)
    up_rate = np.cross(lateral_rate, forward) + np.cross(lateral, forward_rate)
    omega = .5 * (np.cross(forward, forward_rate) + np.cross(lateral, lateral_rate)
                  + np.cross(up, up_rate))
    heel, toe = material_foot_points(ankle, foot, side, None, native_geometry=native_geometry)
    vertices = shoe_vertices(ankle, foot, side, None, foot_scale, native_geometry=native_geometry)
    markers = np.stack((heel, toe), axis=-2)
    points = np.concatenate((markers, vertices), axis=-2)
    rates = ankle_rate[..., None, :] + np.cross(omega[..., None, :], points - ankle[..., None, :])
    return points, rates


def free_foot_floor_translation(ankle, toe, *, floor_y, rest_pitch_radians,
                                foot_scale, side_axis, native_geometry=None):
    """Return the smallest upward shift that clears the rendered shoe from floor.

    ``native_geometry`` must be the same calibrated native shoe the floor gate
    samples; omitting it silently substitutes the generic shoe and under-lifts
    the real rendered sole.
    """
    ankle, toe = np.asarray(ankle, dtype=float), np.asarray(toe, dtype=float)
    side_axis = np.asarray(side_axis, dtype=float)
    values = (ankle, toe, side_axis)
    if any(value.shape != (3,) or not np.isfinite(value).all() for value in values):
        raise ValueError('foot geometry inputs must be finite 3D vectors')
    try:
        floor_y, foot_scale = map(float, (floor_y, foot_scale))
        rest_pitch_radians = (None if rest_pitch_radians is None else float(rest_pitch_radians))
    except (TypeError, ValueError, OverflowError) as error:
        raise ValueError('floor, pitch, and scale must be finite numbers') from error
    foot_forward = toe - ankle
    foot_length_squared = float(np.dot(foot_forward, foot_forward))
    if (not np.isfinite([floor_y, foot_scale]).all()
            or (rest_pitch_radians is not None and not np.isfinite(rest_pitch_radians))
            or foot_scale <= 0. or foot_length_squared <= 1e-16):
        raise ValueError('floor, pitch, scale, and foot axes must be valid')
    side_projection = side_axis - foot_forward * (
        np.dot(side_axis, foot_forward) / foot_length_squared)
    if np.linalg.norm(side_projection) <= 1e-8:
        raise ValueError('floor, pitch, scale, and foot axes must be valid')
    lowest = float(shoe_vertices(
        ankle, toe, side_axis, rest_pitch_radians, foot_scale,
        native_geometry=native_geometry)[:, 1].min())
    return max(0., floor_y - lowest)


def material_floor_heights(points, names, rest_pitches, foot_scale, side_axes):
    """Replace ankle floor rows with shoes oriented by rendered bone sides."""
    heights = points[:, :, 1].copy()
    for side in ('left', 'right'):
        if f'{side}_ankle' not in names or f'{side}_foot' not in names:
            continue
        pitch = (float(rest_pitches[side]) if side in rest_pitches else None)
        ankle, toe = names.index(f'{side}_ankle'), names.index(f'{side}_foot')
        value = side_axes[side]
        lateral = np.asarray(value.get('lateral') if isinstance(value, dict) else value,
                             dtype=float)
        orientation = value.get('orientation') if isinstance(value, dict) else None
        vertices = shoe_vertices(points[:, ankle], points[:, toe], lateral, pitch, foot_scale,
                                 orientation=orientation,
                                 native_geometry=(value.get('nativeGeometry')
                                                  if isinstance(value, dict) else None))
        heights[:, ankle] = np.minimum(heights[:, ankle], np.min(vertices[:, :, 1], axis=1))
    return heights
