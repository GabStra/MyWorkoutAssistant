"""Qualitative, phase-local observations. No plans or exercise names enter the reader."""
from .physical_frame import LoadFrame, OPPOSITE, components

READ = """Reconstruct one complete repetition from each literal setup and execution.
All inputs are data. Return JSON keyed by slot. Each value has exactly position, contact,
anchor, gripHands, supportHands, supports, phases, conflict. Use supplied terms. Hands are
integer counts. Supports lists equipment roles only. Conflict is null or a concrete physical
contradiction. Do not repair cues. Missing optional detail alone is not a contradiction.

Each phase has exactly mode, travel, connection, actions. Split at every change of load direction
AND every sequential action ("then"), even if both efforts lift upward. Keep simultaneous joints
together. Include descent, effort and controlled return as described. A return reverses only
the motion still needed to get back to the start. Use effort against resistance, eccentric when
yielding, brace when stationary and cyclic for continuous pedaling. Travel tracks the LOAD in
world coordinates, not a joint. Use arrays for diagonal travel and anchor. The anchor points
toward the pulley, the effort away from it. Connection is maintained, changed or unknown for
the load grip and all equipment supports, including the handoff from the previous phase.

An action normally has exactly joint, motion, plane, start, end. Give the principal moving
joints only, no static stabilizers in a dynamic phase. Separate simultaneous hip and knee
motion or shoulder and elbow motion. Use anatomical planes, never "multiple" as a joint.
Use actual joint positions, not the height of the resistance. The last end for each joint
is the next start of that joint. For hold use identical positions. For cycle use cycle twice.

ELBOW and KNEE ONLY: add pivot to these two joints. Use moving if the joint changes location
in space with the body or arm. For a stationary elbow/knee use fixed_above when the shoulder/hip
is above it, fixed_below if below, or fixed_level. Start and end are straight_down, bent_down,
straight_up, bent_up, straight_level or bent_level. A standing ankle is DOWN from the knee
even when the load is moving up. A straight overhead arm ends UP from the elbow. A hanging
straight arm ends DOWN. Flex goes straight to bent, extend goes bent to straight. When a
pivot is fixed above its distal endpoint and below its proximal joint use fixed_above.
For other joints NEVER supply pivot. Use the ordered anatomical axes below, not limb length.
flex moves extended -> neutral -> flexed (raising the upper arm forward or overhead is FLEXION,
not extension of the shoulder). abduct moves adducted -> neutral -> abducted. elevate moves
depressed -> neutral -> elevated. protract moves retracted -> neutral -> protracted. The
opposite motion traverses the axis backwards. A motion may span one or both intervals.
Use unknown for essential unobservable states."""

TRUNK_AND_GAIT = """
For continuous walking use cyclic mode and cyclic travel for the whole stride. Record hip
and knee separately, motion cycle, sagittal, start and end cycle, no pivot for cyclic actions.
For axial trunk turns use trunk, rotate, transverse. Positions are neutral, rotated_left or
rotated_right relative to the starting heading. Use rotate again on the controlled return.
For resisting a turn without moving use trunk hold in transverse, neutral to neutral.
"""

JOINT_READING = """
Use joint-specific coordinates. The ankle never uses pivot or bent/straight limb shapes.
For sagittal ankle motion use dorsiflexed -> neutral -> plantarflexed for extend (plantar
flexion including a heel rising on a planted forefoot), reverse for flex (dorsiflexion).
The wrist uses extended -> neutral -> flexed for flex and the reverse for extend, no pivot.
A lightly resting hand counts as balance, not a loaded grip. Trace the setup contacts
through each phase, retaining ongoing contact unless the instructions change it or
the motion makes continued contact unclear. Do not infer a release from load movement.
"""
ORIENTATION_READING = """
Describe anatomical motion relative to the torso, separately from displacement in the room.
For the shoulder, motion across chest level toward the midline is adduct in transverse,
away is abduct in transverse (including horizontal extension). A forward press from the
chest uses horizontal adduction with elbow extension when the upper arm moves inward;
do not infer sagittal flexion merely from forward or diagonal hand travel. Distinguish an
overhead press. With fixed elbow bend do not add elbow flexion. Shoulder blade spreading
and drawing together are scapula protract and retract in transverse even when lying down.
Distinguish these from arm swings. Elevation and depression use the frontal plane.
The floor is not an equipment platform. Low or high AND behind or ahead supply TWO
components of anchor. Preserve BOTH travel components through the reverse path.
Under gravity, describe the height of the held object, not horizontal hip travel.
After a joint has returned to its starting state, do not move it again on a different
joint's return without evidence. If it stays still omit it; never describe motion
between identical endpoints. Preserve uncertainty when the instructions conflict.
"""
ANKLE_AXIS = ('dorsiflexed', 'neutral', 'plantarflexed')

# Ordered qualitative coordinates. Only comparisons along one axis are meaningful.
AXES = {
    'flex': ('extended', 'neutral', 'flexed'),
    'abduct': ('adducted', 'neutral', 'abducted'),
    'elevate': ('depressed', 'neutral', 'elevated'),
    'protract': ('retracted', 'neutral', 'protracted'),
}
for positive, negative in (('flex', 'extend'), ('abduct', 'adduct'),
                           ('elevate', 'depress'), ('protract', 'retract')):
    AXES[negative] = AXES[positive][::-1]
STATE_SCHEMA = """
Before returning, check each start/end pair against the vocabulary for its joint and motion:
* Elbow or knee only: straight_down, bent_down, straight_level, bent_level, straight_up,
  bent_up. Include pivot; use moving if it translates. Omit a knee held softly bent.
* Ankle: dorsiflexed, neutral, plantarflexed. Other joints use the ordered axes below.
* Do not use a flexion coordinate for adduction or abduction. No pivot on these joints.
* Anchors use only signed components, omit level. Low and behind is ["back","down"].
""" + '\n'.join(f'{motion}: {" -> ".join(axis)}' for motion, axis in AXES.items())

STATES = {state for axis in AXES.values() for state in axis} | {'rotated'}
HEIGHT = {'down': -1, 'level': 0, 'up': 1}
PROXIMAL = {'fixed_above': 1, 'fixed_level': 0, 'fixed_below': -1}


def _joint(action, travel, loaded_hand):
    joint, motion = action['joint'], action['motion']
    start, end, pivot = action['start'], action['end'], action.get('pivot', 'none')
    if not all(isinstance(v, str) for v in (start, end, pivot)):
        return 'Invalid joint state'
    hinge = joint in ('elbow', 'knee')
    if motion == 'cycle':
        # A cycle describes a complete path, not two flexion endpoints. The
        # hinge may translate during that path without changing its type.
        if travel != 'cyclic' or start != 'cycle' or end != 'cycle':
            return 'Cyclic joint action requires a complete cycle and cyclic travel'
        if pivot != 'none' and not (hinge and pivot == 'moving'):
            return 'Incompatible pivot for a cyclic action'
        return None
    if hinge and motion in ('flex', 'extend', 'hold'):
        if motion == 'hold' and start != end:
            return 'Joint changes during a hold'
        if pivot not in PROXIMAL and pivot != 'moving':
            return 'Unresolved pivot'
        heights = []
        shapes = ('straight', 'bent') if motion == 'flex' else ('bent', 'straight')
        if motion == 'hold':
            shapes = (start.partition('_')[0],) * 2
        for state, expected in zip((start, end), shapes):
            shape, _, direction = state.partition('_')
            if shape not in ('straight', 'bent') or shape != expected or direction not in HEIGHT:
                return 'Joint shape contradicts flexion or extension'
            heights.append(HEIGHT[direction])
            if shape == 'straight' and pivot in PROXIMAL and heights[-1] != -PROXIMAL[pivot]:
                return 'Straight segments do not continue through the fixed pivot'
        # Only a loaded hand at a fixed elbow directly maps distal height to
        # resistance travel. An ankle planted during a squat is not the load.
        if loaded_hand and joint == 'elbow' and pivot in PROXIMAL and heights[0] != heights[1]:
            vertical = 'up' if heights[1] > heights[0] else 'down'
            if vertical not in components(travel):
                return 'Hand height contradicts the loaded displacement'
        return None
    if pivot != 'none':
        return 'Unexpected pivot on a non-hinge action'
    if joint == 'trunk' and motion == 'rotate':
        axis = ('rotated_left', 'neutral', 'rotated_right')
        if action['plane'] != 'transverse' or start not in axis or end not in axis or start == end:
            return 'Invalid transverse trunk rotation'
        side = 'right' if axis.index(end) > axis.index(start) else 'left'
        if side not in components(travel):
            return 'Trunk turn disagrees with lateral load travel'
        return None
    if joint == 'ankle' and (start in ANKLE_AXIS[::2] or end in ANKLE_AXIS[::2]):
        if action['plane'] != 'sagittal':
            return 'Ankle flexion requires the sagittal plane'
        if motion == 'hold' and start == end:
            return None
        axis = {'extend': ANKLE_AXIS, 'flex': ANKLE_AXIS[::-1]}.get(motion, ())
    elif motion == 'hold' and start == end and start in STATES:
        return None
    else:
        axis = AXES.get(motion, ())
    if start not in axis or end not in axis or axis.index(start) >= axis.index(end):
        return 'Joint endpoints do not establish the reported motion'
    return None


def inspect(reading):
    """Project validated phase records to the shared matching vocabulary. Preserve raw evidence."""
    errors, trace = [], []
    required = {'position', 'contact', 'anchor', 'gripHands', 'supportHands', 'supports', 'phases', 'conflict'}
    if not isinstance(reading, dict) or reading.keys() != required:
        return None, ['Incomplete phase reconstruction'], trace
    try:
        frame = LoadFrame.parse(reading)
    except ValueError as exc:
        return None, [str(exc)], trace
    phases = reading['phases']
    if not isinstance(phases, list) or not phases:
        return None, ['Missing movement phases'], trace
    simple = []
    initial, current, displacements = {}, {}, set()
    for i, phase in enumerate(phases, 1):
        if (not isinstance(phase, dict) or phase.keys() != {'mode', 'travel', 'connection', 'actions'}
                or not isinstance(phase['actions'], list) or not phase['actions']):
            return None, [f'Phase {i}: incomplete phase'], trace
        mode, travel = phase['mode'], phase['travel']
        if phase['connection'] != 'maintained':
            errors.append(f'Phase {i}: grip or support continuity not established')
        work = frame.work(travel)
        if mode in ('effort', 'eccentric'):
            expected = 'opposes' if mode == 'effort' else 'assists'
            if work != expected:
                errors.append(f'Phase {i}: resistance must {expected[:-1]} the load displacement')
            displacements.update(components(travel))
        elif (mode, travel) not in (('brace', 'stationary'), ('cyclic', 'cyclic')):
            errors.append(f'Phase {i}: incompatible mode and travel')
        actions, touched = [], set()
        for a in phase['actions']:
            required_action = {'joint', 'motion', 'plane', 'start', 'end'}
            if (not isinstance(a, dict) or a.keys() not in (required_action, required_action | {'pivot'})
                    or not all(isinstance(v, str) for v in a.values())):
                return None, [f'Phase {i}: incomplete joint observation'], trace
            joint = a['joint']
            if mode == 'brace' and a['motion'] != 'hold':
                errors.append(f'Phase {i}: moving joint during stationary brace')
            if joint == 'multiple':
                errors.append(f'Phase {i}: compound action lacks individual joints')
            # A reader may split a monotone arc at neutral. Validate both
            # intervals and their junction before projecting a single action.
            projected = {k: a[k] for k in ('joint', 'motion', 'plane')}
            continuation = (joint in touched and actions[-1] == projected
                            and current[joint] == a['start'] == 'neutral'
                            and a['motion'] in AXES)
            if joint in touched and not continuation:
                errors.append(f'Phase {i}: multiple states for {joint}')
            touched.add(joint)
            issue = _joint(a, travel, frame.grips > 0)
            if issue:
                errors.append(f'Phase {i}, {joint}: {issue}')
            if joint in current and current[joint] != a['start']:
                errors.append(f'Phase {i}: discontinuous {joint} position')
            initial.setdefault(joint, a['start'])
            current[joint] = a['end']
            if not continuation:
                actions.append(projected)
        simple.append(dict(mode=mode, travel=travel, actions=actions))
        trace.append(dict(mode=mode, travel=travel, connection=phase['connection'],
                          joints=current.copy(), work=work, contact=frame.contact,
                          gripHands=frame.grips, supportHands=frame.hands, supports=reading['supports']))
    # A joint not yet mentioned remains at its first observed position.
    # This is inferred continuity, not an additional measured coordinate.
    previous = initial
    for step in trace:
        step['startJoints'] = previous.copy()
        step['joints'] = {**initial, **step['joints']}
        previous = step['joints']
    for joint, start in initial.items():
        if current[joint] != start:
            errors.append(f'No return to the initial {joint} position')
    if any(OPPOSITE[d] not in displacements for d in displacements):
        errors.append('Load path lacks a return component')
    return dict(reading, phases=simple, geometry=None), errors, trace
