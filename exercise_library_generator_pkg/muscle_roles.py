"""Resolve direct versus supporting muscle credit before profile binding."""

from workout_generator_pkg.recipe_contracts import reviewed_muscle_correction
from workout_generator_pkg.training_anatomy import AGGREGATE_MUSCLE_TAGS, legacy_targets


_TRUNK = {'abs', 'obliques', 'lowerBack'}
_BRACING_TAGS = set().union(*(AGGREGATE_MUSCLE_TAGS[key] for key in _TRUNK))


def apply_plan_roles(row, plan):
    """Keep bracing secondary when every validated effort targets a moving limb.

    Do not infer new muscles, change reviewed assignments or drop a direct
    isometric target. Muscles sharing a display region stay together.
    """
    primary = row.get('muscleGroups', [])
    if not plan or not _BRACING_TAGS.intersection(primary) or reviewed_muscle_correction(row):
        return
    direct = legacy_targets(primary)
    extension = plan.get('extension', {})
    stages = [plan, extension.get('following', {})] if extension.get('kind') == 'sequence' else [plan]
    if not all(stage.get('torso') == 'braced' and stage.get('mode') in ('effort', 'eccentric')
               and stage.get('joint') not in (None, 'trunk') and stage.get('target') in direct - _TRUNK
               for stage in stages):
        return
    row['muscleGroups'] = [tag for tag in primary if tag not in _BRACING_TAGS]
    row['secondaryMuscleGroups'].extend(tag for tag in primary if tag in _BRACING_TAGS)
