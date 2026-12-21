"""Rigid contact geometry shared by scene playback, grip checks and rack fitting."""
import numpy as np

from exercise_motion_pkg.render_geometry import upper_back_material_quads


def _unit_vector_rate(vector, rate):
    length = np.linalg.norm(vector, axis=-1, keepdims=True)
    unit = vector / length
    return (rate - unit * np.sum(unit * rate, axis=-1, keepdims=True)) / length


def displayed_equipment_joints(points, names, shoulder_width, *, point_rates=None,
                               shoulder_width_rate=0.):
    """Production mesh's decorative arm translation, without mutating the rig.

    shoulder_width is the clip-bound first valid pose width, not a per-sample
    scale. Degenerate shoulders cannot establish a geometry frame.
    """
    points = np.asarray(points, dtype=float)
    span = points[:, names.index('left_shoulder')] - points[:, names.index('right_shoulder')]
    length = np.linalg.norm(span, axis=1)
    if (not np.isfinite(points).all() or not np.isfinite(shoulder_width)
            or shoulder_width <= 0 or np.any(length <= 1e-12)):
        raise ValueError('unresolved display shoulder frame')
    offset = span / length[:, None] * shoulder_width * .075
    displayed = points.copy()
    if point_rates is not None:
        rates = np.asarray(point_rates, dtype=float).copy()
        span_rate = rates[:, names.index('left_shoulder')] - rates[:, names.index('right_shoulder')]
        offset_rate = .075 * (_unit_vector_rate(span, span_rate) * shoulder_width
                              + span / length[:, None] * shoulder_width_rate)
    for side, sign in (('left', 1), ('right', -1)):
        for joint in ('shoulder', 'elbow', 'wrist', 'hand'):
            name = f'{side}_{joint}'
            if name in names:
                displayed[:, names.index(name)] += sign * offset
                if point_rates is not None:
                    rates[:, names.index(name)] += sign * offset_rate
    return displayed if point_rates is None else (displayed, rates)


def conditional_two_contact_poses(local_contacts, world_contacts, reference_quaternions):
    """Eliminate translation and swing, retaining the supplied axial-roll gauge.

    Two points determine an axis, not twist. The shortest swing from each
    reference orientation is therefore a conditional estimate, not measured
    object orientation. Unequal distances retain their unavoidable residual;
    no scaling, anatomical change, or synthetic calibration occurs.
    """
    from scipy.spatial.transform import Rotation

    local = np.asarray(local_contacts, float)
    world = np.asarray(world_contacts, float)
    quaternions = np.asarray(reference_quaternions, float)
    if (local.shape != (2, 3) or world.ndim != 3 or world.shape[1:] != (2, 3)
            or not len(world) or quaternions.shape != (len(world), 4)
            or not all(np.isfinite(x).all() for x in (local, world, quaternions))
            or not np.allclose(np.linalg.norm(quaternions, axis=1), 1.,
                               atol=1e-6, rtol=0.)):
        raise ValueError("finite two-contact geometry and unit reference quaternions required")
    local_axis = local[1] - local[0]
    local_length = np.linalg.norm(local_axis)
    world_axis = world[:, 1] - world[:, 0]
    lengths = np.linalg.norm(world_axis, axis=1)
    if local_length <= 1e-10 or np.any(lengths <= 1e-10):
        raise ValueError("degenerate contact axis")
    reference = Rotation.from_quat(quaternions)
    before = reference.apply(np.broadcast_to(local_axis/local_length,
                                             (len(world), 3)).copy())
    after = world_axis / lengths[:, None]
    cross = np.cross(before, after)
    cosine = np.clip(np.sum(before*after, axis=1), -1., 1.)
    # At antipodal alignment shortest swing has no unique roll gauge. Do not
    # silently choose a world axis and introduce a rendered orientation flip.
    if np.any(cosine <= -1. + 1e-12):
        raise ValueError("antipodal contact axis requires an explicit twist gauge")
    swing = Rotation.from_quat(np.c_[cross, 1. + cosine])
    rotation = swing * reference
    translation = world.mean(axis=1) - rotation.apply(
        np.broadcast_to(local.mean(axis=0), (len(world), 3)).copy())
    fitted = np.stack([rotation.apply(np.broadcast_to(p, translation.shape).copy())
                       + translation for p in local], axis=1)
    return {
        "translations": translation,
        "quaternionsXYZW": rotation.as_quat(),
        "contactResiduals": fitted-world,
        "spacingResiduals": lengths-local_length,
        "twistObserved": False,
        "admitted": False,
    }


def _dot(a, b):
    return np.sum(a*b, axis=-1, keepdims=True)


def _length(a):
    return np.linalg.norm(a, axis=-1, keepdims=True)


def _unit(a):
    length = _length(a)
    if np.any(length < 1e-8):
        raise ValueError("degenerate rack axis")
    return a / length


def _axes(points, names):
    at = lambda name: points[:, names.index(name)]
    lateral = _unit(at('right_shoulder') - at('left_shoulder'))
    spine = at('neck') - at('spine3')
    up = _unit(spine - lateral*_dot(spine, lateral))
    return lateral, up, np.cross(lateral, up)


def rack_line(points, names, radius, fraction):
    """Outermost tangent of the shaft to the projected posterior quad edges."""
    lateral, up, back = _axes(points, names)
    neck = points[:, names.index('neck')]
    height = fraction * _length(neck - points[:, names.index('spine3')])
    edges = upper_back_material_quads(points, names) - neck[:, None, None]
    x = _dot(edges, back[:, None, None])[..., 0]
    y = -_dot(edges, up[:, None, None])[..., 0]
    dx = np.roll(x, -1, axis=2) - x
    dy = np.roll(y, -1, axis=2) - y
    rel = height[:, None] - y
    # Maximize depth + circular cross-section along each finite edge.
    offset = radius*dx*np.sign(dy)/np.maximum(np.hypot(dx, dy), 1e-12)
    t = np.clip((rel+offset)/np.where(dy != 0, dy, 1.), 0., 1.)
    def surface(u):
        square = radius**2 - (rel - dy*u)**2
        return np.where(square >= 0, x+dx*u+np.sqrt(np.maximum(square, 0)), -np.inf)
    depth = np.maximum(surface(t), surface(0)).max(axis=(1, 2))
    if not np.all(np.isfinite(depth)):
        raise ValueError("rack outside upper back")
    return neck + back*depth[:, None] - up*height, lateral
