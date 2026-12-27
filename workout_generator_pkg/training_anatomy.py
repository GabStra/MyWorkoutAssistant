"""Canonical training anatomy. Body-map tags are a legacy input and display adapter only."""

import json
from collections import Counter
from fractions import Fraction
from pathlib import Path


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f'Duplicate training anatomy key: {key}')
        result[key] = value
    return result


def _load_catalog():
    asset = Path(__file__).resolve().parents[1] / 'shared/src/main/assets/training_anatomy.json'
    data = json.loads(asset.read_text(encoding='utf-8'), object_pairs_hook=_unique)
    if data['version'] != 1 or not data['muscles']:
        raise ValueError('Unsupported training anatomy catalog')
    muscles = data['muscles']
    for key, item in muscles.items():
        parent, tags = item['parent'], item['displayTags']
        if not key or not item['label'].strip() or not tags or len(set(tags)) != len(tags):
            raise ValueError(f'Invalid anatomy entry: {key}')
        if parent is not None and (parent not in muscles or muscles[parent]['parent'] is not None):
            raise ValueError(f'Invalid anatomical parent or display mapping: {key}')
    return muscles


CATALOG = _load_catalog()
MUSCLE_LABELS = {k: v['label'] for k, v in CATALOG.items() if v['parent'] is None}
REGIONAL_MUSCLE_PARENT = {k: v['parent'] for k, v in CATALOG.items() if v['parent'] is not None}
REGIONAL_MUSCLE_LABELS = {k: CATALOG[k]['label'] for k in REGIONAL_MUSCLE_PARENT}
# Historical input vocabulary is frozen independently of the current UI geometry.
AGGREGATE_MUSCLE_TAGS = {
    'chest': {'FRONT_CHEST'}, 'back': {'BACK_UPPER_BACK'},
    'quads': {'FRONT_QUADRICEPS'}, 'hamstrings': {'BACK_HAMSTRING'},
    'glutes': {'BACK_GLUTEAL'}, 'shoulders': {'FRONT_DELTOIDS', 'BACK_DELTOIDS'},
    'biceps': {'FRONT_BICEPS'}, 'triceps': {'FRONT_TRICEPS', 'BACK_TRICEPS'},
    'calves': {'FRONT_CALVES', 'BACK_CALVES'}, 'abs': {'FRONT_ABS'},
    'obliques': {'FRONT_OBLIQUES'}, 'adductors': {'FRONT_ADDUCTORS', 'BACK_ADDUCTORS'},
    'forearms': {'FRONT_FOREARM', 'BACK_FOREARM'}, 'traps': {'FRONT_TRAPEZIUS', 'BACK_TRAPEZIUS'},
    'lowerBack': {'BACK_LOWER_BACK'}, 'tibialis': {'FRONT_TIBIALIS'}, 'neck': {'FRONT_NECK', 'BACK_NECK'},
}
if AGGREGATE_MUSCLE_TAGS.keys() - MUSCLE_LABELS.keys():
    raise ValueError('Legacy mapping points to an unknown training muscle')


def training_roles(primary, secondary):
    """Resolve canonical IDs, retaining the strongest role once at each level."""
    direct, indirect = set(primary), set(secondary)
    unknown = (direct | indirect) - CATALOG.keys()
    if unknown:
        raise ValueError(f'Unknown training muscles: {sorted(unknown)}')
    for group in (direct, indirect):
        group.update(REGIONAL_MUSCLE_PARENT[k] for k in group & REGIONAL_MUSCLE_PARENT.keys())
    return {key: {'direct': 1, 'indirect': 0} if key in direct else {'direct': 0, 'indirect': 0.5}
            for key in CATALOG if key in direct or key in indirect}


def legacy_targets(tags):
    """Never infer an anatomical subdivision from a shaded body part."""
    tags = set(tags or ())
    return {k for k, values in AGGREGATE_MUSCLE_TAGS.items() if values & tags}


_SIBLING_COUNTS = Counter(REGIONAL_MUSCLE_PARENT.values())


def regional_share(region, weekly):
    parent = REGIONAL_MUSCLE_PARENT[region]
    return Fraction(weekly.get(parent, {}).get('minimum') or 0) / _SIBLING_COUNTS[parent]


def regional_rank(doses, weekly):
    """Reward direct breadth, then the weakest evidenced doses, never indirect work.

    Cap each ranking contribution at an equal share of the parent floor.
    This is a soft tie-break, not a physiological target or an audit credit.
    """
    scores = []
    for region in REGIONAL_MUSCLE_PARENT:
        if doses.get(region) and (share := regional_share(region, weekly)):
            scores.append(min(Fraction(doses[region]) / share, 1))
    return -len(scores), tuple(-n for n in sorted(scores))


def retains_regions(base, option, weekly):
    """Require the scheduled option to retain each parent's documented breadth and balance."""
    before, after = (m.get('directRegionalSets', m.get('directDeltSets', {})) for m in (base, option))
    for parent, bounds in weekly.items():
        if not bounds.get('minimum'):
            continue
        if any(n and not after.get(k) for k, n in before.items() if REGIONAL_MUSCLE_PARENT.get(k) == parent):
            return False
        if regional_rank(after, {parent: bounds}) > regional_rank(before, {parent: bounds}):
            return False
    return True
