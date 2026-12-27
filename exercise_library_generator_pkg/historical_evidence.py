"""Partial, source-bound evidence for historical alias review only."""
from collections import defaultdict

from workout_generator_pkg.library_profiles import binding, validate_profile

SETUP = {'LOW_PULLEY', 'HIGH_PULLEY', 'ADJUSTABLE_PULLEY', 'FLAT_BENCH',
         'INCLINE_BENCH', 'DECLINE_BENCH', 'ADJUSTABLE_BENCH'}
FIELDS = ('setupCue', 'executionCue', 'support', 'bench', 'preparation', 'laterality')


def collect(definitions, equipment, archives):
    from .generator import _candidate_key, _validate_candidate

    inventory = {r['id']: r for k in ('equipments', 'accessoryEquipments') for r in equipment.get(k, [])}
    rows = {r['id']: r for r in definitions}
    identities = defaultdict(list)
    for row in definitions:
        identities[_candidate_key(row)].append(row)
    observations = defaultdict(lambda: defaultdict(list))
    for source, archive in archives:
        if 'exerciseDefinitions' in archive:
            for i, old in enumerate(archive['exerciseDefinitions']):
                row = rows.get(old.get('id'))
                profile = old.get('planningProfile')
                if not row or not profile or row.get('planningProfile'):
                    continue
                try:
                    validate_profile(profile, old, inventory)
                    validate_profile(profile, row, inventory)
                except (ValueError, KeyError, TypeError, AttributeError):
                    continue
                facts = {k: profile['inferred'][k] for k in FIELDS if k in profile['inferred']}
                if facts:
                    observations[row['id']]['reviewedInference'].append((facts, source, i))
        elif 'candidates' in archive:
            for i, raw in enumerate(archive['candidates']):
                try:
                    draft = _validate_candidate(raw, equipment)
                except ValueError:
                    continue
                matches = identities.get(_candidate_key(draft), [])
                if len(matches) != 1:
                    continue
                row, = matches
                if any(row.get(k) != draft.get(k) for k in ('bodyWeightPercentage', 'exerciseCategory')):
                    continue
                caps = sorted(set(draft['requiredCapabilities']) & SETUP)
                observations[row['id']]['draftRequirements'].append((caps, source, i))
        else:
            raise ValueError(f'Expected a candidate cache or library in {source}')

    result = {}
    for key, groups in observations.items():
        facts, sources, disputed = {}, {}, []
        for field, records in groups.items():
            value = records[0][0]
            if any(other != value for other, _, _ in records):
                disputed.append(field)
            elif value:
                facts[field] = value
            else:
                continue
            sources[field] = [dict(archive=source, index=i) for _, source, i in records]
        if sources:
            result[key] = dict(binding=binding(rows[key], inventory), facts=facts,
                               sources=sources, disputed=disputed)
    return result
