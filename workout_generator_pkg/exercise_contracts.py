"""Type-specific exercise emission schemas and profiles."""

import copy
import math
import re

from .constants import JSON_SCHEMA, PLACEHOLDER_OR_UUID_PATTERN
from .muscle_roles import MUSCLE_LABELS


def _has_reviewed_source(fact):
    return (isinstance(fact, dict)
            and isinstance(fact.get('source'), str) and fact['source'].startswith('https://')
            and isinstance(fact.get('basis'), str) and bool(fact['basis'].strip()))


def execution_supporting_muscles(definition):
    """Documented support involvement only; None means unknown, not absent or a volume credit."""
    execution = definition.get('reviewedExecution')
    if not _has_reviewed_source(execution):
        return None
    muscles = execution.get('supportingMuscles')
    if (not isinstance(muscles, list) or not muscles
            or not all(isinstance(muscle, str) for muscle in muscles)
            or len(set(muscles)) != len(muscles) or set(muscles) - MUSCLE_LABELS.keys()):
        return None
    return set(muscles)


def validate_setup_configuration(facts, resource_ids=None):
    """Validate sourced partial setup requirements, optionally binding declared resources."""
    if not isinstance(facts, list) or not facts:
        raise ValueError('Reviewed setupConfiguration requires a nonempty list.')
    seen_resources = set()
    for fact in facts:
        if (not isinstance(fact, dict) or set(fact) != {'resourceId', 'state', 'source', 'basis'}
                or not _has_reviewed_source(fact)
                or not isinstance(fact['resourceId'], str) or not fact['resourceId'].strip()
                or fact['resourceId'] in seen_resources
                or (resource_ids is not None and fact['resourceId'] not in resource_ids)):
            raise ValueError('Reviewed setupConfiguration requires unique declared resources and sourced facts.')
        seen_resources.add(fact['resourceId'])
        state = fact['state']
        if not isinstance(state, dict) or not state:
            raise ValueError('Reviewed setupConfiguration.state requires explicit dimensions.')
        for dimension, value in state.items():
            if (not isinstance(dimension, str) or not dimension.strip()
                    or not (isinstance(value, str) and bool(value.strip())
                            or type(value) is bool
                            or type(value) is int
                            or type(value) is float and math.isfinite(value))):
                raise ValueError('Reviewed setupConfiguration.state values must be nonempty strings, booleans or finite numbers.')
    return copy.deepcopy(facts)


_ALTERNATING = re.compile(r'\b(?:alternating|alternat[oaie]|alternando)\b', re.I)


def is_alternating(exercise, definition=None):
    """Use movement headings and execution facts, never free-form coaching notes."""
    movement = definition if definition is not None else exercise
    execution = movement.get('reviewedExecution') or {}
    return (isinstance(execution, dict) and execution.get('limbMode') == 'alternating'
            or any(isinstance(name, str) and _ALTERNATING.search(name) for name in
                   (exercise.get('nameOverride'), exercise.get('name'), movement.get('name'))))


def rep_counting_mode(entry):
    """Resolve the approved unit, including legacy paired strength work."""
    strength = entry.get('exerciseType') in ('WEIGHT', 'BODY_WEIGHT')
    paired = strength and entry.get('intraSetRestInSeconds') is not None
    mode = entry.get('repCountingMode')
    if mode not in (None, 'TOTAL', 'PER_SIDE'):
        raise ValueError('Invalid repCountingMode.')
    if (mode == 'PER_SIDE' and not strength) or (mode == 'TOTAL' and paired):
        raise ValueError('Rep counting mode conflicts with the exercise type or paired execution.')
    return 'PER_SIDE' if paired or mode == 'PER_SIDE' else 'TOTAL'


def prescribed_counting(definition, source_name, per_side):
    """Rep unit and execution sequence are independent; never multiply the source count."""
    paired = per_side and not is_alternating({'nameOverride': source_name}, definition)
    fields = {'intraSetRestInSeconds': 0 if paired else None}
    if per_side and definition['exerciseType'] in ('WEIGHT', 'BODY_WEIGHT'):
        fields['repCountingMode'] = 'PER_SIDE'
    return fields


def execution_set_mode(exercise, definition=None):
    """Single sequences run once, even when alternating reps are counted per side."""
    if is_alternating(exercise, definition):
        return 'single_sequence'
    execution = (definition if definition is not None else exercise).get('reviewedExecution') or {}
    return execution.get('setMode') if isinstance(execution, dict) else None


def execution_semantics_problem(exercise, definition=None):
    """Identify counting ambiguity without choosing a direction or changing the dose."""
    mode = execution_set_mode(exercise, definition)
    if mode is not None:
        if mode not in ('single_sequence', 'paired_sides'):
            return 'Reviewed execution setMode must be single_sequence or paired_sides.'
        return None
    roles = set(exercise.get('satisfiesCoverage') or ())
    if 'rotational_core' in roles:
        return ('Rotational or anti-rotational coverage does not establish direction or rep/time '
                'counting; source-backed setMode is required before prescribing this exercise.')
    return None


def _build_type_specific_exercise_schema(
    *,
    exercise_type,
    work_set_def,
    allow_rest_sets,
    require_rep_range,
    body_weight_schema,
    show_countdown_schema,
    exercise_category_schema,
):
    properties = {
        "id": {"$ref": "#/$defs/UUID"},
        "type": {"const": "Exercise"},
        "enabled": {"type": "boolean"},
        "name": {"type": "string"},
        "nameOverride": {"type": ["string", "null"]},
        "notes": copy.deepcopy(JSON_SCHEMA["$defs"]["Exercise"]["properties"]["notes"]),
        "sets": {
            "type": "array",
            "minItems": 1,
            "items": {
                "oneOf": (
                    [{"$ref": f"#/$defs/{work_set_def}"}]
                    + ([{"$ref": "#/$defs/RestSet"}] if allow_rest_sets else [])
                )
            },
        },
        "exerciseType": {"const": exercise_type},
        "lowerBoundMaxHRPercent": {"type": ["number", "null"]},
        "upperBoundMaxHRPercent": {"type": ["number", "null"]},
        "equipmentId": {
            "anyOf": [
                {"$ref": "#/$defs/UUID"},
                {"type": "null"},
            ]
        },
        "bodyWeightPercentage": body_weight_schema,
        "generateWarmUpSets": {"type": "boolean"},
        "progressionMode": {"$ref": "#/$defs/ProgressionMode"},
        "keepScreenOn": {"type": "boolean"},
        "showCountDownTimer": show_countdown_schema,
        "intraSetRestInSeconds": {"type": ["integer", "null"]},
        "timedPerSide": {"type": "boolean"},
        "repCountingMode": {"type": "string", "enum": ["TOTAL", "PER_SIDE"]},
        "loadJumpDefaultPct": {"type": ["number", "null"]},
        "loadJumpMaxPct": {"type": ["number", "null"]},
        "loadJumpOvercapUntil": {"type": ["integer", "null"]},
        "muscleGroups": {
            "type": "array",
            "items": {"$ref": "#/$defs/MuscleGroup"},
            "uniqueItems": True,
        },
        "secondaryMuscleGroups": {
            "type": "array",
            "items": {"$ref": "#/$defs/MuscleGroup"},
            "uniqueItems": True,
        },
        "requiredAccessoryEquipmentIds": {
            "type": "array",
            "items": {"$ref": "#/$defs/UUID"},
            "uniqueItems": True,
        },
        "requiresLoadCalibration": {"type": "boolean"},
        "exerciseCategory": exercise_category_schema,
    }
    required = [
        "id",
        "type",
        "enabled",
        "name",
        "notes",
        "sets",
        "exerciseType",
        "equipmentId",
        "bodyWeightPercentage",
        "generateWarmUpSets",
        "progressionMode",
        "keepScreenOn",
        "showCountDownTimer",
        "intraSetRestInSeconds",
        "muscleGroups",
        "secondaryMuscleGroups",
        "requiredAccessoryEquipmentIds",
        "requiresLoadCalibration",
        "exerciseCategory",
    ]
    if require_rep_range:
        properties["minReps"] = {"type": "integer"}
        properties["maxReps"] = {"type": "integer"}
        required.extend(["minReps", "maxReps"])
    defs = copy.deepcopy(JSON_SCHEMA["$defs"])
    defs["UUID"]["pattern"] = PLACEHOLDER_OR_UUID_PATTERN
    return {
        "type": "object",
        "additionalProperties": False,
        "required": required,
        "properties": properties,
        "$defs": defs,
    }


COMMON_EXERCISE_REQUIRED_TOP_LEVEL_FIELDS = [
    "id",
    "type",
    "enabled",
    "name",
    "notes",
    "sets",
    "exerciseType",
    "equipmentId",
    "bodyWeightPercentage",
    "generateWarmUpSets",
    "progressionMode",
    "keepScreenOn",
    "showCountDownTimer",
    "intraSetRestInSeconds",
    "muscleGroups",
    "secondaryMuscleGroups",
    "requiredAccessoryEquipmentIds",
    "requiresLoadCalibration",
    "exerciseCategory",
]

LOAD_BASED_REQUIRED_TOP_LEVEL_FIELDS = (
    COMMON_EXERCISE_REQUIRED_TOP_LEVEL_FIELDS[:7]
    + ["minReps", "maxReps"]
    + COMMON_EXERCISE_REQUIRED_TOP_LEVEL_FIELDS[7:]
)

TIMED_FORBIDDEN_TOP_LEVEL_FIELDS = ["minReps", "maxReps"]
TIMED_REQUIRED_SET_LEVEL_FIELDS = ["id", "type", "timeInMillis", "autoStart", "autoStop"]
TIMED_FORBIDDEN_SET_LEVEL_FIELDS = ["reps", "weight", "additionalWeight", "timeInSeconds", "subCategory"]


def _exercise_example_base(
    *,
    exercise_id,
    name,
    sets,
    exercise_type,
    equipment_id,
    body_weight_percentage,
    generate_warm_up_sets,
    progression_mode,
    keep_screen_on,
    show_countdown_timer,
    intra_set_rest_in_seconds,
    muscle_groups,
    secondary_muscle_groups,
    required_accessory_equipment_ids,
    requires_load_calibration,
    exercise_category,
):
    return {
        "id": exercise_id,
        "type": "Exercise",
        "enabled": True,
        "name": name,
        "notes": "",
        "sets": sets,
        "exerciseType": exercise_type,
        "equipmentId": equipment_id,
        "bodyWeightPercentage": body_weight_percentage,
        "generateWarmUpSets": generate_warm_up_sets,
        "progressionMode": progression_mode,
        "keepScreenOn": keep_screen_on,
        "showCountDownTimer": show_countdown_timer,
        "intraSetRestInSeconds": intra_set_rest_in_seconds,
        "muscleGroups": muscle_groups,
        "secondaryMuscleGroups": secondary_muscle_groups,
        "requiredAccessoryEquipmentIds": required_accessory_equipment_ids,
        "requiresLoadCalibration": requires_load_calibration,
        "exerciseCategory": exercise_category,
    }


def _build_emission_profile(
    *,
    exercise_type,
    allowed_work_set_type,
    required_top_level_fields,
    forbidden_top_level_fields,
    required_set_level_fields,
    forbidden_set_level_fields,
    schema,
    instruction_text,
    example_object,
):
    return {
        "exercise_type": exercise_type,
        "allowed_work_set_type": allowed_work_set_type,
        "allowed_rest_set": True,
        "required_top_level_fields": required_top_level_fields,
        "forbidden_top_level_fields": forbidden_top_level_fields,
        "required_set_level_fields": required_set_level_fields,
        "forbidden_set_level_fields": forbidden_set_level_fields,
        "schema": schema,
        "instruction_text": instruction_text,
        "example_object": example_object,
    }


WEIGHT_EXERCISE_SCHEMA = _build_type_specific_exercise_schema(
    exercise_type="WEIGHT",
    work_set_def="WeightSet",
    allow_rest_sets=True,
    require_rep_range=True,
    body_weight_schema={"type": "null"},
    show_countdown_schema={"type": "boolean"},
    exercise_category_schema={"$ref": "#/$defs/ExerciseCategory"},
)

BODY_WEIGHT_EXERCISE_SCHEMA = _build_type_specific_exercise_schema(
    exercise_type="BODY_WEIGHT",
    work_set_def="BodyWeightSet",
    allow_rest_sets=True,
    require_rep_range=True,
    body_weight_schema={"type": "number"},
    show_countdown_schema={"type": "boolean"},
    exercise_category_schema={"$ref": "#/$defs/ExerciseCategory"},
)

COUNTDOWN_EXERCISE_SCHEMA = _build_type_specific_exercise_schema(
    exercise_type="COUNTDOWN",
    work_set_def="TimedDurationSet",
    allow_rest_sets=True,
    require_rep_range=False,
    body_weight_schema={"type": "null"},
    show_countdown_schema={"const": True},
    exercise_category_schema={"type": "null"},
)

COUNTUP_EXERCISE_SCHEMA = _build_type_specific_exercise_schema(
    exercise_type="COUNTUP",
    work_set_def="EnduranceSet",
    allow_rest_sets=True,
    require_rep_range=False,
    body_weight_schema={"type": "null"},
    show_countdown_schema={"type": "boolean"},
    exercise_category_schema={"type": "null"},
)

RUNNING_EXERCISE_SCHEMA = _build_type_specific_exercise_schema(
    exercise_type="RUNNING",
    work_set_def="RunningSet",
    allow_rest_sets=False,
    require_rep_range=False,
    body_weight_schema={"type": "null"},
    show_countdown_schema={"type": "boolean"},
    exercise_category_schema={"type": "null"},
)
RUNNING_EXERCISE_SCHEMA["properties"]["runningPrescription"] = {
    "oneOf": [{"$ref": "#/$defs/RunningPrescription"}, {"type": "null"}],
}
RUNNING_EXERCISE_SCHEMA["required"] = RUNNING_EXERCISE_SCHEMA.get("required", []) + ["runningPrescription"]

EXERCISE_EMISSION_PROFILES = {
    "WEIGHT": _build_emission_profile(
        exercise_type="WEIGHT",
        allowed_work_set_type="WeightSet",
        required_top_level_fields=LOAD_BASED_REQUIRED_TOP_LEVEL_FIELDS,
        forbidden_top_level_fields=[],
        required_set_level_fields=["id", "type", "reps", "weight", "subCategory"],
        forbidden_set_level_fields=["additionalWeight", "timeInMillis", "timeInSeconds", "autoStart", "autoStop"],
        schema=WEIGHT_EXERCISE_SCHEMA,
        instruction_text=(
            "WEIGHT contract:\n"
            "- Output one Exercise object shaped exactly like the WEIGHT schema.\n"
            "- Work sets must be WeightSet objects only.\n"
            "- RestSet is allowed only between adjacent work sets when the plan calls for inter-set rest.\n"
            "- Every WeightSet must include reps, weight, and subCategory.\n"
            "- Use weight, never additionalWeight.\n"
            "- bodyWeightPercentage must be present and set to null.\n"
            "- minReps and maxReps must be present.\n"
            "- Copy exact plan-owned values for id, exerciseType, equipmentId, requiredAccessoryEquipmentIds, minReps, maxReps, exerciseCategory, and any target set prescriptions.\n"
        ),
        example_object={
            **_exercise_example_base(
                exercise_id="EXERCISE_0",
                name="Back Squat",
                sets=[
                    {"id": "SET_0", "type": "WeightSet", "reps": 8, "weight": 100.0, "subCategory": "WorkSet"},
                    {"id": "SET_1", "type": "RestSet", "timeInSeconds": 120, "subCategory": "WorkSet"},
                    {"id": "SET_2", "type": "WeightSet", "reps": 8, "weight": 100.0, "subCategory": "WorkSet"},
                ],
                exercise_type="WEIGHT",
                equipment_id="EQUIPMENT_0",
                body_weight_percentage=None,
                generate_warm_up_sets=True,
                progression_mode="AUTO_REGULATION",
                keep_screen_on=False,
                show_countdown_timer=False,
                intra_set_rest_in_seconds=None,
                muscle_groups=["FRONT_QUADRICEPS", "BACK_GLUTEAL"],
                secondary_muscle_groups=["BACK_HAMSTRING"],
                required_accessory_equipment_ids=[],
                requires_load_calibration=False,
                exercise_category="HEAVY_COMPOUND",
            ),
            "minReps": 6,
            "maxReps": 10,
        },
    ),
    "BODY_WEIGHT": _build_emission_profile(
        exercise_type="BODY_WEIGHT",
        allowed_work_set_type="BodyWeightSet",
        required_top_level_fields=LOAD_BASED_REQUIRED_TOP_LEVEL_FIELDS,
        forbidden_top_level_fields=[],
        required_set_level_fields=["id", "type", "reps", "additionalWeight", "subCategory"],
        forbidden_set_level_fields=["weight", "timeInMillis", "timeInSeconds", "autoStart", "autoStop"],
        schema=BODY_WEIGHT_EXERCISE_SCHEMA,
        instruction_text=(
            "BODY_WEIGHT contract:\n"
            "- Output one Exercise object shaped exactly like the BODY_WEIGHT schema.\n"
            "- Work sets must be BodyWeightSet objects only.\n"
            "- RestSet is allowed only between adjacent work sets when the plan calls for inter-set rest.\n"
            "- Every BodyWeightSet must include reps, additionalWeight, and subCategory.\n"
            "- Use additionalWeight, never weight.\n"
            "- bodyWeightPercentage must be present, numeric, and use percentage semantics such as 100.0 or 65.0.\n"
            "- minReps and maxReps must be present.\n"
            "- Copy exact plan-owned values for id, exerciseType, equipmentId, requiredAccessoryEquipmentIds, bodyWeightPercentage, minReps, maxReps, exerciseCategory, and any target set prescriptions.\n"
        ),
        example_object={
            **_exercise_example_base(
                exercise_id="EXERCISE_1",
                name="Ring Row",
                sets=[
                    {"id": "SET_3", "type": "BodyWeightSet", "reps": 10, "additionalWeight": 5.0, "subCategory": "WorkSet"},
                    {"id": "SET_4", "type": "RestSet", "timeInSeconds": 90, "subCategory": "WorkSet"},
                    {"id": "SET_5", "type": "BodyWeightSet", "reps": 10, "additionalWeight": 5.0, "subCategory": "WorkSet"},
                ],
                exercise_type="BODY_WEIGHT",
                equipment_id=None,
                body_weight_percentage=65.0,
                generate_warm_up_sets=False,
                progression_mode="AUTO_REGULATION",
                keep_screen_on=False,
                show_countdown_timer=False,
                intra_set_rest_in_seconds=None,
                muscle_groups=["BACK_UPPER_BACK", "FRONT_BICEPS"],
                secondary_muscle_groups=["BACK_DELTOIDS"],
                required_accessory_equipment_ids=["ACCESSORY_0"],
                requires_load_calibration=False,
                exercise_category="MODERATE_COMPOUND",
            ),
            "minReps": 8,
            "maxReps": 12,
        },
    ),
    "COUNTDOWN": _build_emission_profile(
        exercise_type="COUNTDOWN",
        allowed_work_set_type="TimedDurationSet",
        required_top_level_fields=COMMON_EXERCISE_REQUIRED_TOP_LEVEL_FIELDS,
        forbidden_top_level_fields=TIMED_FORBIDDEN_TOP_LEVEL_FIELDS,
        required_set_level_fields=TIMED_REQUIRED_SET_LEVEL_FIELDS,
        forbidden_set_level_fields=TIMED_FORBIDDEN_SET_LEVEL_FIELDS,
        schema=COUNTDOWN_EXERCISE_SCHEMA,
        instruction_text=(
            "COUNTDOWN contract:\n"
            "- Output one Exercise object shaped exactly like the COUNTDOWN schema.\n"
            "- Work sets must be TimedDurationSet objects only.\n"
            "- RestSet is allowed only between adjacent timed work sets when the plan includes restBetweenSetsSeconds.\n"
            "- TimedDurationSet uses timeInMillis, autoStart, and autoStop. It may include targetWeight only when the selected non-cardio equipment provides an external load; otherwise omit it.\n"
            "- Do not emit reps, weight, additionalWeight, or subCategory on timed work sets.\n"
            "- Do not output minReps or maxReps.\n"
            "- bodyWeightPercentage must be present and set to null.\n"
            "- showCountDownTimer must be true.\n"
            "- exerciseCategory must be null.\n"
            "- Copy exact plan-owned values for id, exerciseType, equipmentId, requiredAccessoryEquipmentIds, and any timed work-set count/rest constraints.\n"
        ),
        example_object=_exercise_example_base(
            exercise_id="EXERCISE_WARMUP",
            name="Warm Up",
            sets=[
                {"id": "SET_WARMUP", "type": "TimedDurationSet", "timeInMillis": 300000, "autoStart": False, "autoStop": True},
                {"id": "SET_6", "type": "RestSet", "timeInSeconds": 60, "subCategory": "WorkSet"},
                {"id": "SET_7", "type": "TimedDurationSet", "timeInMillis": 300000, "autoStart": False, "autoStop": True},
            ],
            exercise_type="COUNTDOWN",
            equipment_id=None,
            body_weight_percentage=None,
            generate_warm_up_sets=False,
            progression_mode="OFF",
            keep_screen_on=False,
            show_countdown_timer=True,
            intra_set_rest_in_seconds=None,
            muscle_groups=["FRONT_QUADRICEPS"],
            secondary_muscle_groups=[],
            required_accessory_equipment_ids=[],
            requires_load_calibration=False,
            exercise_category=None,
        ),
    ),
    "COUNTUP": _build_emission_profile(
        exercise_type="COUNTUP",
        allowed_work_set_type="EnduranceSet",
        required_top_level_fields=COMMON_EXERCISE_REQUIRED_TOP_LEVEL_FIELDS,
        forbidden_top_level_fields=TIMED_FORBIDDEN_TOP_LEVEL_FIELDS,
        required_set_level_fields=TIMED_REQUIRED_SET_LEVEL_FIELDS,
        forbidden_set_level_fields=TIMED_FORBIDDEN_SET_LEVEL_FIELDS,
        schema=COUNTUP_EXERCISE_SCHEMA,
        instruction_text=(
            "COUNTUP contract:\n"
            "- Output one Exercise object shaped exactly like the COUNTUP schema.\n"
            "- Work sets must be EnduranceSet objects only.\n"
            "- RestSet is allowed only between adjacent timed work sets when the plan includes restBetweenSetsSeconds.\n"
            "- EnduranceSet uses timeInMillis, autoStart, and autoStop. It may include targetWeight only when the selected non-cardio equipment provides an external load; otherwise omit it.\n"
            "- Do not emit reps, weight, additionalWeight, or subCategory on timed work sets.\n"
            "- Do not output minReps or maxReps.\n"
            "- bodyWeightPercentage must be present and set to null.\n"
            "- exerciseCategory must be null.\n"
            "- Copy exact plan-owned values for id, exerciseType, equipmentId, requiredAccessoryEquipmentIds, and any timed work-set count/rest constraints.\n"
        ),
        example_object=_exercise_example_base(
            exercise_id="EXERCISE_2",
            name="Air Bike",
            sets=[
                {"id": "SET_8", "type": "EnduranceSet", "timeInMillis": 60000, "autoStart": True, "autoStop": True},
                {"id": "SET_9", "type": "RestSet", "timeInSeconds": 30, "subCategory": "WorkSet"},
                {"id": "SET_10", "type": "EnduranceSet", "timeInMillis": 60000, "autoStart": True, "autoStop": True},
            ],
            exercise_type="COUNTUP",
            equipment_id=None,
            body_weight_percentage=None,
            generate_warm_up_sets=False,
            progression_mode="OFF",
            keep_screen_on=False,
            show_countdown_timer=False,
            intra_set_rest_in_seconds=None,
            muscle_groups=["FRONT_QUADRICEPS"],
            secondary_muscle_groups=[],
            required_accessory_equipment_ids=[],
            requires_load_calibration=False,
            exercise_category=None,
        ),
    ),
    "RUNNING": _build_emission_profile(
        exercise_type="RUNNING",
        allowed_work_set_type="RunningSet",
        required_top_level_fields=[*COMMON_EXERCISE_REQUIRED_TOP_LEVEL_FIELDS, "runningPrescription"],
        forbidden_top_level_fields=TIMED_FORBIDDEN_TOP_LEVEL_FIELDS,
        required_set_level_fields=["id", "type"],
        forbidden_set_level_fields=[
            "reps", "weight", "additionalWeight", "timeInMillis", "timeInSeconds",
            "autoStart", "autoStop", "subCategory",
        ],
        schema=RUNNING_EXERCISE_SCHEMA,
        instruction_text=(
            "RUNNING contract:\n"
            "- Output one Exercise object shaped exactly like the RUNNING schema.\n"
            "- Work sets are one or more RunningSet entries with no other fields on them; N identical sets repeat the exercise-level runningPrescription (one per rotating-EMOM cycle).\n"
            "- runningPrescription is REQUIRED. Use targetType DISTANCE with meters or TIME with seconds. "
            "Copy the planned environment and optional targetPaceSecondsPerKilometer exactly, once per exercise.\n"
            "- Do not emit reps, weight, additionalWeight, subCategory, timeInMillis, autoStart, or autoStop on the work set.\n"
            "- Do not output minReps or maxReps.\n"
            "- bodyWeightPercentage must be present and set to null.\n"
            "- exerciseCategory must be null.\n"
            "- Copy exact plan-owned values for id, exerciseType, and requiredAccessoryEquipmentIds.\n"
        ),
        example_object=_exercise_example_base(
            exercise_id="EXERCISE_3",
            name="Run",
            sets=[
                {"id": "SET_11", "type": "RunningSet"},
            ],
            exercise_type="RUNNING",
            equipment_id=None,
            body_weight_percentage=None,
            generate_warm_up_sets=False,
            progression_mode="OFF",
            keep_screen_on=False,
            show_countdown_timer=False,
            intra_set_rest_in_seconds=None,
            muscle_groups=["FRONT_QUADRICEPS"],
            secondary_muscle_groups=[],
            required_accessory_equipment_ids=[],
            requires_load_calibration=False,
            exercise_category=None,
        ),
    ),
}


def get_exercise_emission_profile(exercise_type):
    profile = EXERCISE_EMISSION_PROFILES.get(exercise_type)
    if profile is None:
        raise ValueError(f"Unsupported exercise emission profile for exerciseType={exercise_type!r}")
    return {
        **profile,
        "schema": copy.deepcopy(profile["schema"]),
        "example_object": copy.deepcopy(profile["example_object"]),
    }
