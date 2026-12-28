"""One phase contract for solver plans and bounded proposals, checked against literal cues."""
from . import movement_trace
from .mechanics import PHYSICS
from .physical_frame import CONTACTS, LoadFrame, OPPOSITE
from .transitions import PATHS


def protocol(movement, intent):
    if intent in ('hold', 'brace'):
        return 'hold'
    if intent in ('continuous', 'intervals', 'progressive', 'cyclic') or movement['pattern'] in ('carry', 'locomotion'):
        return 'continuous'
    if intent == 'eccentric':
        return 'eccentric'
    return 'repetition'


def _constraints(result, plan, kind):
    """Use only the loaded endpoint for external work, and concurrent contacts for capacity."""
    steps = result['transitions']
    owners = [steps[0]['start']['owner'], *(step['end']['owner'] for step in steps)]
    gear = plan['equipment']
    # Count implements separately from hands. Supports and mounted loads are excluded.
    source, coupling, count = PHYSICS.get(kind, (None, None, None))
    grips = {'left': 1, 'right': 1, 'single': 1, 'shared': 2, 'pair': 2}
    held = set(owners) & grips.keys()
    if coupling in ('free', 'rigid') and any((2 if grip == 'pair' else 1) != count for grip in held):
        result['conflicts'].append(f'Grip ownership disagrees with {count} tracked implement(s)')
    hands = gear.get('gripHands')
    if hands and held and all(grips[grip] != hands for grip in held):
        result['conflicts'].append(f'Observed grip disagrees with {hands} planned gripping hand(s)')
    if {'left', 'right'} <= held and plan['movement'].get('laterality') == 'unilateral':
        result['review'].append('Load switches hands during unilateral work')

    contact = gear.get('contact')
    interface = CONTACTS.get(contact)
    frame = None
    if interface and interface.source == source:
        if source == 'gravity':
            frame = LoadFrame(contact, 0, 0, ())
        elif source == 'anchor' and gear.get('anchor'):
            try:
                extension = plan['movement'].get('extension', {})
                if extension.get('kind') == 'diagonal':
                    gear = dict(gear, anchor=extension['anchor'])
                frame = LoadFrame.parse(gear)
            except ValueError:
                result['review'].append('Unresolved resistance interface')

    for i, step in enumerate(steps, 1):
        step.pop('externalWork', None)
        before, after = (step[state]['owner'] for state in ('start', 'end'))
        supports = step.get('supportHands', 'unknown')
        if (supports != 'unknown' and (not interface or max(interface.hands) > 0)
                and grips.get(after, 0) + int(supports) > 2):
            result['conflicts'].append(f'Phase {i} requires more than two hands for grip and support')
        if {before, after} == {'left', 'right'} and step.get('handoff') != 'yes':
            bucket = 'conflicts' if step.get('handoff') == 'no' else 'review'
            result[bucket].append(f'Phase {i} changes load owner without an observed handoff')

        travel, role = step.get('travel'), step.get('role')
        if frame and travel in OPPOSITE and result['protocol'] == 'repetition':
            work = frame.work(travel)
            step['externalWork'] = work
            # The first stroke can be eccentric. Only a declared resisted direction
            # makes assistance a contradiction, irrespective of sequence order.
            if role == 'resisted' and work == 'assists':
                result['conflicts'].append(f'Phase {i} resistance assists the stated effort ({travel})')
    loaded = [s for s in steps if s.get('role') in ('effort', 'resisted', 'return')]
    if loaded and all(s.get('externalWork') == 'unresolved' for s in loaded):
        result['review'].append('Resistance has no component along the reported path')


def strokes(steps):
    """An isometric joint can accompany a moving body or implement."""
    return [step for step in steps if step['action'] not in ('hold', 'unknown')
            or _direction(step.get('path')) or step.get('travel') in OPPOSITE]


def _direction(path):
    if path in (None, 'unknown', 'moves'):
        return None
    start, end = PATHS[path][1]
    return (start, end) if start != end else None


def check(plan, trace, kind=None):
    """Distinguish a missing phase from an observed incompatible endpoint."""
    if not trace or not movement_trace._valid_trace(trace):
        return dict(protocol=protocol(plan['movement'], plan['prescription']['intent']),
                    transitions=[], missing=['No valid independent movement trace'], conflicts=[], review=[])
    result = dict(transitions=[])
    fields = ('position', 'elbows')
    if 'actor' in trace:
        result['actor'] = trace['actor']
        fields += ('owner',)
    initial = state = {k: trace[k] for k in fields}
    for phase in trace['phases']:
        end = {k: phase[k] for k in initial}
        step = {k: phase[k] for k in ('action', 'drivers', 'travel', 'supportHands', 'handoff', 'role') if k in phase}
        result['transitions'].append(dict(step, start=state, end=end, path=phase.get('path', 'unknown')))
        state = end

    return reassess(plan, result, kind)


def reassess(plan, observation, kind=None):
    """Apply the same rules to fresh or saved transitions without repeating extraction."""
    if not observation['transitions']:
        return observation
    movement = plan['movement']
    mode = protocol(movement, plan['prescription']['intent'])
    steps = [dict(step) for step in observation['transitions']]
    initial, state = steps[0]['start'], steps[-1]['end']
    result = dict(observation, protocol=mode, transitions=steps, missing=[], conflicts=[], review=[])
    if 'actor' in result:
        _constraints(result, plan, kind)
    work = strokes(steps)
    bearing = plan['equipment'].get('bearing')
    if bearing == 'hang' and movement['pattern'] == 'vertical_press' and movement['position'] == 'hanging':
        result['conflicts'].append('An overhead hanging contact cannot support a downward press')
    if mode == 'repetition' and movement.get('extension', {}).get('kind') == 'sequence' and len(work) < 3:
        result['missing'].append('Missing second effort or return in sequence')
    if mode == 'hold':
        if not any(step['action'] == 'hold' or step.get('role') == 'hold' for step in steps):
            result['missing'].append('No sustained hold')
    elif mode == 'continuous':
        if not work:
            # A carry can be recorded as continuous stabilization of a load.
            target = 'review' if movement['pattern'] == 'carry' else 'missing'
            result[target].append('No continuous movement in trace')
    elif mode == 'repetition':
        if len(work) < 2:
            result['missing'].append('No distinct work and return phases')
        elif not any(step['action'] in ('step', 'jump', 'cycle') for step in work):
            # A complete reset must counter all observed effort, including the last
            # stage of a compound action. Unknown and alternating strokes abstain.
            roles = [step.get('role') for step in work]
            travel = [step.get('travel') for step in work]
            directions = {_direction(step['path']) for step in work} - {None}
            reversal = (any((end, start) in directions for start, end in directions)
                        or any(OPPOSITE[t] in travel for t in travel if t in OPPOSITE))
            if movement.get('laterality') != 'alternating':
                if (all(role in ('effort', 'resisted') for role in roles)
                        and not reversal):
                    result['missing'].append('No reset after the final effort')
                if 'return' in roles and travel[0] in OPPOSITE and len(set(travel)) == 1:
                    result['conflicts'].append(f'Loaded endpoint travels {travel[0]} throughout the repetition')
            # Only compare the same actor across a full two-stroke cycle. Compound
            # movements may legitimately continue in one direction across stages.
            first, last = (_direction(step['path']) for step in (work[0], work[-1]))
            reversed_path = len(work) == 2 and first and last == first[::-1]
            if (len(work) == 2 and first and first == last and movement.get('laterality') != 'alternating'
                    and roles != ['effort', 'effort']):
                result['conflicts'].append(f"{result['actor']} {work[0]['path']} twice without reversal")
            # Repeated directional efforts cannot restore a visibly changed state.
            # Rotation and other direction-neutral tokens can describe either stroke.
            if (len(work) == 2 and roles != ['effort', 'effort'] and not reversed_path
                    and work[0]['action'] == work[1]['action']
                    and work[0]['action'] in ('push', 'pull', 'raise', 'lower', 'flex', 'extend')
                    and work[0]['end'] == work[1]['end']):
                changed = any(start != state[k] and not {start, state[k]} & {'other', 'unknown'}
                              for k, start in initial.items() if k != 'owner')
                result['conflicts' if changed else 'review'].append('Repeated effort without observable reversal')
            # A change followed by a second action of the same limb must reset.
            # Do not require identical posture after gait or a landing.
            for field in ('position', 'elbows'):
                start = initial[field]
                finish = state[field]
                if start == finish or {start, finish} & {'unknown', 'other'}:
                    continue
                # Split specifies foot placement, standing specifies posture. A
                # reversed stroke without a step is compatible with both.
                if field == 'position' and {start, finish} == {'standing', 'split'} and reversal:
                    continue
                # A reverse stroke using the same drivers can contradict a single
                # extracted endpoint. Keep this disagreement visible for review.
                final = work[-1]
                prior = {d for s in work[:-1] for d in s['drivers']}
                new_effort = final['drivers'] and prior and prior.isdisjoint(final['drivers'])
                bucket = 'conflicts' if new_effort and final['start'][field] == start else 'review'
                result[bucket].append(f'Unclosed {field} transition: {start} to {finish}')
    elif not work:
        result['missing'].append('No loaded descent')
    for reason in result['conflicts'][:]:
        if 'Unconfirmed: ' + reason in observation.get('review', ()):
            result['conflicts'].remove(reason)
            result['review'].append('Unconfirmed: ' + reason)
    return result


def collect(rows, report, call, workers, cache=None):
    """Reuse the catalogue's independent reading, or collect just that reading."""
    if 'catalogueReview' in report:
        return {r['id']: (r.get('movementTrace') or {}).get('trace') for r in report['catalogueReview']}
    observed, pending, paths = {}, [], {}
    strict = isinstance(call, movement_trace.TraceReader)
    contract = [movement_trace._READ, movement_trace._RETRY, (call.schema, call.exclusive) if strict else movement_trace._FIELDS]
    for row in rows:
        key = row['id']
        if cache is not None:
            cues = row['planningProfile']['inferred']
            paths[key] = cache.draft_path([contract, cues['setupCue'], cues['executionCue']], False)
            saved = cache.get_draft(paths[key])
            if (movement_trace._valid_trace(saved, legacy=False)
                    and (not strict or 'role' in saved['phases'][0])):
                observed[key] = saved
                continue
        pending.append(row)
    for key, trace in movement_trace.collect(pending, call, workers).items():
        observed[key] = trace
        if cache is not None:
            cache.put_draft(paths[key], trace)
    return observed


def screen(rows, report, traces, items, verify=None):
    """Only matching conflicts from independent readings justify a physical veto."""
    plans = report.get('movementPlans', {})
    evidence = report['movementCycles'] = {}

    def assess(row, readings):
        return check(plans[row['id']], readings.get(row['id']), items.get(row.get('equipmentId'), {}).get('type'))

    for row in rows:
        key = row['id']
        if key in plans:
            evidence[key] = assess(row, traces)
    disputed = [r for r in rows if evidence.get(r['id'], {}).get('conflicts')]
    if disputed and verify is not None:
        checks = report['cycleVerification'] = verify(disputed)
        for row in disputed:
            outcome = evidence[row['id']]
            second = assess(row, checks)
            for reason in outcome['conflicts'][:]:
                if reason not in second['conflicts']:
                    outcome['conflicts'].remove(reason)
                    outcome['review'].append('Unconfirmed: ' + reason)
