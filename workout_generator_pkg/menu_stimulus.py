"""Advisory stimulus coverage. Position cues never supply muscle or load credit."""

from .menu_screening import _hints
from .muscle_roles import REGIONAL_MUSCLE_PARENT


def _positions(row, targets):
    credits = row['creditsPerWorkingSet']
    hints = _hints(row)
    family = (hints.get('family') or '').lower()
    setup = (hints.get('setupCue') or '').lower()
    if row.get('exerciseCategory') != 'ISOLATION':
        return
    if 'biceps' in targets and credits.get('biceps', {}).get('direct'):
        if 'neutral grip' in setup or 'hammer curl' in family:
            yield 'neutral'
        elif any(cue in setup for cue in ('palms forward', 'palms up', 'underhand', 'supinated')):
            yield 'supinated'
            if hints.get('bench') == 'incline' and 'arms hanging' in setup:
                yield 'incline_supinated'
    if 'triceps' in targets and credits.get('triceps', {}).get('direct'):
        if 'overhead' in family:
            yield 'overhead'
        elif 'pushdown' in family or 'pressdown' in family:
            yield 'at_side'


def stimulus_groups(pool, weekly):
    """Each coverage goal requires a witness for every component of the goal."""
    targets = {m for m, bounds in weekly.items() if (bounds.get('minimum') or 0) > 0}
    groups = {}
    for region, parent in REGIONAL_MUSCLE_PARENT.items():
        if parent in targets or region in targets:
            members = {r for r, row in pool.items() if row['creditsPerWorkingSet'].get(region, {}).get('direct')}
            if members:
                groups[region] = (members,)
    positions = {}
    for ref, row in pool.items():
        for key in _positions(row, targets):
            positions.setdefault(key, set()).add(ref)
    for goal, left, right in [('curl_grips', 'neutral', 'supinated'),
                              ('incline_curl_pair', 'neutral', 'incline_supinated'),
                              ('triceps_positions', 'at_side', 'overhead')]:
        if left in positions and right in positions:
            groups[goal] = (positions[left], positions[right])
    return groups


def covered(menu, groups):
    active = {r for day in menu['schedule']['days'] for r, n in day if n}
    return {key for key, parts in groups.items() if all(active & part for part in parts)}


def separated_pairs(menu, groups):
    """Count complementary positions only when distinct sessions witness the pair."""
    sessions = [{ref for ref, count in day if count > 0} for day in menu['schedule']['days']]
    return {key for key, parts in groups.items() if len(parts) == 2
            and any(i != j and left & parts[0] and right & parts[1]
                    for i, left in enumerate(sessions) for j, right in enumerate(sessions))}


def add_stimulus_rows(model, rows, refs, groups, current, improvement):
    """Preserve existing coverage and reward new coverage once per goal."""
    for goal, parts in groups.items():
        flag = len(model)
        model.append(dict(lower=int(goal in current), upper=1, objectiveCost=-1))
        if goal not in current:
            improvement[flag] = -1
        for index, part in enumerate(parts):
            weights = {i: 1 for i, ref in enumerate(refs) if ref in part}
            rows.append((('stimulus', goal, index), 0, float('inf'), 0, {**weights, flag: -1}))
