"""Infer a stationary padded support from a posterior contact hypothesis."""
import numpy as np
from scipy.spatial.transform import Rotation

from .render_geometry import native_torso_shell_geometry


def posterior_bench(contract):
    hints = ((contract or {}).get('bodySupportDiscoveryHints') or {}).get('required') or []
    return any(isinstance(h, dict) and h.get('surface') == 'bench'
               and h.get('region') in ('torso', 'upper_back', 'back') for h in hints)


def _unit(axis):
    length = np.linalg.norm(axis)
    if not np.isfinite(length) or length < 1e-6:
        raise ValueError('indeterminate bench orientation')
    return axis / length


def _pad(role, origin, axes, length, width, joints, depth):
    half = np.array([length/2, 0., width/2])
    pad = dict(shape='box', role='pad', start=(-half-[0., .055, 0.]).tolist(),
               end=half.tolist(), radius=.0275)
    pose = dict(translation=origin.tolist(), quaternionXYZW=Rotation.from_matrix(axes).as_quat().tolist())
    return dict(kind='BENCH', surfaceId=role, contacts={}, poses=[pose], parts=[pad],
                supportJoints=joints, supportDepthMeters=float(depth))


def infer_bench(points, names):
    """Fit one plane per pad for the entire clip, never a moving seat."""
    at = lambda key: points[:, names.index(key)]
    up = np.array([0., 1., 0.])
    shoulders = at('right_shoulder') - at('left_shoulder')
    width = np.median(np.linalg.norm(shoulders, axis=1))
    side = _unit(np.median(shoulders, axis=0)*[1., 0., 1.])
    forward = np.cross(up, side)
    hip = (at('left_hip')+at('right_hip'))/2
    spine = np.median(at('neck')-hip, axis=0)
    normal = _unit(np.cross(spine, side))
    if normal[1] < .05 or abs(normal @ forward) > .999:
        raise ValueError('posterior bench orientation not supported by pose')
    tangent = np.cross(normal, side)
    shell = native_torso_shell_geometry(points, names)['vertices']
    back = (shell @ normal).min(axis=1)
    seat = shell[:, :, 1].min(axis=1)
    # Choose the junction below the pelvis, then extend the backrest past
    # the head. Flat benches have no plane intersection.
    height = np.median(seat)
    level = np.median(back)
    hinge = np.median(hip, axis=0)
    hinge += up*(height-hinge[1])
    slope = normal @ forward
    if abs(slope) > .1:
        hinge += forward*np.clip((level-hinge@normal)/slope, -width*.6, width*.4)
    elif 'pelvis' in names and 'spine1' in names:
        # A near-flat bench has no observable hinge. Split under the lumbar
        # transition, not at the femoral heads beyond the seated shell.
        lumbar = np.median((at('pelvis') + at('spine1')) / 2, axis=0)
        hinge += forward * ((lumbar - hinge) @ forward)
    rear = hinge + normal*(level-hinge@normal)
    length = np.max((rear-at('head')) @ tangent)+width*.45
    seat_length = np.median(((at('left_knee')+at('right_knee'))/2-hinge) @ forward)*.56
    if length <= width or seat_length <= 0.:
        raise ValueError('unresolved bench footprint')
    pads = [
        _pad('backrest', rear-tangent*length/2, np.column_stack((tangent, normal, side)),
             length, width*.85, ['spine3'], np.median(at('spine3')@normal-back)),
        _pad('seat', hinge+forward*seat_length/2, np.column_stack((forward, up, side)),
             seat_length, width*.85, ['left_hip','right_hip'], np.median(hip[:,1]-seat)),
    ]
    # Each stationary pad must support the shell inside its own footprint.
    # A global torso minimum can be on the other pad, leaving the seat in air.
    for obj in pads:
        pose = obj['poses'][0]
        axes = Rotation.from_quat(pose['quaternionXYZW']).as_matrix()
        center = np.asarray(pose['translation'])
        gaps = _shell_gaps(shell, obj, center[None, :], axes[None, :, :])
        if not np.isfinite(gaps).all():
            raise ValueError('bench footprint misses torso shell')
        displacement = float((gaps.min() + gaps.max()) / 2)
        pose['translation'] = (center + displacement * axes[:, 1]).tolist()
        obj['supportDepthMeters'] -= displacement
        if obj['supportDepthMeters'] <= 0:
            raise ValueError('bench lies above support joints')
    return pads


def frame_bench(scene, floor):
    """Complete the frame once the native sole solver has established the floor."""
    if floor is None:
        return
    posts = []
    for obj in (scene or {}).get('objects', []):
        if not obj.get('supportJoints'):
            continue
        pose = obj['poses'][0]
        origin = np.asarray(pose['translation'])
        axes = Rotation.from_quat(pose['quaternionXYZW']).as_matrix()
        half = np.array(obj['parts'][0]['end'])
        sign = -1 if obj['surfaceId'] == 'backrest' else 1
        top = np.array([sign*half[0]*.45, -.055, 0.])
        bottom = top + axes.T @ np.array([0., floor+.022-(origin+axes@top)[1], 0.])
        foot = np.array([0., 0., half[2]*1.3])
        posts.append((obj, origin, axes, origin + axes @ bottom))
        for a, b in [(top, bottom), (bottom-foot, bottom+foot)]:
            obj['parts'].append(dict(shape='cylinder',role='frame',start=a.tolist(),
                                     end=b.tolist(),radius=.022))
    if len(posts) == 2:
        obj, origin, axes, first = posts[0]
        lift = np.array([0., .09, 0.])
        start = axes.T @ (first + lift - origin)
        end = axes.T @ (posts[1][3] + lift - origin)
        obj['parts'].append(dict(shape='cylinder', role='frame', start=start.tolist(),
                                 end=end.tolist(), radius=.022))


def contact_errors(points, names, pads):
    shell = native_torso_shell_geometry(points, names)['vertices']
    for obj, center, axes in pads:
        yield _shell_gaps(shell, obj, center, axes)


def _shell_gaps(shell, obj, center, axes):
    local = (shell-center[:,None]) @ axes
    half = np.asarray(obj['parts'][0]['end'])
    within = (np.abs(local[:,:,0]) <= half[0]) & (np.abs(local[:,:,2]) <= half[2])
    return np.min(np.where(within, local[:,:,1], np.inf), axis=1)
