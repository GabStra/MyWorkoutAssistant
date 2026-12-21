"""Build visible shoe surfaces and material points from a supplied foot pose."""
import numpy as np

SHOE_LENGTH_RATIO = 1.15


def material_foot_points(ankle, toe, side, rest_pitch, orientation=None,
                         native_geometry=None):
    """Mirror native shoe origins: calibrated forefoot or uncalibrated ankle."""
    if native_geometry is not None:
        from ...native_foot_geometry import native_foot_marker_world

        return native_foot_marker_world(ankle, toe, side, native_geometry)
    vector = np.asarray(toe) - np.asarray(ankle)
    length = np.linalg.norm(vector, axis=-1, keepdims=True)
    forward = vector / np.maximum(length, 1e-12)
    lateral = np.asarray(side) - forward * np.sum(np.asarray(side) * forward, axis=-1, keepdims=True)
    lateral /= np.maximum(np.linalg.norm(lateral, axis=-1, keepdims=True), 1e-12)
    up = np.cross(lateral, forward)
    pitch = 0. if rest_pitch is None else float(rest_pitch)
    sole_forward = forward * np.cos(pitch) - up * np.sin(pitch)
    if orientation is not None:
        sole_forward = np.asarray(orientation['forward'], dtype=float)
        lateral = np.asarray(orientation['side'], dtype=float)
    if rest_pitch is None and orientation is None:
        return np.asarray(ankle) - .08 * length * forward, np.asarray(toe)
    return np.asarray(toe) - SHOE_LENGTH_RATIO * length * sole_forward, np.asarray(toe)


def _shape_shoe_upper(rings, lateral, up, width, height, *, foot_profile=False,
                      socket_center=None):
    """Mirror wearShoeUpper without moving lower bevel/sole material vertices.

    ``width_scale`` matches each ring's own sole width so the four lower
    bevel/sole vertices stay authoritative. ``taper`` narrows the roof and
    ``rise`` sets its height above that ring's sole: heel/instep volume meets
    the shin at the ankle and the toe is blunt rather than a thin wedge.
    """
    upper_profile = (((.68, .70, .90), (1., .75, .60), (.80, .85, .25))
                     if foot_profile else
                     ((.78, .70, .95), (1., .62, 1.01), (.76, .94, .45)))
    for index, (ring, (width_scale, taper, rise)) in enumerate(zip(rings, upper_profile)):
        sole_center = (ring[..., 5, :] + ring[..., 6, :]) * .5
        w = lateral * width * width_scale
        roof_center = sole_center
        if socket_center is not None and index < 2:
            # Heel skin landmarks define the sole, not the ankle socket.
            # Centre the hindfoot/instep roof on the actual ankle's lateral
            # coordinate; leave measured sole/toe positions untouched.
            roof_center = sole_center + lateral * np.sum(
                (socket_center - sole_center) * lateral, axis=-1, keepdims=True)
        top_right = roof_center + w * taper + up * (2 * height * rise)
        top_left = roof_center - w * taper + up * (2 * height * rise)
        ring[..., 0, :] = top_right * .7 + (sole_center + w) * .3
        ring[..., 1, :] = top_right * .7 + top_left * .3
        ring[..., 2, :] = top_left * .7 + top_right * .3
        ring[..., 3, :] = top_left * .7 + (sole_center - w) * .3


def _shape_native_shoe_upper(rings, forward, lateral, up, bottom_half_widths,
                             height, socket_center=None):
    """Low-poly tapered foot crown shared by every Python native consumer.

    The crown is tall at the rounded heel (meeting the ankle), keeps a short
    instep plateau and slopes smoothly to a low rounded toe. Only the upper
    vertices (0-3) of each ring move; the lower bevel/sole vertices (4-7) stay
    the authoritative contact surface, so material binding, floor contact and
    longitudinal extrema are unchanged. The two end crowns are pushed
    longitudinally inward to match the sloped heel/toe caps.
    """
    taper = (.58, .72, .40)
    rise = (1.00, .78, .26)
    last = len(rings) - 1
    for index, ring in enumerate(rings):
        sole_center = (ring[..., 5, :] + ring[..., 6, :]) * .5
        roof_center = sole_center
        if socket_center is not None and index < 2:
            # Keep the hindfoot/instep roof over the actual ankle laterally;
            # the measured sole and toe positions stay untouched.
            roof_center = sole_center + lateral * np.sum(
                (socket_center - sole_center) * lateral, axis=-1, keepdims=True)
        if index == 0:
            roof_center = roof_center + forward * (height * .55)
        elif index == last:
            roof_center = roof_center - forward * (height * .55)
        bottom = lateral * bottom_half_widths[index]
        top_right = roof_center + bottom * taper[index] + up * (2 * height * rise[index])
        top_left = roof_center - bottom * taper[index] + up * (2 * height * rise[index])
        ring[..., 0, :] = top_right * .7 + (sole_center + bottom) * .3
        ring[..., 1, :] = top_right * .7 + top_left * .3
        ring[..., 2, :] = top_left * .7 + top_right * .3
        ring[..., 3, :] = top_left * .7 + (sole_center - bottom) * .3


def _shape_native_shoe_v3(rings, ankle, heel, toe_marker, side, up, half_width,
                           socket_radius=None):
    """Compact faceted foot in the measured sole frame (profile v3).

    Bottom vertices 5/6 keep the v2 sole contact positions exactly, so real
    contact and existing material bindings stay valid. The remaining six points
    of each ring build a rounded, chamfered low-poly volume with one flat upper
    plane joining the ankle; the heel/toe tips round the caps. The visible upper
    is shifted onto the ankle lateral axis so the joint sphere sits centred on
    the flat connection in front view.
    """
    sole_vector = toe_marker - heel
    sole_length = np.linalg.norm(sole_vector, axis=-1, keepdims=True)
    sole_forward = sole_vector / np.maximum(sole_length, 1e-12)
    sole_side = side - sole_forward * np.sum(side * sole_forward, axis=-1, keepdims=True)
    sole_side /= np.maximum(np.linalg.norm(sole_side, axis=-1, keepdims=True), 1e-12)
    sole_up = np.cross(sole_side, sole_forward)
    if np.any(np.sum(sole_up * up, axis=-1, keepdims=True) < 0.):
        sole_up = -sole_up
    ankle_height = np.maximum(
        0.001, np.sum((ankle - heel) * sole_up, axis=-1, keepdims=True))
    # Constant lateral shift of the visible upper onto the ankle axis. The sole
    # contact vertices sit on the measured sole line, so this keeps the joint
    # sphere symmetric over the foot while the real contact stays authoritative.
    ankle_lateral = np.sum((ankle - heel) * sole_side, axis=-1, keepdims=True)
    # Chamfered rounded cross-section: flat top facet, two shoulder facets, a
    # widest welt at mid height and a near-vertical lower wall to the sole.
    section = ((.92, .78), (.55, .96), (-.55, .96), (-.92, .78),
               (-1.00, .42), (-.40, 0.), (.40, 0.), (1.00, .42))
    # Each station is (longitudinal fraction, half-width scale, crown scale,
    # top inset, welt-height scale). The welt (corners 4/7) keeps its own height
    # scale so the low toe crown tapers without collapsing the side wall; the
    # visible upper is a faceted wedge whose flat top plane meets the ankle ball.
    stations = ((0., .42, 1.60, .02, 1.0), (.60, .95, .95, .0, 1.0),
                (1., .74, .50, -.01, .92))
    # Radius-based ankle socket: the non-contact heel/ankle crest opens below
    # the joint equator and narrows to the joint cap width so the shared ankle
    # sphere is buried symmetrically into foot and shin. Vertices 5/6 (the
    # measured sole) and corners 4/7 keep their authoritative positions.
    if socket_radius is None:
        socket_radius = half_width * .58
    socket_top = np.maximum(ankle_height * .55, ankle_height - .50 * socket_radius)
    socket_half_width = np.minimum(half_width, .95 * socket_radius)
    socket_crest = ((.86, socket_top - .10 * socket_radius),
                    (.50, socket_top),
                    (-.50, socket_top),
                    (-.86, socket_top - .10 * socket_radius))
    for ring_index, (ring, (fraction, width_scale, height_scale, top_inset,
                            welt_scale)) in enumerate(zip(rings, stations)):
        bottom_center = (ring[..., 5, :] + ring[..., 6, :]) * .5
        if ring_index == 0:
            for corner, (lateral_scale, height) in enumerate(socket_crest):
                ring[..., corner, :] = (
                    bottom_center + sole_forward * (sole_length * top_inset)
                    + sole_side * (ankle_lateral + lateral_scale * socket_half_width)
                    + sole_up * height)
            for corner in (4, 7):
                lateral_scale = -1. if corner == 4 else 1.
                ring[..., corner, :] = (
                    bottom_center
                    + sole_side * (ankle_lateral + lateral_scale * half_width * width_scale)
                    + sole_up * (.42 * ankle_height * welt_scale))
            continue
        for corner, (lateral_scale, vertical) in enumerate(section):
            if corner in (5, 6):
                continue
            shift = top_inset if corner < 4 else 0.
            scale = height_scale if corner < 4 else welt_scale
            ring[..., corner, :] = (
                bottom_center + sole_forward * (sole_length * shift)
                + sole_side * (ankle_lateral + lateral_scale * half_width * width_scale)
                + sole_up * (vertical * ankle_height * scale))
    rear_tip = heel + sole_side * ankle_lateral + sole_up * (ankle_height * .45)
    toe_tip = (toe_marker + sole_side * ankle_lateral
               + sole_up * (ankle_height * .11))
    return rear_tip, toe_tip


def _native_shoe_vertices(ankle, toe, side, foot_scale, native_geometry):
    """Native-ring shape shared by every Python physical consumer."""
    from ...native_foot_geometry import native_foot_bone_frame, native_foot_marker_world

    ankle = np.asarray(ankle, dtype=float)
    forward, lateral, up, length = native_foot_bone_frame(ankle, toe, side)
    heel, toe_marker = native_foot_marker_world(ankle, toe, side, native_geometry)

    def components(point):
        delta = point - ankle
        return (np.sum(delta * forward, axis=-1, keepdims=True),
                np.sum(delta * lateral, axis=-1, keepdims=True),
                np.sum(delta * up, axis=-1, keepdims=True))

    heel_f, heel_l, heel_u = components(heel)
    toe_f, toe_l, toe_u = components(toe_marker)
    width = np.maximum(length * .26, foot_scale * .15)
    profile = native_geometry.get('footProfile')
    if profile is not None:
        # Explicit producer profile only: old material receipts keep their
        # original cage coordinates and triangle identities until rebound.
        width = length / float(native_geometry['ankleToFootJointLengthMeters']) * (
            .5 * float(profile['widthMeters']))
    height = np.maximum(length * .28, foot_scale * .15)
    def lerp(start, stop, fraction):
        return start + (stop - start) * fraction

    rings = []
    stations = (((0., -.05, .68, .55), (.60, .12, 1., .72), (1., -.25, .80, .35))
                if profile is not None else
                ((0., -.05, .78, .55), (.36, .12, 1., .72), (1., -.25, .76, .35)))
    bottom_half_widths = []
    for fraction, center_height, width_scale, height_scale in stations:
        center = (ankle + forward * lerp(heel_f, toe_f, fraction)
                  + lateral * lerp(heel_l, toe_l, fraction)
                  + up * (lerp(heel_u, toe_u, fraction)
                          + height * (center_height + .60)))
        w, h = lateral * width * width_scale, up * height * height_scale
        top_width = w * .88
        corners = np.stack([center + top_width + h, center - top_width + h,
                            center - w - h, center + w - h], axis=-2)
        ring = np.stack([corners * .7 + np.roll(corners, shift, axis=-2) * .3
                         for shift in (1, -1)], axis=-2).reshape(
                             *corners.shape[:-2], 8, 3)
        rings.append(ring)
        bottom_half_widths.append(width * width_scale)
    if profile is not None and profile['version'] >= 3:
        rear_tip, toe_tip = _shape_native_shoe_v3(
            rings, ankle, heel, toe_marker, lateral, up, width,
            socket_radius=height * .64)
    else:
        _shape_native_shoe_upper(
            rings, forward, lateral, up, bottom_half_widths, height,
            socket_center=ankle if profile is not None and profile['version'] >= 2 else None)
        # Sloped end caps anchored on the sole extremes round the heel and toe
        # without extending the measured longitudinal span.
        rear_tip = (rings[0][..., 5, :] + rings[0][..., 6, :]) * .5
        toe_tip = (rings[-1][..., 5, :] + rings[-1][..., 6, :]) * .5
    return np.concatenate([*rings, rear_tip[..., None, :], toe_tip[..., None, :]],
                          axis=-2)


def shoe_vertices(ankle, toe, side, rest_pitch, foot_scale, orientation=None,
                  native_geometry=None):
    """The production shoe's three beveled rings and two tips, in vertex order."""
    if native_geometry is not None:
        return _native_shoe_vertices(
            ankle, toe, side, foot_scale, native_geometry)
    heel, toe = material_foot_points(ankle, toe, side, rest_pitch, orientation)
    length = np.linalg.norm(toe - ankle, axis=-1, keepdims=True)
    forward = (np.asarray(orientation['forward'], dtype=float) if orientation is not None
               else ((np.asarray(toe) - np.asarray(ankle)) / np.maximum(length, 1e-12)
                     if rest_pitch is None else
                     (toe - heel) / np.maximum(SHOE_LENGTH_RATIO * length, 1e-12)))
    side_axis = np.asarray(orientation['side'], dtype=float) if orientation is not None else np.asarray(side)
    lateral = side_axis - forward * np.sum(side_axis * forward, axis=-1, keepdims=True)
    lateral /= np.maximum(np.linalg.norm(lateral, axis=-1, keepdims=True), 1e-12)
    up = np.cross(lateral, forward)
    width = np.maximum(length * .26, foot_scale * .15)
    height = np.maximum(length * .28, foot_scale * .15)
    rings = []
    for fraction, center_height, width_scale, height_scale in (
            (0., -.05, .78, .55), (.36, .12, 1., .72), (1., -.25, .76, .35)):
        center = heel + forward * (SHOE_LENGTH_RATIO * length * fraction) + up * height * (center_height + .60)
        w, h = lateral * width * width_scale, up * height * height_scale
        top_width = w * .88
        corners = np.stack([center + top_width + h, center - top_width + h,
                            center - w - h, center + w - h], axis=-2)
        ring = np.stack([corners * .7 + np.roll(corners, shift, axis=-2) * .3
                         for shift in (1, -1)], axis=-2).reshape(*corners.shape[:-2], 8, 3)
        rings.append(ring)
    _shape_shoe_upper(rings, lateral, up, width, height)
    cap_center = [ring[..., [0, 3, 4, 7], :].mean(axis=-2)
                  for ring in (rings[0], rings[-1])]
    rear_tip = cap_center[0] - forward * height * .20
    toe_tip = cap_center[1] + forward * height * .20
    return np.concatenate([*rings, rear_tip[..., None, :], toe_tip[..., None, :]], axis=-2)


def foot_scale_from_pose(points, names):
    def span(a, b):
        return np.linalg.norm(points[names.index(a)] - points[names.index(b)]) if a in names and b in names else 0.
    return max(span('left_hip', 'right_hip') * .98, span('left_shoulder', 'right_shoulder') * .58)
