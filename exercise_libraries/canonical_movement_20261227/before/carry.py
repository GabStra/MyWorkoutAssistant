"""Continuous walking under freely suspended hand loads."""
from .mechanics import PHYSICS


def proposals(primary, supports):
    # The stance alternates during gait. Laterality describes the loading,
    # which stays on the same side for the duration of a unilateral effort.
    if not primary or primary.get('type') not in PHYSICS:
        return
    _, coupling, count = PHYSICS[primary['type']]
    if coupling != 'free' or count not in (1, 2):
        return
    yield dict(pattern='carry', target='forearms', plane='sagittal', position='standing',
               joint='multiple', motion='cycle', axis='changing', mode='cyclic', travel='cyclic',
               laterality='unilateral' if count == 1 else 'bilateral', gripHands=count,
               contact='grip', anchor='none', lever='offset', torso='braced', demand='MODERATE',
               supports={}, supportHands=0, percentage=None)


def validate(plan, primary):
    if not plan or plan != next(proposals(primary, {}), None):
        raise ValueError('A carry requires continuous unsupported walking with one free load per working hand')


def cues(plan, primary):
    validate(plan, primary)
    grip = ('one dumbbell in one hand at your side' if plan['gripHands'] == 1
            else 'two dumbbells, one in each hand at your sides')
    return (f'Stand tall holding {grip}. Keep your path clear.',
            'Walk forward with steady alternating steps. Keep your grip firm, shoulders level and torso upright without leaning or swinging the load.',
            'Hips and knees cycle through flexion and extension while the trunk stays braced.')
