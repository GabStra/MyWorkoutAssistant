"""Source-bound bilateral FECO evidence and material sole constraints."""

import numpy as np
from scipy.spatial.transform import Rotation

from exercise_motion_pkg.render_geometry import NATIVE_SHOE_SOLE_RING_VERTICES
from exercise_motion_pkg.caching.feco_evidence import CHECKPOINT, REGION_SIZES, _digest, dense_review_evidence
from exercise_motion_pkg.material_axes import material_axes, world_rotations
from exercise_motion_pkg.shoe_geometry import foot_scale_from_pose, shoe_vertices

SIDES = ('left', 'right')


def measure_contact(video, pose, support, execution):
    # The caller matches the clip hash before the optional visual review
    # or this mandatory bilateral measurement can consume the source.
    digest = pose['sourceVideoSha256']
    if support.get('sourceVideoSha256', digest) != digest:
        raise ValueError('feco_support_video_mismatch')
    steps = []
    dense = dense_review_evidence(video, pose, digest, steps)
    if dense is None:
        raise ValueError('bilateral_feco_unavailable: ' + (','.join(steps) or 'model_not_configured'))
    evidence = {'version': 1, 'sourceVideoSha256': digest, 'poseDigest': _digest(pose),
                'checkpoint': CHECKPOINT, 'predictionDigest': _digest(dense['feet']),
                'sides': {}, 'fullSole': {}}
    for side in SIDES:
        rows = dense['feet'][side]
        if not any(rows):
            raise ValueError(f'feco_{side}_foot_unobserved')
        states = [None if row is None else
                  [row[key] for key in REGION_SIZES] for row in rows]
        full = [row is not None and all(2 * row[k] >= n for k, n in dense['regionSizes'].items())
                for row in rows]
        evidence['sides'][side] = {'regionalCounts': states, 'fullFrames': sum(full)}
        # A continuous episode, not a vote over a rep: never merge an
        # observed heel lift, pivot or flight into a stationary constraint.
        if len(rows) >= 3 and all(full):
            evidence['fullSole'][side] = 'dense_full_contact'
    observed = (support.get('bodySupportObservation') or {}).get('observation') or {}
    if len(evidence['fullSole']) == 1 and execution.get('legs') == 'mirrored':
        side = next(s for s in SIDES if s not in evidence['fullSole'])
        if (observed.get(side+'Foot') == 'stationary_full_sole'
                and observed.get(side+'FootContactContinuity') == 'continuous'
                and evidence['sides'][side]['fullFrames'] >= 3
                and all(observed.get(k) == 'stationary_support' for k in ('pelvis','upperBack'))
                and not (set((support.get('footPatchEvidence', {}).get('feet', {}).get(side)
                              or {}).get('states', [])) & {'airborne', 'heel_only'})):
            evidence['fullSole'][side] = 'inferred_mirrored_stationary_support'
    evidence['stationary'] = []
    for side in SIDES:
        ankle = side + '_ankle'
        samples = [f['joints'][ankle][:2] for f in pose.get('frames', [])
                   if f.get('jointConfidence', {}).get(ankle, 0.) > .5]
        still = (len(samples) >= max(3, .9 * len(pose['frames']))
                 and np.max(np.ptp(samples, axis=0)) < .01
                 and observed.get(side+'FootSurfaceMotion') != 'moving')
        # A partial regional mask need not mean a release. Require positive
        # evidence in every region on every frame, a declared fixed stance
        # and a separate continuous, horizontal ground observation.
        counts = evidence['sides'][side]['regionalCounts']
        if (still and side not in evidence['fullSole']
                and execution.get('stance') == 'stationary_bilateral'
                and observed.get(side+'Foot') == 'stationary_full_sole'
                and observed.get(side+'FootSurface') == 'ground'
                and observed.get(side+'FootSurfaceOrientation') == 'horizontal'
                and observed.get(side+'FootContactContinuity') == 'continuous'
                and observed.get(side+'FootSurfaceMotion') == 'stationary'
                and all(row and min(row) > 0 for row in counts)
                and evidence['sides'][side]['fullFrames'] > len(counts) / 2):
            evidence['fullSole'][side] = 'continuous_regions_and_observed_full_sole'
        if still and side in evidence['fullSole']:
            evidence['stationary'].append(side)
    return evidence


def missing_bilateral_evidence(payload):
    """Legacy fits of a source-bound native rig need a fresh contact pass."""
    pose = payload.get('sourcePoseReference') or {}
    if not (pose.get('sourceVideoSha256') and pose.get('coordinateSpace') == 'normalized_image_xy'
            and (payload.get('nativeFootGeometry') or payload.get('sourceFootMarkerPrior'))):
        return False
    receipt = (payload.get('sourceFootSupportEvidence') or {}).get('fecoContact') or {}
    if (receipt.get('sourceVideoSha256') != pose['sourceVideoSha256']
            or receipt.get('checkpoint') != CHECKPOINT or receipt.get('version') != 1
            or receipt.get('poseDigest') != _digest(pose)):
        return True
    for side in SIDES:
        counts = ((receipt.get('sides') or {}).get(side) or {}).get('regionalCounts') or []
        if len(counts) != len(pose['frames']) or not any(counts):
            return True
    return False


def reconcile_ground_support(payload):
    """Resolve source-space support before scene inference, retaining the raw observations."""
    support = payload.get('sourceFootSupportEvidence') or {}
    receipt = support.get('fecoContact') or {}
    pose = payload.get('sourcePoseReference') or {}
    digest = pose.get('sourceVideoSha256')
    body = support.get('bodySupport') or {}
    observed = support.get('bodySupportObservation') or {}
    if (not (payload.get('nativeFootGeometry') or payload.get('sourceFootMarkerPrior'))
            or not isinstance(receipt.get('fullSole'), dict)
            or not digest or support.get('motionSpaceMapping') or body.get('status') != 'confirmed'
            or any(row.get('sourceVideoSha256') != digest for row in (support, body, observed, receipt))
            or pose.get('coordinateSpace') != 'normalized_image_xy' or missing_bilateral_evidence(payload)):
        return
    answer = observed.get('observation') or {}
    feet = support.get('feet') or {}
    frames = pose.get('frames') or []
    for side, other in (('left', 'right'), ('right', 'left')):
        knee, ankle, opposite = side + '_knee', side + '_ankle', other + '_ankle'
        record = feet.get(side) or {}
        # A dense sole mask plus independent, full-duration stationary ankle
        # and toe tracks establishes a plant even when one ankle sample jitters.
        if (receipt.get('fullSole', {}).get(side) == 'dense_full_contact'
                and side not in receipt.get('stationary', [])
                and answer.get(side + 'FootSurfaceMotion') == 'stationary'
                and any(row.get('contactMotion') == 'stationary'
                        and row.get('startRatio') == 0 and row.get('endRatio') == 1
                        and row.get('sampleCount') == len(frames)
                        for row in record.get('contactIntervals', []))
                and any(row.get('jointName') == side + '_foot'
                        and row.get('startRatio') == 0 and row.get('endRatio') == 1
                        and row.get('source') == 'exact_visual_contact_and_independent_stationary_toe'
                        for row in support.get('contacts', []))):
            receipt.setdefault('stationary', []).append(side)
            receipt.setdefault('stationaryBasis', {})[side] = 'dense_sole_and_stationary_ankle_and_toe'
        if (len(frames) < 6 or knee not in body.get('stationaryJoints', [])
                or answer.get(side + 'KneeContactSurface') not in ('bench', 'raised_surface')
                or record.get('contactIntervals') or record.get('continuousSupport')
                or side in receipt['fullSole'] or other not in receipt['fullSole']
                or support.get('visibleContactEvidence') or support.get('stationarySoleIntervalReview')):
            continue
        # A stationary toe pixel does not prove a ground contact. Require the
        # entire limb to be at the supported knee level, well above the other
        # ankle, and no loaded FECO region at any exposure (91 toe vertices).
        counts = receipt['sides'][side]['regionalCounts']
        if not all(row and len(row) == 3 and row[0] == row[1] == 0 and 2 * row[2] < 91
                   for row in counts):
            continue
        def raised(frame):
            joints = frame.get('joints') or {}
            if not all(frame.get('jointConfidence', {}).get(k, 0) > .5 and k in joints
                       for k in (knee, ankle, opposite)):
                return False
            y = joints[ankle][1]
            return joints[opposite][1] - y > max(.1, 2 * abs(joints[knee][1] - y))

        if not all(raised(frame) for frame in frames):
            continue
        contacts = support.get('contacts', [])
        rejected = [item for item in contacts if item.get('jointName') == side + '_foot'
                    and item.get('surfaceKind') == 'ground'
                    and item.get('source') == 'exact_visual_contact_and_independent_stationary_toe']
        if not rejected:
            continue
        record['groundContactConflict'] = dict(reason='elevated_ankle_at_supported_knee',
                                               rejectedContacts=rejected, sourceVideoSha256=digest)
        support['contacts'] = [item for item in contacts if item not in rejected]


def stationary_sole_sides(payload, evidence):
    """Join independent ankle stationarity to dense contact on the same clock.

    A regional mask alone says nothing about sliding. The full source interval
    and the approved stance are both required. Never author an observed XYZ.
    """
    from exercise_motion_pkg.contact_constraints import INFERRED_SUPPORT_MIN_ANKLE_CONFIDENCE, rig_feco_contact

    pose = payload.get('sourcePoseReference') or {}
    frames = pose.get('frames') or []
    count = len(frames)
    if ((payload.get('canonicalExecution') or {}).get('stance') != 'stationary_bilateral'
            or payload.get('groundContactMode') != 'continuous'
            or payload.get('elevatedSupportSurfaces')
            or not evidence or evidence.get('elevatedSupportSurfaces')
            or evidence.get('temporalResolutionSufficient') is not True
            or not (payload.get('nativeFootGeometry') or payload.get('sourceFootMarkerPrior'))
            or pose.get('coordinateSpace') != 'normalized_image_xy'
            or not pose.get('sourceVideoSha256')
            or evidence.get('sourceVideoSha256') != pose['sourceVideoSha256']
            or count < 3 or len(payload.get('frames') or []) != count
            or missing_bilateral_evidence(payload)):
        return set()
    keys = payload['frames']
    times = [key.get('sourceTimeSec') for key in keys]
    clock = [frame.get('sourceTimeSec') for frame in frames]
    if (not all(type(t) in (float, int) and np.isfinite(t) for t in times + clock)
            or not np.all(np.diff(times) > 0)
            or not np.allclose(np.diff(times), np.diff(clock), atol=1e-6, rtol=0)):
        return set()
    for source, key in zip(frames, keys):
        if (key.get('syntheticLoopBridge') or type(key.get('sourceFrameIndex')) is not int
                or key['sourceFrameIndex'] != source.get('sourceParentFrameIndex')
                or source.get('sourceVideoSha256') != pose['sourceVideoSha256']):
            return set()
    receipt = rig_feco_contact(payload)
    observed = evidence.get('bodySupportObservation') or {}
    answer = observed.get('observation') or {}
    timeline = []
    if 'contactTimeline' in observed:
        from exercise_motion_pkg.support_answers import validated_body_support_contact_timeline
        timeline = validated_body_support_contact_timeline(
            observed, expected_video_sha256=pose['sourceVideoSha256'])
        if not isinstance(timeline, list):
            return set()
    result = set()
    for side in SIDES:
        stats = receipt['sides'][side]
        rows = stats['regionalCounts']
        if ((receipt.get('fullSole') or {}).get(side) != 'dense_full_contact'
                or stats.get('fullFrames') != count
                or not all(isinstance(row, list) and len(row) == 3 and all(
                    type(value) is int and size <= 2 * value <= 2 * size
                    for value, size in zip(row, REGION_SIZES.values())) for row in rows)):
            continue
        foot = (evidence.get('feet') or {}).get(side) or {}
        patch = ((evidence.get('footPatchEvidence') or {}).get('feet') or {}).get(side) or {}
        if (foot.get('supportSplitByUnresolvedFootPatch') is not True
                or foot.get('returningAnkleLiftSampleRange') or foot.get('groundContactConflict')
                or any(row.get('side') == side and (row.get('landmark') == 'foot'
                       or row.get('jointName') == side+'_ankle'
                       or row.get('contactRegion') == 'foot') for row in timeline)
                or any(contact.get('jointName') in (side+'_ankle', side+'_foot')
                       for name in ('contacts', 'supportContacts') for contact in evidence.get(name) or [])
                or answer.get(side+'Foot') not in (None, 'stationary_full_sole', 'unknown')
                or answer.get(side+'FootSurfaceOrientation') not in (None, 'horizontal', 'unknown')
                or answer.get(side+'FootSurfaceMotion') not in (None, 'stationary', 'unknown')
                or answer.get(side+'FootSurface') not in (None, 'ground', 'unknown')
                or answer.get(side+'FootContactContinuity') not in (None, 'continuous', 'unknown')
                or set(patch.get('states') or ()) - {'unknown', 'full_sole'}):
            continue
        if any(row.get('jointName') == side+'_ankle' and row.get('contactMotion') == 'stationary'
               and row.get('startFrame') == 0 and row.get('endFrame') == count-1
               and row.get('sampleCount') == count and row.get('startRatio') == 0.
               and row.get('endRatio') == 1.
               and row.get('sourceStartSample') == 0 and row.get('sourceEndSample') == count-1
               and row.get('sourceTimeBasis') == 'absolute_source_video'
               and row.get('sourceStartTimeSec') == times[0] and row.get('sourceEndTimeSec') == times[-1]
               and type(row.get('confidence')) in (float, int)
               and INFERRED_SUPPORT_MIN_ANKLE_CONFIDENCE <= row['confidence'] <= 1.
               and foot.get('contactIntervals') == [row]
               for row in evidence.get('footContactCandidates') or []):
            result.add(side)
    return result


def _stance_centers(points, names, side, loads, *, materialize=False):
    """Mass centers in the sagittal plane, before the second leg is mirrored."""
    from exercise_motion_pkg.anatomy_constraints import body_center_of_mass
    from exercise_motion_pkg.equipment_geometry import rack_line

    # Mirroring leaves height and forward position unchanged. Do not mix
    # the unconstrained seed leg into the body mass estimate.
    mirrored = points.copy()
    other = 'left' if side == 'right' else 'right'
    for joint in ('hip', 'knee', 'ankle', 'foot'):
        mirrored[:, names.index(other+'_'+joint)] = points[:, names.index(side+'_'+joint)]
    centers = [body_center_of_mass(mirrored, names)]
    for obj in loads:
        if materialize and 'rackFraction' in obj:
            center, _ = rack_line(points, names, obj['parts'][0]['radius'], obj['rackFraction'])
        else:
            center = points[:, [names.index(joint) for joint in obj['contacts']]].mean(axis=1)
        centers.append(center)
    return np.stack(centers, axis=1)


def _support_moment(distance, height, acceleration):
    """Pitch moment per unit weight and its derivatives at the sole center."""
    from scipy import sparse
    horizontal = acceleration @ distance
    vertical = 1. + acceleration @ height
    moment = distance * vertical - height * horizontal
    dx = sparse.diags(vertical) - sparse.diags(height) @ acceleration
    dy = sparse.diags(distance) @ acceleration - sparse.diags(horizontal)
    return moment, dx, dy


def _refine_stance(problem, close, initial, side, trajectory, hold_weights, smooth, support, equipment):
    """Fit the closed chain in place, measuring holds in the moving body frame."""
    from scipy import sparse
    from scipy.sparse.linalg import spsolve
    from exercise_motion_pkg.fit_observations import (
        SUPPORT_ARTICULATION_MINIMUM_PRESERVED_RATIO, body_relative_points, hinge_coordinates,
        transported_hinge_dots,
    )
    from exercise_motion_pkg.anatomy_constraints import ARTICULATIONS, angles, torso_bend_floor

    rig = problem.rig
    reference = problem.admission_context['reference']
    count = len(initial)
    # The other leg is mirrored only after closure. Its seed is not a degree of freedom.
    other = 'left' if side == 'right' else 'right'
    excluded = {other + '_' + joint for joint in ('hip', 'knee', 'ankle', 'foot')}
    joints = [i for i, name in enumerate(rig.names) if name not in excluded and i != rig.root]
    hip, knee, ankle, foot = (rig.names.index(side+'_'+j) for j in ('hip', 'knee', 'ankle', 'foot'))
    source = angles(reference[:, knee], reference[:, ankle], reference[:, foot])
    bend = angles(reference[:, hip], reference[:, knee], reference[:, ankle])
    # Keep interpolation room inside the immutable angles and knee envelope.
    lower = np.column_stack((source - np.deg2rad(14.5), np.maximum(bend.min()-.01, bend-.15)))
    upper = np.column_stack((source + np.deg2rad(14.5), np.minimum(bend.max()+.01, bend+.15)))

    source_parent, source_bend, reliability = hinge_coordinates(reference, rig.names)
    hinges = [label for label, *_ in ARTICULATIONS if label.endswith(('_knee', '_elbow'))]
    column = hinges.index(side+'_knee')
    origin, forward = support
    objects = ((equipment or {}).get('scene') or {}).get('objects', [])
    loads = [obj for obj in objects if obj.get('contacts')
             and all(joint.endswith('_hand') for joint in obj['contacts'])]

    hips = [rig.names.index(s+'_hip') for s in ('left', 'right')]
    shoulders = [rig.names.index(s+'_shoulder') for s in ('left', 'right')]
    spine = rig.names.index('spine1')

    def torso(points):
        return points[:, hips].mean(1), points[:, spine], points[:, shoulders].mean(1)

    anatomy = problem.admission_context.get('anatomyReference', reference)
    minimum_bend = torso_bend_floor(*torso(anatomy))

    def features(change):
        points = rig.decode(close(change))
        root = points[:, rig.root]
        relative = points[:, joints] - root[:, None]
        body = body_relative_points(points, rig.names)[:, joints]
        parent, direction, sine = hinge_coordinates(points, rig.names)
        dots = transported_hinge_dots(source_parent, source_bend, parent, direction)
        plane = np.arccos(dots[:, column].clip(-1., 1.))
        plane *= np.minimum(1., sine[:, column]/.26) * (reliability[:, column] > .25)
        # A smooth barrier inside the anatomical floor leaves interpolation
        # room when the pelvis counter-rotates to follow a source reversal.
        slack = angles(*torso(points)) - minimum_bend
        bend_cost = .01 * np.logaddexp(0., 1. - slack / .01)
        centers = _stance_centers(points, rig.names, side, loads) - origin
        return np.column_stack((root, relative.reshape(count, -1), body.reshape(count, -1),
                                plane, bend_cost, centers @ forward, centers[:, :, 1], change))

    # Ankle, knee, lateral offset, neck pitch, pelvis pitch and torso pitch.
    penalties = [.06, .12, 1.8, 1., .14, .12]
    size = len(penalties)
    change = np.zeros((count, size))
    target = features(change)
    target[:, :3] = trajectory[:, rig.root] + (target[:, :3] - trajectory[:, rig.root]).mean(axis=0)
    width = 3 * len(joints)
    target[:, 3:3+width] = (trajectory[:, joints] - trajectory[:, rig.root, None]).reshape(count, -1)
    identity = sparse.eye(count, format='csr')
    difference = identity - identity[np.roll(np.arange(count), 1)]
    if not problem.cyclic:
        difference = difference[1:]
    third = difference
    for _ in range(2):
        third = difference @ third if problem.cyclic else third[1:] - third[:-1]
    columns = sparse.eye(target.shape[1], format='csr')

    def rows(operator, start, stop=None):
        return sparse.kron(operator, columns[start:stop], format='csr')

    weights = hold_weights[:, joints, 0]
    if problem.cyclic:
        weights = np.vstack((np.zeros(len(joints)), weights))
    plane = 3 + 2*width
    settle = sparse.diags(weights.repeat(3, axis=1).ravel()) @ rows(difference, 3+width, plane)
    bodies = 1 + len(loads)
    start = plane + 2
    distance = rows(identity, start, start+bodies)
    height = rows(identity, start+bodies, -size)
    # No measured mass ratio is needed. A weighted combination stays over
    # support when the body and carried loads each do so independently.
    center_weights = np.tile([.8] + [.95]*len(loads), count)
    balance = sparse.diags(center_weights) @ distance
    # Central second differences in g units. Open endpoints have no
    # two-sided acceleration estimate and retain the static objective.
    second = -difference.T @ difference
    if not problem.cyclic:
        mask = np.ones(count)
        mask[[0, -1]] = 0.
        second = sparse.diags(mask) @ second
    acceleration = sparse.kron(second, sparse.eye(bodies), format='csr') * (problem.fps**2/9.81)
    parameters = rows(identity, -size)
    # Spread the excursion correction over the turning phases. A point
    # constraint can recover the entire missing range with a brief lunge.
    ankle_track = initial[:, 0]
    ankle_changes = parameters[::size]
    turning = np.zeros(count)
    # Planting the shoe can move the extrema. Restore the missing range
    # at the source turns, measuring the seed at those same instants.
    high, low = source.argmax(), source.argmin()
    turning[high] += 1.
    turning[low] -= 1.
    # Reflect an endpoint peak so its weight still sums to one on an open clip.
    excursion = sparse.csr_matrix(smooth(turning, boundary='reflect')) @ ankle_changes
    required = (SUPPORT_ARTICULATION_MINIMUM_PRESERVED_RATIO + .01) * np.ptp(source)
    deficit = max(0., required - (ankle_track[high] - ankle_track[low]))
    rate = problem.fps / 30.
    fit = sparse.vstack((
        rows(identity, 0, 3), .36 * rows(identity, 3, 3+width),
        sparse.diags(np.tile(penalties, count)) @ parameters))
    # Track both ends of the torso in world space. Relative pose alone
    # cannot distinguish a coordinated lean from a translating upper body.
    pelvis_velocity = rows(difference, 0, 3)
    neck = 3 + 3 * joints.index(rig.names.index('neck'))
    neck_velocity = pelvis_velocity + rows(difference, neck, neck+3)
    pace = 14 * rate * sparse.vstack((pelvis_velocity, neck_velocity))
    # Track signed angular velocity, giving slow reversals extra weight.
    # Measure speed in radians per second so the weighting is FPS independent.
    def articulation_timing(column, reference_track, weight):
        track = smooth(reference_track)
        speed = np.abs(difference @ track) * problem.fps
        timing = sparse.diags(6. + 24. / (1. + (speed / .2)**2)) @ difference * (rate * weight)
        return timing @ parameters[column::size], timing @ (track - initial[:, column])

    ankle_rate, ankle_goal = articulation_timing(0, source, 1.)
    # The knee already has a source bend envelope. Allow it to accommodate
    # the planted ankle while tracking its own, often later, reversal.
    knee_rate, knee_goal = articulation_timing(1, bend, .5)
    regularity = sparse.vstack((28 * rate**3 * rows(third, 0, 3+width), 145 * rate * settle))
    # Opposing pelvis and torso accelerations can cancel at keys but
    # produce a moment spike after independent rotation interpolation.
    pitch_acceleration = 6 * rate**2 * rows(second, -2)
    regularity = sparse.vstack((regularity, .4 * rows(identity, plane, plane+1),
                                2 * rows(identity, plane+1, plane+2), balance, pitch_acceleration))
    operator = sparse.vstack((fit, regularity, 30 * excursion, ankle_rate, knee_rate, pace),
                             format='csr')
    goal = np.r_[fit @ target.ravel(), np.zeros(regularity.shape[0]), 30 * deficit,
                 ankle_goal, knee_goal, pace @ smooth(target).ravel()]

    # Fit the same constant translation gauge as trajectory_fit_evidence.
    # Anchoring it at the seed would penalize moving the body over its feet.
    translation = sparse.kron(np.ones((count, 1)), sparse.eye(3))
    # Closure is frame-local. Simultaneous per-channel perturbations give all the
    # diagonal blocks before the temporal differences couple adjacent keys.
    for _ in range(10):
        values = features(change)
        blocks = np.stack([(features(change + step) - values) / 1e-5
                           for step in np.eye(size) * 1e-5], axis=2)
        jacobian = sparse.bsr_matrix((blocks, np.arange(count), np.arange(count+1)),
                                     shape=(values.size, change.size)).tocsr()
        # Differentiate at the grips, but evaluate the actual shelf each
        # iteration. Its smoothed material axes span neighboring keys.
        if any('rackFraction' in obj for obj in loads):
            centers = _stance_centers(rig.decode(close(change)), rig.names, side, loads,
                                      materialize=True) - origin
            values[:, start:start+bodies] = centers @ forward
            values[:, start+bodies:-size] = centers[:, :, 1]
        moment, dx, dy = _support_moment(distance @ values.ravel(), height @ values.ravel(),
                                         acceleration)
        angles_now = initial[:, :2] + change[:, :2]
        excess = (angles_now - np.clip(angles_now, lower, upper)).ravel()
        active = np.flatnonzero(excess)
        bounds = parameters[size * (active // 2) + active % 2]
        matrix = sparse.vstack((operator, 20 * bounds, dx @ distance + dy @ height)) @ jacobian
        residual = np.r_[operator @ values.ravel() - goal, 20 * excess[active], moment]
        gauge = sparse.vstack((translation, sparse.csr_matrix((len(residual)-count*3, 3))))
        matrix = sparse.hstack((matrix, gauge), format='csr')
        step = spsolve(matrix.T @ matrix, matrix.T @ residual)[:-3].reshape(change.shape)
        # Dampen steps near extension, where the cone intersection is ill-conditioned.
        change -= .6 * step
        if np.max(np.abs(step)) < 1e-5:
            break
    return close(change)


def close_mirrored_stance(problem, coordinates, side, anchor_frame, trajectory, hold_weights, equipment=None):
    """Place one level stance and recover the pelvis from the articulated leg.

    For a fixed shoe, the shin lies on a cone around the foot direction.
    The knee angle gives a second cone for the thigh. Intersect each with
    its lateral plane, keeping the hip plane stationary through the cycle.
    """
    from scipy.ndimage import gaussian_filter1d
    from exercise_motion_pkg.anatomy_constraints import ARTICULATIONS, angles
    from exercise_motion_pkg.supported_contact_rig import _shortest_rotations

    rig = problem.rig
    names = rig.names
    hip, knee, ankle, foot = (names.index(side+'_'+j) for j in ('hip', 'knee', 'ankle', 'foot'))
    points = rig.decode(coordinates)
    world = rig.global_rotations(coordinates)
    reference = problem.admission_context['reference']
    row = points[anchor_frame]
    lateral = row[names.index('right_hip')] - row[names.index('left_hip')]
    lateral /= np.linalg.norm(lateral)
    up = np.array([0., 1., 0.])
    forward = np.cross(up, lateral)
    sole = row[foot] - row[ankle]
    if sole @ forward < 0:
        forward = -forward

    def smooth(values, *, boundary='nearest', seconds=.1):
        return gaussian_filter1d(values, seconds * problem.fps, axis=0,
                                 mode='wrap' if problem.cyclic else boundary)

    def segment(vector, axis, angle, width, branch):
        length = np.linalg.norm(vector, axis=1)
        radius = np.sqrt(np.maximum(0., length**2 - width**2))
        unit = axis / np.linalg.norm(axis, axis=1, keepdims=True)
        cosine = ((length * np.cos(angle) - width * (unit @ lateral))
                  / np.maximum(radius * np.hypot(unit @ forward, unit @ up), 1e-12))
        theta = np.arctan2(unit @ up, unit @ forward) + branch * np.arccos(cosine.clip(-1., 1.))
        return (width[:, None] * lateral + radius[:, None] * (
            np.cos(theta)[:, None] * forward + np.sin(theta)[:, None] * up))

    shin = points[:, knee] - points[:, ankle]
    thigh = points[:, hip] - points[:, knee]
    flat = angles(shin, np.zeros_like(shin), np.broadcast_to(sole, shin.shape))
    source = angles(reference[:, knee], reference[:, ankle], reference[:, foot])
    # Leave an interior degree for interpolation. Admission still evaluates
    # the original immutable bounds on both legs at every production sample.
    limit = np.deg2rad(next(t for label, *_, t in ARTICULATIONS if label == side+'_ankle') - 1.)
    bend = angles(reference[:, hip], reference[:, knee], reference[:, ankle])
    # Center the required correction across the clip. Split the remaining
    # angle between the two links so a local ankle bound does not rotate
    # the whole chain about the sole and displace the pelvis on ascent.
    correction = source + np.clip(flat-source, -limit, limit) - flat
    offset = .5 * (correction.min() + correction.max())
    target = np.clip(flat + offset, source-limit, source+limit)
    bend += .5 * (target-flat-offset)
    initial = np.column_stack((smooth(target), smooth(bend), smooth(shin @ lateral)))
    span = (row[hip] - row[ankle]) @ lateral
    pelvis = coordinates.copy()
    # Smooth local rotations before fitting the chain, so a change of
    # spine curvature cannot move the load abruptly between keys.
    def smooth_rotation(slot, seconds):
        rotations = Rotation.from_rotvec(pelvis[:, slot:slot+3])
        base = rotations[0]
        local = (rotations * base.inv()).as_rotvec()
        return Rotation.from_rotvec(smooth(local, seconds=seconds)) * base

    slot = rig.slots[rig.root]
    root_rotation = smooth_rotation(slot, .1)
    for joint in ('spine2', 'spine3'):
        index = rig.slots[names.index(joint)]
        # Only pitch belongs to this sagittal solve. Preserve twist and side bend.
        local = Rotation.from_rotvec(pelvis[:, index:index+3])
        correction = (smooth_rotation(index, .05) * local.inv()).as_rotvec()
        correction[:, 1:] = 0.
        pelvis[:, index:index+3] = (Rotation.from_rotvec(correction) * local).as_rotvec()
    root_slot = slice(slot, slot+3)
    spine = rig.slots[names.index('spine1')]
    spine_slot = slice(spine, spine+3)
    spine_rotation = Rotation.from_rotvec(pelvis[:, spine_slot])
    neck_slot = rig.slots[names.index('neck')]
    # Transport the stance frame with the shin. The seed's free axial twist
    # jumps at the seam and bows the interpolated foot even with exact keys.
    anchor_shin = np.broadcast_to(-shin[anchor_frame], shin.shape)

    def close(change):
        angle, flexion = (initial[:, :2] + change[:, :2]).T
        # The knee's offset from the hip-ankle line shrinks as it extends.
        radius = np.cos(flexion / 2)
        width = span/2 + (initial[:, 2] - span/2 + change[:, 2]*radius) * (
            radius / np.maximum(np.cos(initial[:, 1]/2), 1e-6))
        lower = segment(shin, np.broadcast_to(sole, shin.shape), angle, width, 1.)
        upper = segment(thigh, -lower, flexion, span - lower @ lateral, -1.)
        result = pelvis.copy()
        result[:, neck_slot] += change[:, 3]
        # Express torso pitch independently of the pelvis. The arms and
        # any bound equipment follow the torso through forward kinematics.
        tilt = Rotation.from_rotvec(np.outer(change[:, 4], [1., 0., 0.]))
        torso = Rotation.from_rotvec(np.outer(change[:, 5], [1., 0., 0.]))
        root = root_rotation * tilt
        result[:, root_slot] = root.as_rotvec()
        result[:, spine_slot] = (tilt.inv() * torso * spine_rotation).as_rotvec()
        result[:, :3] = row[ankle] + lower + upper - root.apply(rig.offsets[hip])
        parent = root.as_matrix()
        for joint, rotation in (
                (knee, _shortest_rotations(-upper, -thigh) @ world[knee]),
                (ankle, _shortest_rotations(-lower, anchor_shin) @ world[ankle][anchor_frame]),
                (foot, world[foot][anchor_frame])):
            slot = rig.slots[joint]
            result[:, slot:slot+3] = Rotation.from_matrix(parent.transpose(0, 2, 1) @ rotation).as_rotvec()
            parent = rotation
        return result

    origin = row[ankle] + .5 * sole
    if getattr(problem, 'geometry', None) and getattr(rig, 'material_frames', None):
        from exercise_motion_pkg.fit_identity import _sampling_payload
        sampling = _sampling_payload(rig, coordinates)
        axes = material_axes(sampling, [anchor_frame], coordinates=coordinates[[anchor_frame]])
        vertices = sole_vertices(points[[anchor_frame]], names, axes, problem.geometry, side)[0]
        extent = (vertices - origin) @ forward
        origin += .5 * (extent.min() + extent.max()) * forward
        origin[1] = problem.floor
    result = _refine_stance(problem, close, initial, side, trajectory, hold_weights, smooth,
                            (origin, forward), equipment)
    # Canonical mirroring sets the bone direction but retains axial twist.
    # Anchor the model shoe too, or its free seed twist bows the sole between keys.
    other = 'left' if side == 'right' else 'right'
    other_foot = names.index(other+'_foot')
    parent = rig.global_rotations(result)[names.index(other+'_ankle')]
    index = rig.slots[other_foot]
    local = parent.transpose(0, 2, 1) @ world[other_foot][anchor_frame]
    result[:, index:index+3] = Rotation.from_matrix(local).as_rotvec()
    return result


def condition_reference(points, names, native, sides):
    """Keep the original shin, foot length and yaw; infer only load-bearing pitch."""
    result = points.copy()
    for side in sides:
        geometry = native['sides'][side]
        delta = np.subtract(geometry['toeFromAnkleLocalMeters'], geometry['heelFromAnkleLocalMeters'])
        pitch = np.arctan2(-delta[2], delta[0])
        ankle, foot = (names.index(side+'_'+j) for j in ('ankle', 'foot'))
        axis = points[:, foot] - points[:, ankle]
        length = np.linalg.norm(axis, axis=1, keepdims=True)
        axis[:, 1] = 0.
        norm = np.linalg.norm(axis, axis=1, keepdims=True)
        if np.min(norm) < 1e-6:
            raise ValueError('feco_unresolved_heading')
        direction = axis / norm * np.cos(pitch)
        direction[:, 1] = np.sin(pitch)
        result[:, foot] = points[:, ankle] + length * direction
    return result


def level_soles(rig, points, native, sides, stationary=()):
    """Rotate the foot offset in ankle space without displacing the ankle."""
    from exercise_motion_pkg.sole_orientation import _flat_sole_foot_pitch
    from exercise_motion_pkg.native_foot_geometry import native_foot_bone_frame
    names = rig['jointNames']
    q = np.array(rig['coordinates'], dtype=float)
    axes = material_axes(rig, np.arange(len(q)), coordinates=q)
    world = world_rotations(rig, q)
    scale = foot_scale_from_pose(points[0], names)
    for side in sides:
        ankle, foot = (names.index(side+'_'+j) for j in ('ankle', 'foot'))
        forward, lateral, up, length = native_foot_bone_frame(
            points[:, ankle], points[:, foot], axes[side])
        horizontal = forward.copy()
        horizontal[:, 1] = 0.
        norm = np.linalg.norm(horizontal, axis=1, keepdims=True)
        if np.min(norm) < 1e-6:
            raise ValueError('feco_unresolved_heading')
        horizontal /= norm
        if side in stationary:
            heading = np.median(horizontal, axis=0)
            if np.linalg.norm(heading) < 1e-6:
                raise ValueError('feco_unresolved_stationary_heading')
            horizontal[:] = heading / np.linalg.norm(heading)
        target_side = np.cross(horizontal, [0., 1., 0.])
        pitch = _flat_sole_foot_pitch(np.arctan2(horizontal[0, 0], horizontal[0, 2]),
                                      float(length[0, 0]), target_side[0], scale, native['sides'][side])
        if pitch is None:
            raise ValueError('feco_nonplanar_sole')
        target = horizontal * np.cos(pitch)
        target[:, 1] = np.sin(pitch)
        basis = np.stack((forward, up, lateral), axis=-1)
        desired = np.stack((target, np.cross(target_side, target), target_side), axis=-1)
        rotation = desired @ basis.transpose(0, 2, 1)
        parent = world[ankle]
        local = parent.transpose(0, 2, 1) @ rotation @ world[foot]
        slot = 3 + 3 * rig['rotationJointNames'].index(names[foot])
        q[:, slot:slot+3] = Rotation.from_matrix(local).as_rotvec()
    return q


def sole_vertices(points, names, axes, native, side):
    vertices = shoe_vertices(points[:, names.index(side+'_ankle')],
                             points[:, names.index(side+'_foot')], axes[side],
                             None, foot_scale_from_pose(points[0], names),
                             native_geometry=native['sides'][side])
    return vertices[:, NATIVE_SHOE_SOLE_RING_VERTICES, :]


def infer_contact_floor(payload, points, sides):
    rig = payload['fixedRig']
    axes = material_axes(rig, np.arange(len(points)), coordinates=np.asarray(rig['coordinates']))
    heights = np.array([sole_vertices(points, payload['jointNames'], axes,
                                     payload['nativeFootGeometry'], side)[:, :, 1] for side in sides])
    return float((heights.min() + heights.max()) / 2.)


def validate_contact(payload, points, cursors, evidence, limit, axes=None):
    sides = evidence['fullSole']
    if not sides:
        return {'passed': True, 'required': False, 'reason': 'no_continuous_full_sole'}
    floor = payload.get('renderFloorY')
    if floor is None or 'materialFrames' not in payload['fixedRig']:
        return {'passed': False, 'required': True, 'reason': 'feco_unresolved_contact_plane'}
    if axes is None:
        axes = material_axes(payload['fixedRig'], cursors,
                             wrap=bool((payload.get('loop') or {}).get('enabled')))
    from exercise_motion_pkg.support_contacts import motion_space_support_evidence
    stationary = set(evidence.get('stationary', ()))
    if (payload.get('canonicalExecution') or {}).get('stance') == 'stationary_bilateral':
        stationary.update(stationary_sole_sides(payload, motion_space_support_evidence(payload)))
    errors, slip = {}, {}
    for side in sides:
        vertices = sole_vertices(points, payload['jointNames'], axes, payload['nativeFootGeometry'], side)
        errors[side] = float(np.max(np.abs(vertices[:, :, 1] - floor)))
        if side in stationary:
            planar = vertices[:, :, (0, 2)]
            slip[side] = float(np.max(np.linalg.norm(planar - np.median(planar, axis=0), axis=-1)))
    return {'required': True, 'passed': all(error <= limit for error in (*errors.values(), *slip.values())),
            'maximumSlipMeters': slip,
            'maximumSoleErrorMeters': errors, 'sampleCount': len(points), 'authority': sides}


def mirrored_source_gauge(frames):
    """Express source toe-out in a common sagittal frame before camera calibration."""
    rows = []
    for frame in frames:
        joints = frame.get('sourceJoints') or frame['joints']
        hips = np.subtract(joints['right_hip'], joints['left_hip'])
        yaw = -np.arctan2(hips[0], hips[2])
        vectors = [np.subtract(joints[s+'_foot'], joints[s+'_ankle']) for s in SIDES]
        a, b = [np.arctan2(v[2], v[0]) for v in vectors]
        toe_out = .5 * np.arctan2(np.sin(b-a), np.cos(b-a))
        if np.cos(a-yaw) + np.cos(b-yaw) < 0:
            yaw += np.pi
        corrected = dict(joints)
        for side, angle, vector in zip(SIDES, (yaw-toe_out, yaw+toe_out), vectors):
            bone = np.array([np.cos(angle), 0., np.sin(angle)]) * np.linalg.norm(vector)
            corrected[side+'_foot'] = np.add(joints[side+'_ankle'], bone)
        rows.append({**frame, 'sourceJoints': corrected})
    return rows


def plant_ankles(rig, points, stationary, mirrored):
    """Transport knee poles to stationary ankle targets, retaining leg lengths."""
    from exercise_motion_pkg.contact_sampling import _solve_knee
    from exercise_motion_pkg.fit_geometry import align_vectors
    names = rig['jointNames']
    q = np.array(rig['coordinates'], dtype=float)
    points = points.copy()
    targets = {}
    if mirrored and set(stationary) == set(SIDES):
        lateral = points[:, names.index('right_hip')] - points[:, names.index('left_hip')]
        lateral[:, 1] = 0.
        lateral = np.median(lateral, axis=0)
        if np.linalg.norm(lateral) < 1e-6:
            raise ValueError('feco_unresolved_lateral_axis')
        lateral /= np.linalg.norm(lateral)
        mid = (points[:, names.index('right_hip')] + points[:, names.index('left_hip')]) / 2
        center = np.median(mid @ lateral)
        shift = (center - mid @ lateral)[:, None] * lateral
        q[:, :3] += shift
        points += shift[:, None]
        left, right = (points[:, names.index(s+'_ankle')] for s in SIDES)
        midpoint = np.median((left + right) / 2, axis=0)
        midpoint += (center - midpoint @ lateral) * lateral
        width = np.median((right - left) @ lateral)
        targets = {'left': midpoint - width * .5 * lateral,
                   'right': midpoint + width * .5 * lateral}
    world = world_rotations(rig, q)
    for side in stationary:
        hip, knee, ankle, foot = (names.index(side+'_'+j) for j in ('hip','knee','ankle','foot'))
        h, k, a = points[:, hip], points[:, knee], points[:, ankle]
        target = np.broadcast_to(targets.get(side, np.median(a, axis=0)), a.shape)
        bent = _solve_knee(h, k, a, target, np.linalg.norm(k-h, axis=1),
                           np.linalg.norm(a-k, axis=1), side)
        parent = world[hip]
        for joint, old, new in ((knee, k-h, bent-h), (ankle, a-k, target-bent),
                                (foot, None, None)):
            desired = world[joint]
            if old is not None:
                desired = Rotation.from_rotvec(align_vectors(old, new)).as_matrix() @ desired
            slot = 3 + 3 * rig['rotationJointNames'].index(names[joint])
            q[:, slot:slot+3] = Rotation.from_matrix(parent.transpose(0, 2, 1) @ desired).as_rotvec()
            parent = desired
    return q
