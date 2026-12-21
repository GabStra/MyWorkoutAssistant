"""Calibrated ankle-to-forefoot bones and material shoe support points."""

from .shoe_geometry import (
    SHOE_LENGTH_RATIO, _SHOE_ORIENTATION_CONTEXT, _build_shoe_orientation_context,
    _native_shoe_vertices, _sample_material_foot_geometry, _sample_orientation_track,
    _shape_native_shoe_upper, _shape_native_shoe_v3, _shape_shoe_upper,
    _source_partial_foot_observation_sides, _unit_rows, foot_scale_from_pose, material_foot_points,
    shoe_orientation_tracks, shoe_vertices,
)
from contextlib import contextmanager
from contextvars import ContextVar
import numpy as np

from .contact_constraints import (
    contact_frame_bounds, motion_support_contacts, observed_ground_contact_mask,
)
from .render_geometry import _vec_cross as _vec_cross, rendered_leg_sides, transport_sides

# The visible foot shell is a display decision independent of the stored
# physical profile version. Older valid profiles keep their own cage (sole
# contact and material bindings), but they render the approved shared shell.
DISPLAY_FOOT_PROFILE_VERSION = 4
def upgrade_native_foot_profile(payload):
    """Explicit geometry migration using the shared material-binding producer.

    Never edits pose samples, FK coordinates, observed support evidence or the
    input artifact. Existing material bindings are replaced as a complete set,
    not relabelled as if old triangle coordinates described the new surface.
    The returned artifact still requires independent physical validation.
    """
    from copy import deepcopy
    from .contact_interpolation import rebind_native_contact_geometry
    from .native_foot_geometry import with_native_foot_profile

    geometry = with_native_foot_profile(payload.get('nativeFootGeometry'))
    if geometry is None:
        raise ValueError('foot profile upgrade requires valid native geometry')
    result = deepcopy(payload)
    if geometry == payload.get('nativeFootGeometry'):
        return result
    rig = result['fixedRig']
    names = list(rig['jointNames'])
    frames = result['frames']
    points = np.asarray([[frame['joints'][name] for name in names]
                         for frame in frames], dtype=float)
    tracks = rebind_native_contact_geometry(
        rig['contactFootTracks'], payload['nativeFootGeometry'], geometry,
        float(foot_scale_from_pose(points[0], names)))
    result['nativeFootGeometry'] = geometry
    rig['contactFootTracks'] = tracks
    if payload.get('artifactState') is not None:
        from .controlled_motion import bind_derived_fit_artifact_state
        result['footProfileDerivation'] = bind_derived_fit_artifact_state(payload, result)
    # Old acceptance belongs to the old geometry. Keep its source diagnostics,
    # but never publish them as acceptance of the migrated material surface.
    result['controlledMotionFit'] = {
        'applied': False, 'checks': {},
        'reason': 'foot_profile_upgrade_requires_validation',
    }
    return result


@contextmanager
def shoe_orientation_context(context):
    token = _SHOE_ORIENTATION_CONTEXT.set(context)
    try:
        yield
    finally:
        _SHOE_ORIENTATION_CONTEXT.reset(token)


def calibrated_foot_rest_pitches(points, names, evidence, frame_times=None, *, canonical_execution=None):
    """Only timed, observed full-sole ground samples define each rig-side neutral."""
    points = np.asarray(points, dtype=float)
    from .contact_constraints import (
        fit_frame_foot_patch_states_by_side,
        contact_frame_bounds, is_observed_ground_contact, is_stationary_contact,
        mapped_foot_patch_state_indices, motion_support_contacts,
    )

    patch = (evidence or {}).get('footPatchEvidence') or {}
    states_by_side = (patch.get('feet') or {}) if patch.get('available') is True else {}
    contacts = motion_support_contacts(evidence)
    result = {}
    for side in ('left', 'right'):
        ankle, toe = f'{side}_ankle', f'{side}_foot'
        if ankle not in names or toe not in names:
            continue
        flat = np.zeros(len(points), dtype=bool)
        for contact in contacts:
            if (contact.get('jointName') != toe
                    or contact.get('contactState') != 'full_sole'
                    or not is_stationary_contact(contact)
                    or not is_observed_ground_contact(contact, evidence)):
                continue
            start, end = contact_frame_bounds(contact, len(points))
            flat[start:end + 1] = True
        # The body-support anchor is an even stronger ground authority than a
        # loose contact interval, so do not drop its pitch samples. When a
        # temporal patch exists, still require every sampled frame to be an
        # explicit full-sole state; unknown, heel/toe-only and airborne samples
        # never enter a neutral-pitch estimate.
        patch_foot = states_by_side.get(side) if isinstance(states_by_side, dict) else None
        patch_states = patch_foot.get('states') if isinstance(patch_foot, dict) else None
        if isinstance(patch_states, list) and patch_states:
            fit_states = fit_frame_foot_patch_states_by_side(evidence, len(points))
            aligned_states = fit_states.get(side)
            if aligned_states is not None:
                explicit_full_sole = np.asarray([
                    state == 'full_sole' for state in aligned_states
                ], dtype=bool)
            else:
                source_times = frame_times if frame_times is not None else [None] * len(points)
                state_indexes = mapped_foot_patch_state_indices(
                    evidence, source_times, frame_count=len(points))
                explicit_full_sole = np.asarray([
                    index >= 0 and index < len(patch_states)
                    and str(patch_states[index]).casefold() == 'full_sole'
                    for index in state_indexes
                ], dtype=bool)
            flat &= explicit_full_sole
        vector = points[:, names.index(toe)] - points[:, names.index(ankle)]
        length = np.linalg.norm(vector, axis=-1)
        flat &= length > 1e-8
        if np.count_nonzero(flat) >= 3:
            result[side] = float(np.median(np.arcsin(np.clip(vector[flat, 1] / length[flat], -1., 1.))))
    if (canonical_execution or {}).get('legs') == 'mirrored' and result:
        # Bind geometry is shared technique intent, not additional contact evidence.
        common_pitch = float(np.mean(list(result.values())))
        result = {'left': common_pitch, 'right': common_pitch}
    return result


def canonical_shoe_calibration_evidence(payload):
    """Require complete shared bind geometry; report motion symmetry separately."""
    if (payload.get('canonicalExecution') or {}).get('legs') != 'mirrored':
        return {'required': False, 'passed': True}
    pitches = payload.get('footRestPitchRadians') or {}
    if not any(side in pitches for side in ('left', 'right')):
        return {'required': False, 'passed': True, 'reason': 'neutral_shoe_bind_calibration_unavailable'}
    values = [pitches.get(side) for side in ('left', 'right')]
    complete = all(isinstance(value, (int, float)) and np.isfinite(value) for value in values)
    passed = bool(complete and values[0] == values[1])
    result = {'required': True, 'passed': passed,
              'reason': None if passed else 'canonical_bilateral_shoe_bind_calibration_incomplete_or_inconsistent',
              'bindPitchRadians': dict(pitches)}
    errors = []
    for frame in payload.get('frames') or []:
        orientations = frame.get('shoeOrientation') or {}
        joints = frame.get('joints') or {}
        if not ({'left', 'right'} <= set(orientations)
                and {'left_hip', 'right_hip'} <= set(joints)):
            continue
        lateral = np.asarray(joints['right_hip']) - joints['left_hip']
        length = np.linalg.norm(lateral)
        if length <= 1e-9:
            continue
        lateral = lateral / length
        left = np.asarray(orientations['left'].get('forward'), dtype=float)
        right = np.asarray(orientations['right'].get('forward'), dtype=float)
        if (left.shape != (3,) or right.shape != (3,) or not np.isfinite(left).all()
                or not np.isfinite(right).all()):
            continue
        mirrored = right - 2 * np.dot(right, lateral) * lateral
        errors.append(float(np.rad2deg(np.arccos(np.clip(np.dot(left, mirrored), -1., 1.)))))
    if errors:
        # Native temporal articulation remains owned by its independent evidence gates.
        result['medianReflectedMaterialForwardErrorDegrees'] = float(np.median(errors))
        result['maximumReflectedMaterialForwardErrorDegrees'] = max(errors)
    return result


def canonical_material_shoe_evidence(payload, points=None, cursors=None, *,
                                     _sampled_side_axes=None, dense_margins_out=None):
    """Verify the rendered material shoes are reflection-symmetric on mirrored legs."""
    if (payload.get('canonicalExecution') or {}).get('legs') != 'mirrored':
        return {'required': False, 'passed': True}
    from .rig_coordinates import PLAYBACK_CONTACT_LIMIT_METERS
    frames = payload.get('frames') or []
    names = list(payload.get('jointNames')
                 or (payload.get('fixedRig') or {}).get('jointNames') or [])
    if not frames or not names:
        return {'required': True, 'passed': False,
                'reason': 'canonical_material_shoe_frame_geometry_unavailable'}
    required_joints = ('left_hip', 'right_hip', 'left_ankle', 'left_foot',
                       'right_ankle', 'right_foot')
    missing_joints = [name for name in required_joints if name not in names]
    if missing_joints:
        return {'required': True, 'passed': False,
                'reason': 'canonical_material_shoe_joint_geometry_unavailable',
                'missingJoints': missing_joints}
    try:
        if points is None:
            rig = payload.get('fixedRig')
            if isinstance(rig, dict) and rig.get('coordinates') and rig.get('jointNames'):
                count = len(rig['coordinates'])
                cyclic = bool((payload.get('loop') or {}).get('enabled'))
                cursors = np.arange(count * 4 if cyclic else (count - 1) * 4 + 1) / 4
                from .rig_sampling import _native_sampling_rig, sample_rig
                points, side_axes = sample_rig(
                    _native_sampling_rig(payload), cursors, wrap=cyclic,
                    return_side_axes=True)
                sampling = 'fixedRigQuarterFrame'
            else:
                points = np.asarray([
                    [frame['joints'][name] for name in names] for frame in frames
                ], dtype=float)
                cursors = np.arange(len(frames), dtype=float)
                sampling = 'storedFramePoints'
                side_axes = None
        else:
            points = np.asarray(points, dtype=float)
            if cursors is None:
                if points.shape != (len(frames), len(names), 3):
                    return {'required': True, 'passed': False,
                            'reason': 'canonical_material_shoe_cursors_unavailable'}
                cursors = np.arange(len(frames), dtype=float)
            cursors = np.asarray(cursors, dtype=float).reshape(-1)
            sampling = 'explicitPlaybackSamples'
            side_axes = _sampled_side_axes
            rig = payload.get('fixedRig')
            if (side_axes is None and isinstance(rig, dict)
                    and rig.get('contactFootTracks', {}).get('version') == 2):
                from .rig_sampling import _native_sampling_rig, sample_rig
                _, side_axes = sample_rig(
                    _native_sampling_rig(payload), cursors,
                    wrap=bool((payload.get('loop') or {}).get('enabled')),
                    return_side_axes=True)
        cursors = np.asarray(cursors, dtype=float).reshape(-1)
        if (points.ndim != 3 or points.shape[1:] != (len(names), 3)
                or not len(cursors) or points.shape[0] != len(cursors)
                or not np.isfinite(points).all() or not np.isfinite(cursors).all()):
            raise ValueError('canonical material shoe samples are malformed')
        # Inspect what the renderer receives, not a newly inferred export.
        for side in ('left', 'right'):
            stored = [(frame.get('shoeOrientation') or {}).get(side) for frame in frames]
            if any(value is not None for value in stored):
                if not all(isinstance(value, dict) for value in stored):
                    raise ValueError('incomplete serialized shoe orientation track')
                for key in ('forward', 'side'):
                    values = np.asarray([value[key] for value in stored], dtype=float)
                    if values.shape != (len(frames), 3) or not np.isfinite(values).all():
                        raise ValueError('malformed serialized shoe orientation track')
        geometry = _sample_material_foot_geometry(
            payload, cursors, points, serialized_only=True, side_axes_override=side_axes)
        missing_sides = [side for side in ('left', 'right') if side not in geometry]
        if missing_sides:
            return {'required': True, 'passed': False,
                    'reason': 'canonical_material_shoe_sampled_geometry_unavailable',
                    'missingSides': missing_sides}
        scale = float(foot_scale_from_pose(points[0], names))
        if not np.isfinite(scale) or scale < 0.:
            raise ValueError('canonical material shoe scale is unavailable')
        pitches = payload.get('footRestPitchRadians') or {}
        vertices = {}
        for side in ('left', 'right'):
            pitch = float(pitches[side]) if side in pitches else None
            ankle, toe = names.index(f'{side}_ankle'), names.index(f'{side}_foot')
            vertices[side] = shoe_vertices(
                points[:, ankle], points[:, toe], geometry[side]['lateral'], pitch,
                scale, orientation=geometry[side]['orientation'],
                native_geometry=geometry[side].get('nativeGeometry'))
        if not all(np.isfinite(value).all() for value in vertices.values()):
            raise ValueError('canonical material shoe vertices are not finite')
        midpoint = .5 * (points[:, names.index('left_hip')]
                         + points[:, names.index('right_hip')])
        lateral = points[:, names.index('right_hip')] - points[:, names.index('left_hip')]
        lengths = np.linalg.norm(lateral, axis=1, keepdims=True)
        if not np.isfinite(lengths).all() or not np.all(lengths > 1e-9):
            return {'required': True, 'passed': False,
                    'reason': 'canonical_material_shoe_hip_axis_unavailable'}
        lateral = lateral / lengths
        offset = vertices['right'] - midpoint[:, None, :]
        reflected = vertices['right'] - 2 * np.sum(
            offset * lateral[:, None, :], axis=-1, keepdims=True) * lateral[:, None, :]
        distances = np.linalg.norm(
            vertices['left'][:, :, None, :] - reflected[:, None, :, :], axis=-1)
        left_distances = np.min(distances, axis=2)
        right_distances = np.min(distances, axis=1)
        error = max(float(left_distances.max()), float(right_distances.max()))
        if dense_margins_out is not None:
            if not isinstance(dense_margins_out, dict):
                raise ValueError('canonical shoe margins output must be a mapping')
            for side, values in (('left', left_distances), ('right', right_distances)):
                for vertex in range(values.shape[1]):
                    dense_margins_out[f'canonicalMaterialShoe:{side}:{vertex}'] = (
                        PLAYBACK_CONTACT_LIMIT_METERS - values[:, vertex])
    except (KeyError, TypeError, ValueError, IndexError, FloatingPointError, OverflowError):
        return {'required': True, 'passed': False,
                'reason': 'canonical_material_shoe_geometry_unavailable'}
    passed = bool(np.isfinite(error) and error <= PLAYBACK_CONTACT_LIMIT_METERS)
    return {'required': True, 'passed': passed,
            'reason': None if passed else 'canonical_material_shoe_mirror_error_exceeds_tolerance',
            'maximumReflectedVertexErrorMeters': error,
            'toleranceMeters': PLAYBACK_CONTACT_LIMIT_METERS,
            'sampleCount': int(len(cursors)),
            'sampling': sampling,
            'evaluatedSides': ['left', 'right']}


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
    from .native_foot_geometry import native_foot_bone_frame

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


def sample_projected_shoe_geometry(payload, cursors, *, rig=None):
    """Sample the exact production joints, axes and material markers together."""
    from .rig_sampling import _native_sampling_rig, sample_rig

    cursors = np.asarray(cursors, dtype=float).reshape(-1)
    wrap = bool((payload.get('loop') or {}).get('enabled'))
    points, axes = sample_rig(
        _native_sampling_rig(payload) if rig is None else rig, cursors,
        wrap=wrap, return_side_axes=True)
    feet = _sample_material_foot_geometry(
        payload, cursors, points, side_axes_override=axes)
    return points, axes, feet


def _sampled_shoe_vertices(points, names, side, geometry, pitches, scale):
    ankle, foot = (names.index(f'{side}_{part}') for part in ('ankle', 'foot'))
    return shoe_vertices(
        points[:, ankle], points[:, foot], geometry['lateral'],
        float(pitches[side]) if side in pitches else None, scale,
        orientation=geometry['orientation'], native_geometry=geometry.get('nativeGeometry'))


def sample_projected_shoe_motion(payload, cursors, *, step=1e-4):
    """Replay one-sided position jets of the actual contact-projected shoes.

    Return (positions, incoming rates, outgoing rates, incoming jumps,
    outgoing jumps) per side, with heel/toe followed by cage vertices.
    A jump is the extrapolated side limit minus the exact sample; it must
    not be interpreted as a finite velocity. Neither side freezes the
    active episode, fade, IK branch or shoe orientation.
    """
    cursors = np.asarray(cursors, dtype=float).reshape(-1)
    if not np.isfinite(cursors).all() or not 1e-10 < step < .01:
        raise ValueError('invalid projected shoe differentiation clock')
    offsets = step * np.array([0., -1., -2., -3., 1., 2., 3.])
    samples = (cursors[:, None] + offsets).ravel()
    count = len(payload['frames'])
    if not count:
        raise ValueError('projected shoe motion requires playback frames')
    if (payload.get('loop') or {}).get('enabled'):
        samples %= count
    else:
        if np.any((cursors < 0.) | (cursors > count - 1)):
            raise ValueError('projected shoe cursor is outside nonloop playback')
        # A nonloop end has a constant extension on its exterior side.
        samples = np.clip(samples, 0., count - 1)
    points, _, feet = sample_projected_shoe_geometry(payload, samples)
    names = payload['jointNames']
    scale = foot_scale_from_pose(
        np.asarray([payload['frames'][0]['joints'][name] for name in names]), names)
    pitches = payload.get('footRestPitchRadians') or {}
    result = {}
    for side, geometry in feet.items():
        vertices = _sampled_shoe_vertices(points, names, side, geometry, pitches, scale)
        values = np.concatenate(
            (geometry['heel'][:, None], geometry['toe'][:, None], vertices), axis=1)
        center, a, b, c, d, e, f = values.reshape(
            len(cursors), len(offsets), *values.shape[1:]).swapaxes(0, 1)
        result[side] = (center, (5*a - 8*b + 3*c)/(2*step),
                        (-5*d + 8*e - 3*f)/(2*step),
                        3*a - 3*b + c - center, 3*d - 3*e + f - center)
    return result


def sample_material_foot_points(payload, cursors, *, points=None):
    """Return production-rendered material heel and toe positions at cursors.

    ``points`` is an optional candidate keyframe track with shape
    ``(frame_count, joint_count, 3)``. Candidate positions are linearly
    interpolated at each cursor; without it, the serialized fixed rig is
    sampled with the same interpolation as playback.
    """
    cursors = np.asarray(cursors, dtype=float).reshape(-1)
    wrap = bool((payload.get('loop') or {}).get('enabled'))
    if points is None:
        _, _, geometry = sample_projected_shoe_geometry(payload, cursors)
    else:
        side_axes = None
        points = np.asarray(points, dtype=float)
        frame_count = len(payload['frames'])
        if points.shape != (frame_count, len(payload['jointNames']), 3):
            raise ValueError('candidate points must have shape (frame_count, joint_count, 3)')
        if frame_count:
            cursors = np.mod(cursors, frame_count) if wrap else np.clip(cursors, 0., frame_count - 1.)
            first = np.floor(cursors).astype(int)
            last = (first + 1) % frame_count if wrap else np.minimum(first + 1, frame_count - 1)
            amount = cursors - first
            points = points[first] * (1. - amount[:, None, None]) + points[last] * amount[:, None, None]
        rig = payload.get('fixedRig')
        if isinstance(rig, dict) and rig.get('contactFootTracks', {}).get('version') == 2:
            from .rig_sampling import _native_sampling_rig, sample_rig
            _, side_axes = sample_rig(
                _native_sampling_rig(payload), cursors, wrap=wrap,
                return_side_axes=True)
        geometry = _sample_material_foot_geometry(
            payload, cursors, points, side_axes_override=side_axes)
    return {side: {'heel': values['heel'], 'toe': values['toe'],
                   'sideAxis': values['lateral'], 'forwardAxis': values['forward']}
            for side, values in geometry.items()}


def validate_material_shoes(payload, points, cursors, *, floor_limit, contact_limit,
                            _sampled_geometry=None, vertex_margins_out=None,
                            dense_margins_out=None):
    """Check material soles at the same interpolated poses as rig playback."""
    pitches = payload.get('footRestPitchRadians') or {}
    floor = payload.get('renderFloorY')
    if floor is None:
        return {'required': False, 'passed': True}
    from .contact_constraints import motion_space_support_evidence
    frames, names = payload['frames'], payload['jointNames']
    from .rig_sampling import _native_sampling_rig, sample_rig
    rig = payload.get('fixedRig')
    side_axes = None
    if (_sampled_geometry is None and isinstance(rig, dict)
            and rig.get('contactFootTracks', {}).get('version') == 2):
        _, side_axes = sample_rig(
            _native_sampling_rig(payload), cursors,
            wrap=bool((payload.get('loop') or {}).get('enabled')),
            return_side_axes=True)
    # Internal same-evaluation reuse only. Independent validation leaves this
    # unset and samples the serialized artifact itself.
    geometry = (_sample_material_foot_geometry(
        payload, cursors, points, side_axes_override=side_axes)
        if _sampled_geometry is None else _sampled_geometry)
    first = np.floor(cursors).astype(int)
    last = np.ceil(cursors).astype(int) % len(frames)
    evidence = motion_space_support_evidence(payload)
    ground = observed_ground_contact_mask(evidence, names, len(frames))
    # The absolute-sole check may only use contacts whose world height the
    # producer resolved. An ankle-height-only fallback has no known floor
    # height, so judging it against ``renderFloorY`` would either force a
    # fabricated placement or fail the source's own unresolved observation.
    # Those frames are still covered by the joint-level stationarity gate and
    # by the penetration ceiling, which is measured over every frame.
    resolved_ground = observed_ground_contact_mask(
        evidence, names, len(frames), require_resolved=True)
    from .contact_constraints import (observed_sole_plane_mask,
                                      observed_sole_ground_mask)
    sole_plane = observed_sole_plane_mask(evidence, names, len(frames))
    # Lowest-sole-vertex grounding may also use the bounded occluded-heel toe
    # support tier; flat-sole/full-sole checks above stay on the visible plane.
    sole_ground = observed_sole_ground_mask(evidence, names, len(frames))
    full = np.zeros_like(ground)
    for contact in motion_support_contacts(evidence):
        if contact.get('contactState') == 'full_sole' and contact.get('jointName') in names:
            start, end = contact_frame_bounds(contact, len(frames))
            full[start:end + 1, names.index(contact['jointName'])] = True
    scale = foot_scale_from_pose(np.asarray([frames[0]['joints'][n] for n in names]), names)
    penetration, contact_error, support_error = 0., 0., 0.
    evaluated_sides = []
    for side in ('left', 'right'):
        if side not in geometry:
            continue
        evaluated_sides.append(side)
        ankle, toe = names.index(f'{side}_ankle'), names.index(f'{side}_foot')
        axes = geometry[side]['lateral']
        vertices = _sampled_shoe_vertices(points, names, side, geometry[side], pitches, scale)
        if vertex_margins_out is not None:
            vertex_margins_out[side] = vertices[:, :, 1] - float(floor) + floor_limit
        lowest = vertices[:, :, 1].min(axis=1)
        if dense_margins_out is not None:
            dense_margins_out[f'materialShoeFloor:{side}'] = (
                floor_limit - (float(floor) - lowest))
        penetration = max(penetration, float(floor) - float(lowest.min()))
        active = (full[first, toe] & full[last, toe]
                  & resolved_ground[first, toe] & resolved_ground[last, toe])
        if np.any(active):
            heel, forefoot = geometry[side]['heel'], geometry[side]['toe']
            if dense_margins_out is not None:
                for part, track in (('heel', heel), ('toe', forefoot)):
                    dense_margins_out[f'fullSole:{side}:{part}'] = np.where(
                        active, contact_limit - np.abs(track[:, 1] - float(floor)), np.nan)
            contact_error = max(contact_error, float(np.max(np.abs(
                np.stack([heel[active, 1], forefoot[active, 1]]) - float(floor)))))
        # Contact-presence floor: every frame the evidence confirms as an
        # observed-ground contact must keep the shoe's lowest sole vertex on
        # the supported surface. The full-sole centre check above arms only
        # when the detector labels a full_sole interval, so pivot or
        # unlabeled ground contacts floating centimetres above the floor
        # passed it vacuously; a penetration ceiling alone certifies float.
        resting_ground = resolved_ground | sole_ground
        resting = resting_ground[first, toe] & resting_ground[last, toe]
        if np.any(resting):
            if dense_margins_out is not None:
                dense_margins_out[f'supportSurface:{side}'] = np.where(
                    resting, contact_limit - np.abs(lowest - float(floor)), np.nan)
            support_error = max(support_error, float(np.max(np.abs(
                lowest[resting] - float(floor)))))
    return {'required': True, 'passed': bool(evaluated_sides) and penetration <= floor_limit
            and contact_error <= contact_limit and support_error <= contact_limit,
            'evaluatedSides': evaluated_sides,
            'resolvedGroundedFrameCount': int(np.count_nonzero(resolved_ground)),
            'observedSolePlaneFrameCount': int(np.count_nonzero(sole_plane)),
            'observedToeSupportFrameCount': int(
                np.count_nonzero(sole_ground & ~sole_plane)),
            'unresolvedGroundedFrameCount': int(
                np.count_nonzero(ground & ~resolved_ground)),
            'maximumSurfacePenetrationMeters': max(0., penetration),
            'maximumFullSoleContactErrorMeters': contact_error,
            'maximumSupportSurfaceContactErrorMeters': support_error}
