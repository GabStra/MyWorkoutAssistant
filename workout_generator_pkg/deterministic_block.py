"""Generate a week from typed session slots. The normal audit owns weekly expansion."""
from __future__ import annotations

import copy
import heapq
import json
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .planning_tools import (active_requirement_result, audit_workout_plan,
                             require_approved_requirements)
from .progression_runway import progression_evidence
from .recipe_contracts import library_definitions_by_reference
from .session_drafting import preparation_selection_options, prepare_workout_sessions

Name = Annotated[str, Field(min_length=1)]
Sets = Annotated[int, Field(ge=1, le=20)]
Seconds = Annotated[int, Field(ge=0, le=1800)]


class Input(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, str_strip_whitespace=True)


class Candidate(Input):
    definitionId: Name
    cue: Name
    # Lower tiers denote more suitable setups for this role, not inferred injury risk.
    setupTier: int = Field(default=0, ge=0)


class Role(Input):
    kind: Literal['strength', 'run', 'timer']
    candidates: list[Candidate] = Field(min_length=1)
    coverage: list[Name] = Field(default_factory=list)


class Slot(Input):
    role: Name
    transition: Seconds = 60


class Strength(Slot):
    kind: Literal['strength']
    quality: Literal['strength', 'hypertrophy', 'mixed']
    sets: Sets
    minimumSets: Sets | None = None
    reps: list[Annotated[int, Field(ge=1, le=100)]] | None = Field(default=None, min_length=2, max_length=2)
    rest: Seconds | None = None
    warmup: bool = True

    @model_validator(mode='after')
    def ordered(self):
        if (self.minimumSets or self.sets) > self.sets or self.reps and self.reps[0] > self.reps[1]:
            raise ValueError('Invalid set or rep bounds')
        return self


class TimedCue(Input):
    elapsedSeconds: int = Field(ge=0, le=2147483647)
    text: Name


class Interval(Slot):
    timedCues: list[TimedCue] = Field(default_factory=list)
    kind: Literal['run', 'timer']
    durationSeconds: int | None = Field(default=None, gt=0)
    targetDistanceMeters: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    targetPaceSecondsPerKilometer: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    hrr: list[Annotated[int, Field(ge=0, le=100)]] | None = Field(default=None, min_length=2, max_length=2)
    acceptance: Name
    termination: Name

    @model_validator(mode='after')
    def valid_target(self):
        if (self.durationSeconds is None) == (self.targetDistanceMeters is None):
            raise ValueError('Specify one time or distance target')
        if self.kind != 'run' and self.targetPaceSecondsPerKilometer is not None:
            raise ValueError('Pace requires a run')
        if self.hrr and self.hrr[0] >= self.hrr[1]:
            raise ValueError('Invalid HR reserve range')
        return self


class Session(Input):
    name: Name
    description: Name
    slots: list[Annotated[Strength | Interval, Field(discriminator='kind')]] = Field(min_length=1)


class BlockTemplate(Input):
    name: Name
    roles: dict[Name, Role]
    sessions: list[Session] = Field(min_length=1, max_length=21)
    # Stable definition IDs retained from the last successful prescription, by role.
    previous: dict[Name, Name] = Field(default_factory=dict)


_TYPES = {'strength': {'WEIGHT', 'BODY_WEIGHT'}, 'run': {'RUNNING'}, 'timer': {'COUNTUP', 'COUNTDOWN'}}
_DEFAULTS = {'strength': (5, 8, 150), 'mixed': (6, 10, 120), 'hypertrophy': (8, 12, 90)}


def _rank(candidate, row, prior, slot):
    low, high = slot.reps or _DEFAULTS[slot.quality][:2]
    evidence = progression_evidence(row, dict(minReps=low, maxReps=high))
    return (candidate.setupTier, evidence['runway'] == 'limited',
            candidate.definitionId != prior, evidence['cost'], evidence['confidenceCost'],
            not row.get('totalSessions'), -(evidence['relativeMargin'] or 0), candidate.definitionId)


def _options(slot, role, prior, admissible, by_id, evidence):
    if not role or role.kind != slot.kind:
        raise ValueError(f'Missing or incompatible role: {slot.role}')
    candidates = [c for c in role.candidates if c.definitionId in by_id
                  and by_id[c.definitionId][0] in admissible
                  and by_id[c.definitionId][1]['exerciseType'] in _TYPES[slot.kind]]
    if not candidates:
        raise ValueError(f'No eligible {slot.kind} exercise for {slot.role}')
    if isinstance(slot, Strength):
        candidates.sort(key=lambda c: _rank(c, evidence.get(by_id[c.definitionId][0], {}), prior, slot))
        low, high, rest = _DEFAULTS[slot.quality]
        low, high = slot.reps or (low, high)
        dose = dict(minReps=low, maxReps=high, durationSeconds=None, generateWarmUpSets=slot.warmup,
                    restBetweenSetsSeconds=rest if slot.rest is None else slot.rest)
        counts = range(slot.sets, (slot.minimumSets or slot.sets) - 1, -1)
    else:
        candidates.sort(key=lambda c: (c.setupTier, c.definitionId != prior, c.definitionId))
        dose = dict(minReps=None, maxReps=None, durationSeconds=slot.durationSeconds,
                    generateWarmUpSets=False, restBetweenSetsSeconds=0,
                    effortAcceptance=dict(kind='technical_criteria', minimumRIR=None, maximumRIR=None,
                        acceptanceCriterion=slot.acceptance, terminationCriterion=slot.termination))
        if slot.timedCues:
            dose['timedCues'] = [cue.model_dump() for cue in slot.timedCues]
        if slot.hrr:
            dose.update(lowerBoundMaxHRPercent=slot.hrr[0], upperBoundMaxHRPercent=slot.hrr[1])
        for key in ('targetDistanceMeters', 'targetPaceSecondsPerKilometer'):
            if getattr(slot, key) is not None:
                dose[key] = getattr(slot, key)
        counts = [1]
    return [dict(**dose, definition_id=by_id[c.definitionId][0], shortCue=c.cue,
                 numWorkSets=n, restAfterExerciseSeconds=slot.transition, superset=None,
                 intraSetRestInSeconds=None, restAfterSupersetExerciseSeconds=0,
                 satisfiesCoverage=role.coverage) for n in counts for c in candidates]


def _choices(options):
    """Enumerate increasing total rank loss without materializing the Cartesian product."""
    start = (0,) * len(options)
    queue = [(0, start)]
    seen = {start}
    while queue:
        cost, indices = heapq.heappop(queue)
        yield indices
        for i, index in enumerate(indices):
            if index + 1 < len(options[i]):
                other = indices[:i] + (index + 1,) + indices[i + 1:]
                if other not in seen:
                    seen.add(other)
                    heapq.heappush(queue, (cost + 1, other))


def _record(messages, name, args, result):
    uid = f'block_{name}_{len(messages)}'
    messages.extend([dict(role='assistant', content=None, tool_calls=[dict(id=uid, type='function',
        function=dict(name=name, arguments=json.dumps(args)))]),
        dict(role='tool', tool_call_id=uid, content=json.dumps(result, ensure_ascii=False))])


def generate_block(template, messages, equipment, history=None, *, allow_educated_load_guesses=True):
    """Return a fully audited proposal and evidence context. No model calls or export."""
    require_approved_requirements(messages)
    _, receipt = active_requirement_result(messages)
    spec = BlockTemplate.model_validate(template)
    names = [day.name for day in spec.sessions]
    calendar = receipt['requirements'].get('concurrentSchedule')
    if len(set(names)) != len(names) or calendar and set(names) != {d['session'] for d in calendar['sessions']}:
        raise ValueError('Use each approved session name exactly once')
    definitions = library_definitions_by_reference(equipment)
    by_id = {d['id']: (ref, d) for ref, d in definitions.items()}
    if len(by_id) != len(definitions):
        raise ValueError('Duplicate exercise definition ID')
    admissible = set(preparation_selection_options(messages, equipment, history)['admissibleDefinitionIds'])
    context = list(messages)
    evidence = {}
    if history is not None:
        refs = sorted({by_id[c.definitionId][0] for role in spec.roles.values() for c in role.candidates
                       if c.definitionId in by_id} & admissible)
        for start in range(0, len(refs), 12):
            args = dict(definition_ids=refs[start:start + 12])
            batch = history.evidence(args, equipment)
            _record(context, 'get_training_evidence', args, batch)
            evidence.update((row['reference'], row) for row in batch['exercises'])
    options = [_options(slot, spec.roles.get(slot.role), spec.previous.get(slot.role), admissible, by_id, evidence)
               for day in spec.sessions for slot in day.slots]
    first_error = None
    prepared_menus = {}
    for attempt, indices in enumerate(_choices(options)):
        if attempt >= 128:
            raise ValueError(f'Block search limit reached. First conflict: {first_error}')
        selected = iter(dict(values[i]) for values, i in zip(options, indices))
        workouts = []
        for day in spec.sessions:
            items = [next(selected) for _ in day.slots]
            items[-1]['restAfterExerciseSeconds'] = 0
            workouts.append(dict(name=day.name, description=day.description, timesCompletedInAWeek=1, exercises=items))
        draft = dict(name=spec.name, requirementsId=receipt['requirementsId'], workouts=workouts)
        menu = dict(selectionMode='selected_menu', definition_ids=list(dict.fromkeys(
            item['definition_id'] for day in workouts for item in day['exercises'])))
        trial = list(context)
        key = tuple(menu['definition_ids'])
        if key not in prepared_menus:
            prepared_menus[key] = prepare_workout_sessions(menu, trial, equipment, training_history=history)
        prepared = prepared_menus[key]
        _record(trial, 'prepare_workout_sessions', menu, prepared)
        result = audit_workout_plan(copy.deepcopy(draft), equipment, trial, allow_educated_load_guesses, history)
        if result['passed']:
            return result, trial
        first_error = first_error or result['errors'][:3]
    raise ValueError(f'No valid block within the supplied alternatives: {first_error}')


def review_block_template(template, messages, equipment, history, client, logger=None, **options):
    from .plan_review import review_draft, require_current_review
    result, context = generate_block(template, messages, equipment, history, **options)
    reviewed = review_draft(client, result, context, equipment, history, logger=logger)
    if not reviewed['passed']:
        raise ValueError(f"Block review failed: {reviewed['errors'][:3]}")
    reviewed['blockTemplate'] = copy.deepcopy(template)
    _record(context, 'audit_workout_plan', reviewed['submittedDraft'], reviewed)
    require_current_review(reviewed, context, equipment, history)
    context.append(dict(role='assistant', content=reviewed['preview'], canonicalDraftPreview=reviewed['draftId']))
    return context
